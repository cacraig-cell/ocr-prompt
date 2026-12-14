"""Convert PDFs into searchable PDFs.

Workflow for one file:

1. Fingerprint the original (SHA-256) - it is opened read-only and never written.
2. Inspect every page (:mod:`scansearch.inspect_pdf`) and choose a plan:
   - every page already has good text  -> leave it alone (optionally copy it)
   - some pages are image-dominated with only a little digital text
     ("partial") or carry a garbled hidden OCR layer -> OCRmyPDF *redo* mode
   - otherwise some pages have no text -> OCRmyPDF *skip* mode
     (OCR only those pages; digital pages are left untouched)
   - user asked for "force" -> rasterize and OCR everything
3. Run OCRmyPDF into a temporary file in the output folder.
4. Validate the result (:mod:`scansearch.validate`), then move it into place.
5. Confirm the original is byte-for-byte unchanged.

OCRmyPDF keeps the original page images and only adds an invisible text
layer, so pages look exactly as before.
"""

from __future__ import annotations

import enum
import hashlib
import logging
import os
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from scansearch import ocr_progress
from scansearch.config import Settings
from scansearch.inspect_pdf import PageKind, PdfAnalysis, PdfOpenError, analyze_pdf
from scansearch.validate import ValidationReport, validate_output

log = logging.getLogger(__name__)

ProgressCallback = Callable[[str, float, "float | None"], None]


class Status(enum.StrEnum):
    CONVERTED = "converted"                 # OCR done, output validated
    NEEDS_REVIEW = "needs_review"           # output written, but some pages look doubtful
    ALREADY_SEARCHABLE = "already_searchable"  # no OCR needed
    FAILED = "failed"
    # Batch-level outcomes (no conversion attempted this time)
    SKIPPED = "skipped"                     # unchanged since an earlier successful run
    DUPLICATE = "duplicate"                 # same content as another file; result reused


class Plan(enum.StrEnum):
    NONE = "none"
    SKIP = "skip"      # OCR pages without text only
    REDO = "redo"      # replace hidden OCR layers, OCR images on pages with some text
    FORCE = "force"    # rasterize and OCR all pages


@dataclass
class ConversionResult:
    source: Path
    status: Status
    output: Path | None = None
    plan: Plan = Plan.NONE
    pages: int = 0
    ocr_pages: list[int] = field(default_factory=list)
    message: str = ""
    warnings: list[str] = field(default_factory=list)
    seconds: float = 0.0
    validation: ValidationReport | None = None
    source_sha256: str = ""
    retryable: bool = False     # failure might succeed on a second attempt

    @property
    def ok(self) -> bool:
        return self.status is not Status.FAILED


class ConversionError(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def looks_like_pdf(path: Path) -> bool:
    try:
        with open(path, "rb") as fh:
            return b"%PDF-" in fh.read(1024)
    except OSError:
        return False


def choose_plan(analysis: PdfAnalysis, force: bool = False) -> tuple[Plan, list[str]]:
    """Pick an OCRmyPDF mode for the document; also return advisory warnings."""
    warnings: list[str] = []
    poor = [p for p in analysis.pages if p.kind is PageKind.POOR_TEXT]
    poor_hidden = [p for p in poor if p.invisible_text]
    poor_visible = [p for p in poor if not p.invisible_text]
    if poor_visible and not force:
        warnings.append(
            "Pages " + _ranges([p.number for p in poor_visible]) + " contain text that looks "
            "garbled. It was kept as-is; use 'Force OCR' if searching them fails."
        )
    if force:
        return Plan.FORCE, warnings
    # OCRmyPDF's skip mode skips *any* page with text, so a scanned page carrying
    # a small digital stamp ("Page 3", a Bates number) would never be OCR'd.
    # Redo mode OCRs the images on such pages while keeping the digital text.
    stamped_scans = [p for p in analysis.pages if p.kind is PageKind.SCANNED and p.text_chars]
    if analysis.pages_of(PageKind.PARTIAL) or poor_hidden or stamped_scans:
        return Plan.REDO, warnings
    if analysis.pages_of(PageKind.SCANNED):
        return Plan.SKIP, warnings
    return Plan.NONE, warnings


def _ranges(numbers: list[int]) -> str:
    """[1, 2, 3, 7] -> "1-3, 7"."""
    spans: list[list[int]] = []
    for n in sorted(set(numbers)):
        if spans and spans[-1][1] + 1 == n:
            spans[-1][1] = n
        else:
            spans.append([n, n])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in spans)


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    for i in range(2, 10_000):
        candidate = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not candidate.exists():
            return candidate
    raise ConversionError(f"Could not find a free file name for {path}")


def output_path_for(source: Path, output_dir: Path, overwrite: bool = False) -> Path:
    target = output_dir / source.name
    if target.resolve() == source.resolve():
        raise ConversionError(
            "The output folder is the same as the input folder; choose a different output "
            "folder so the original is never overwritten."
        )
    return target if overwrite else unique_path(target)


def _friendly_ocrmypdf_error(exc: Exception) -> str:
    import ocrmypdf.exceptions as ox

    mapping: list[tuple[type, str]] = [
        (ox.EncryptedPdfError, "The PDF is encrypted/password-protected. Remove the "
                               "password (e.g. print to PDF) and try again."),
        (ox.DigitalSignatureError, "The PDF is digitally signed; adding OCR would invalidate "
                                   "the signature, so it was left untouched."),
        (ox.MissingDependencyError, "A required OCR component is missing: {exc}"),
        (ox.InputFileError, "The PDF could not be read: {exc}"),
        (ox.PriorOcrFoundError, "The PDF already has OCR text: {exc}"),
        (ox.SubprocessOutputError, "Tesseract OCR failed: {exc}"),
    ]
    for cls, template in mapping:
        if isinstance(exc, cls):
            return template.format(exc=exc)
    return f"{type(exc).__name__}: {exc}"


def _is_retryable(exc: Exception) -> bool:
    """Problems with the document itself won't change on retry; others might."""
    import ocrmypdf.exceptions as ox

    permanent = (ox.EncryptedPdfError, ox.DigitalSignatureError, ox.InputFileError,
                 ox.PriorOcrFoundError, ox.MissingDependencyError, ox.BadArgsError)
    return not isinstance(exc, permanent)


def run_ocrmypdf(
    source: Path, target: Path, plan: Plan, settings: Settings,
    progress: ProgressCallback | None = None,
    use_threads: bool = False,
) -> None:
    import ocrmypdf

    kwargs: dict = dict(
        language=list(settings.languages) or ["eng"],
        mode={Plan.SKIP: "skip", Plan.REDO: "redo", Plan.FORCE: "force"}[plan],
        rotate_pages=settings.rotate_pages,
        output_type="pdfa" if settings.archival_pdfa else "pdf",
        optimize=1,                 # lossless only: never degrades page images
        jobs=settings.jobs or None,
        progress_bar=True,          # routed to our callback by the plugin below
        plugins=["scansearch.ocr_progress"],
        tesseract_timeout=600,
        use_threads=use_threads,
    )
    if settings.rotate_pages:  # OCRmyPDF rejects a threshold without rotation
        kwargs["rotate_pages_threshold"] = settings.rotate_threshold
    ocr_progress.set_callback(progress)
    try:
        exit_code = ocrmypdf.ocr(source, target, **kwargs)
    finally:
        ocr_progress.set_callback(None)
    if int(exit_code) != 0:
        # Non-zero but no exception: e.g. PDF/A could not be fully achieved.
        log.warning("OCRmyPDF finished with exit code %s for %s", exit_code, source.name)


def convert_pdf(
    source: Path,
    output_dir: Path,
    settings: Settings | None = None,
    progress: ProgressCallback | None = None,
    overwrite: bool = False,
    target: Path | None = None,
    source_hash: str | None = None,
    use_threads: bool = False,
) -> ConversionResult:
    """Convert one PDF. Never raises for document problems; returns a result.

    ``target`` - exact output path chosen by the caller (it may be replaced);
    otherwise ``output_dir/<name>``, never replacing an existing file unless
    ``overwrite``.  ``source_hash`` - SHA-256 already computed by the caller.
    """
    settings = settings or Settings()
    source = Path(source)
    start = time.monotonic()
    result = ConversionResult(source=source, status=Status.FAILED)

    def done(status: Status, message: str = "") -> ConversionResult:
        result.status = status
        result.message = message or result.message
        result.seconds = round(time.monotonic() - start, 2)
        log.info("%s: %s (%s) in %.1fs %s", source.name, status.value, result.plan.value,
                 result.seconds, message)
        return result

    if not source.is_file():
        return done(Status.FAILED, "File not found.")
    if not looks_like_pdf(source):
        return done(Status.FAILED, "This file is not a PDF.")

    try:
        before_hash = source_hash or sha256_file(source)
        result.source_sha256 = before_hash
        analysis = analyze_pdf(source)
    except PdfOpenError as exc:
        return done(Status.FAILED, str(exc))
    except OSError as exc:
        result.retryable = True
        return done(Status.FAILED, f"Could not read the file: {exc}")
    result.pages = analysis.page_count
    if analysis.page_count == 0:
        return done(Status.FAILED, "The PDF has no pages.")

    plan, warnings = choose_plan(analysis, force=settings.force_ocr)
    result.plan = plan
    result.warnings.extend(warnings)
    log.info("%s: %d pages (%s) -> plan %s", source.name, analysis.page_count,
             analysis.summary, plan.value)

    try:
        if target is None:
            output_dir.mkdir(parents=True, exist_ok=True)
            target = output_path_for(source, output_dir, overwrite=overwrite)
        else:
            if target.resolve() == source.resolve():
                raise ConversionError("The output file would replace the original.")
            target.parent.mkdir(parents=True, exist_ok=True)
    except (OSError, ConversionError) as exc:
        return done(Status.FAILED, str(exc))

    if plan is Plan.NONE:
        if settings.copy_already_searchable:
            tmp_copy = target.with_name(f".{target.stem}.partial-{os.getpid()}.pdf")
            try:
                shutil.copy2(source, tmp_copy)
                os.replace(tmp_copy, target)
            except OSError as exc:
                tmp_copy.unlink(missing_ok=True)
                result.retryable = True
                return done(Status.FAILED, f"Could not write the copy: {exc}")
            result.output = target
        return done(Status.ALREADY_SEARCHABLE, "Already searchable; no OCR needed.")

    result.ocr_pages = (
        [p.number for p in analysis.pages] if plan is Plan.FORCE
        else [p.number for p in analysis.pages if p.needs_ocr or p.kind is PageKind.POOR_TEXT]
    )
    tmp = target.with_name(f".{target.stem}.partial-{os.getpid()}.pdf")
    try:
        run_ocrmypdf(source, tmp, plan, settings, progress, use_threads=use_threads)
        report = validate_output(analysis, tmp, result.ocr_pages)
        result.validation = report
        if report.errors:
            raise ConversionError("Output failed validation: " + "; ".join(report.errors))
        os.replace(tmp, target)
        result.output = target
    except Exception as exc:  # noqa: BLE001 - one bad file must not stop a batch
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        if isinstance(exc, ConversionError):
            return done(Status.FAILED, str(exc))
        log.debug("OCR failure detail", exc_info=True)
        result.retryable = _is_retryable(exc)
        return done(Status.FAILED, _friendly_ocrmypdf_error(exc))

    if sha256_file(source) != before_hash:  # should be impossible; check anyway
        return done(Status.FAILED, "The original file changed during processing!")

    result.warnings.extend(report.warnings)
    if report.warnings:
        return done(Status.NEEDS_REVIEW, "Converted, but some pages need a look.")
    return done(Status.CONVERTED, f"OCR applied to {len(result.ocr_pages)} page(s).")


def is_partial_file(path: Path) -> bool:
    """Temporary files written by ScanSearch while converting."""
    return path.name.startswith(".") and ".partial-" in path.name


def find_pdfs(inputs: list[Path], recursive: bool = True,
              exclude: list[Path] | None = None) -> list[Path]:
    """Expand files and folders into a sorted, de-duplicated list of PDFs.

    Folders in ``exclude`` (e.g. an output folder inside an input folder) are
    not searched, so ScanSearch never re-processes its own results.
    """
    excluded = [e.resolve() for e in (exclude or [])]

    def is_excluded(p: Path) -> bool:
        rp = p.resolve()
        return any(rp == e or e in rp.parents for e in excluded)

    seen: set[Path] = set()
    found: list[Path] = []
    for item in inputs:
        item = Path(item)
        if item.is_dir():
            pattern = "**/*" if recursive else "*"
            candidates = sorted(p for p in item.glob(pattern)
                                if p.is_file() and p.suffix.lower() == ".pdf"
                                and not is_partial_file(p) and not is_excluded(p))
        else:
            candidates = [item]
        for c in candidates:
            key = c.resolve()
            if key not in seen:
                seen.add(key)
                found.append(c)
    return found
