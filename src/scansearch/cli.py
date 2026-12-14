"""Command-line interface (also used by automated tests and the smoke test)."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

from scansearch import APP_NAME, __version__, deps, paths
from scansearch.config import load_settings
from scansearch.inspect_pdf import PdfOpenError, analyze_pdf, page_texts
from scansearch.ocr import Status


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="scansearch", description=f"{APP_NAME} {__version__}: "
                                "make scanned PDFs searchable, locally.")
    p.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="command", required=True)

    c = sub.add_parser("convert", help="convert PDFs (files or folders) to searchable PDFs")
    c.add_argument("inputs", nargs="+", type=Path)
    c.add_argument("-o", "--output", type=Path, help="output folder (default: from settings)")
    c.add_argument("-l", "--lang", help="Tesseract language(s), e.g. eng or eng+deu")
    c.add_argument("--force", action="store_true", help="re-OCR every page (rasterizes text)")
    c.add_argument("--pdfa", action="store_true", help="write archival PDF/A")
    c.add_argument("--no-rotate", action="store_true", help="do not auto-rotate pages")
    c.add_argument("--jobs", type=int, default=None,
                   help="CPU cores per file (default: automatic)")
    c.add_argument("--workers", type=int, default=0,
                   help="files converted at the same time (default: automatic)")
    c.add_argument("--reprocess", action="store_true",
                   help="convert again even if unchanged since the last run")
    c.add_argument("--retry-failed", action="store_true",
                   help="retry files that failed before even if unchanged")
    c.add_argument("--no-recursive", action="store_true", help="do not descend into subfolders")
    c.add_argument("--report", type=Path, help="write a JSON report here")

    i = sub.add_parser("inspect", help="show which pages need OCR")
    i.add_argument("pdf", type=Path)

    t = sub.add_parser("text", help="print the searchable text of a PDF")
    t.add_argument("pdf", type=Path)
    t.add_argument("--contains", help="exit 0 only if this phrase is found (case-insensitive)")

    s = sub.add_parser("selftest", help="OCR a generated sample and verify the result")
    s.add_argument("--workdir", type=Path, help="keep test files in this folder")

    m = sub.add_parser("sample", help="write a synthetic scanned PDF (for trying the app)")
    m.add_argument("pdf", type=Path)
    m.add_argument("--kind", choices=["scanned", "digital", "mixed", "rotated"],
                   default="scanned")

    sub.add_parser("doctor", help="show dependency and folder information")
    return p


def _out(msg: str = "") -> None:
    print(msg, flush=True)


def cmd_convert(args: argparse.Namespace) -> int:
    from scansearch.batch import BatchOptions, BatchRunner

    settings = load_settings()
    if args.lang:
        settings = replace(settings, languages=args.lang.split("+"))
    if args.force:
        settings = replace(settings, force_ocr=True)
    if args.pdfa:
        settings = replace(settings, archival_pdfa=True)
    if args.no_rotate:
        settings = replace(settings, rotate_pages=False)
    if args.jobs is not None:
        settings = replace(settings, jobs=args.jobs)
    out_dir = args.output or settings.resolved_output_dir()

    def on_event(e) -> None:
        if e.kind == "planned":
            _out(f"{e.total} PDF(s) found -> {out_dir}")
        elif e.kind == "finished":
            r = e.result
            _out(f"[{e.index + 1}/{e.total}] {r.status.value.upper()}: {r.source}")
            _out(f"    {r.message}" + (f" -> {r.output}" if r.output else "")
                 + (f" ({r.seconds:.1f}s)" if r.seconds else ""))
            for w in r.warnings:
                _out(f"    warning: {w}")

    opts = BatchOptions(inputs=args.inputs, output_dir=out_dir, settings=settings,
                        workers=args.workers, skip_done=not args.reprocess,
                        retry_failed=args.retry_failed, recursive=not args.no_recursive)
    summary = BatchRunner(opts, on_event=on_event).run()
    if not summary.results and not summary.not_processed:
        _out("No PDF files found.")
        return 1
    _out(f"Done: {summary.text()}")
    for r in summary.needs_attention:
        _out(f"  needs attention: {r.source}  ({r.message})")
    if summary.report_path:
        _out(f"Report: {summary.report_path}")
    if args.report:
        args.report.write_text(json.dumps([{
            "source": str(r.source), "status": r.status.value,
            "output": str(r.output) if r.output else None, "plan": r.plan.value,
            "pages": r.pages, "ocr_pages": r.ocr_pages, "message": r.message,
            "warnings": r.warnings, "seconds": r.seconds,
        } for r in summary.results], indent=2), encoding="utf-8")
    failed = summary.count(Status.FAILED)
    return 1 if failed else (3 if summary.stopped else 0)


def cmd_inspect(args: argparse.Namespace) -> int:
    try:
        a = analyze_pdf(args.pdf)
    except PdfOpenError as exc:
        _out(f"ERROR: {exc}")
        return 1
    _out(f"{args.pdf}: {a.page_count} pages ({a.summary})")
    _out(f"{'page':>4}  {'kind':<10} {'chars':>6} {'quality':>7} {'images':>6}  hidden-text")
    for p in a.pages:
        _out(f"{p.number:>4}  {p.kind.value:<10} {p.text_chars:>6} {p.text_quality:>7.2f} "
             f"{p.image_coverage:>6.0%}  {'yes' if p.invisible_text else ''}")
    return 0


def cmd_text(args: argparse.Namespace) -> int:
    try:
        texts = page_texts(args.pdf)
    except PdfOpenError as exc:
        _out(f"ERROR: {exc}")
        return 1
    if args.contains:
        needle = " ".join(args.contains.lower().split())
        hits = [i for i, t in enumerate(texts, 1) if needle in " ".join(t.lower().split())]
        _out(f"'{args.contains}' found on page(s): {hits}" if hits else
             f"'{args.contains}' NOT found")
        return 0 if hits else 1
    for i, t in enumerate(texts, 1):
        _out(f"--- page {i} ---")
        _out(t)
    return 0


def cmd_selftest(args: argparse.Namespace) -> int:
    from scansearch.selftest import run_selftest

    res = run_selftest(args.workdir, load_settings())
    for line in res.lines:
        _out(line)
    _out("SELF-TEST PASSED" if res.passed else "SELF-TEST FAILED")
    return 0 if res.passed else 1


def cmd_sample(args: argparse.Namespace) -> int:
    from scansearch import samples

    args.pdf.parent.mkdir(parents=True, exist_ok=True)
    {"scanned": samples.make_scanned_pdf,
     "digital": samples.make_digital_pdf,
     "mixed": samples.make_mixed_pdf,
     "rotated": lambda p: samples.make_scanned_pdf(p, rotate=90)}[args.kind](args.pdf)
    _out(f"Wrote {args.kind} sample: {args.pdf}")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    _out(f"{APP_NAME} {__version__}  (frozen={paths.is_frozen()}, portable={paths.is_portable()})")
    _out(f"Python        : {sys.version.split()[0]} on {sys.platform}")
    _out(f"App folder    : {paths.app_dir()}")
    _out(f"Data folder   : {paths.data_dir()}")
    _out(f"Default output: {load_settings().resolved_output_dir()}")
    try:
        info = deps.activate_tesseract(load_settings().tesseract_path or None)
        _out(f"Tesseract     : {info.version} at {info.executable} (bundled={info.bundled})")
        _out(f"Languages     : {', '.join(info.languages)}")
    except deps.MissingDependencyError as exc:
        _out(f"Tesseract     : MISSING - {exc}")
        return 1
    import ocrmypdf
    import pikepdf
    import pypdfium2
    _out(f"OCRmyPDF      : {ocrmypdf.__version__}")
    _out(f"pikepdf       : {pikepdf.__version__}")
    _out(f"pypdfium2     : {pypdfium2.version.PYPDFIUM_INFO}")
    return 0


def run_cli(argv: list[str]) -> int:
    from scansearch.logging_setup import setup_logging

    args = _build_parser().parse_args(argv)
    setup_logging(verbose=args.verbose)
    handlers = {"convert": cmd_convert, "inspect": cmd_inspect, "text": cmd_text,
                "selftest": cmd_selftest, "doctor": cmd_doctor, "sample": cmd_sample}
    try:
        return handlers[args.command](args)
    except deps.MissingDependencyError as exc:
        _out(f"ERROR: {exc}")
        return 2
    except KeyboardInterrupt:
        _out("Interrupted.")
        return 130
