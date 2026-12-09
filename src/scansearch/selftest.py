"""Built-in self-test: OCR a generated scan and check the recognized text.

Runs entirely offline in a temporary folder.  Used by the Windows build's
smoke test and available to users ("Help > Run self-test" / ``selftest``).
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from scansearch import deps, samples
from scansearch.config import Settings
from scansearch.inspect_pdf import page_texts
from scansearch.ocr import Status, convert_pdf, sha256_file
from scansearch.quality import char_error_rate, word_recall

MAX_CER = 0.05
MIN_RECALL = 0.95


@dataclass
class SelfTestResult:
    passed: bool
    lines: list[str] = field(default_factory=list)

    def add(self, ok: bool, text: str) -> None:
        self.lines.append(("PASS  " if ok else "FAIL  ") + text)
        if not ok:
            self.passed = False


def run_selftest(workdir: Path | None = None, settings: Settings | None = None) -> SelfTestResult:
    res = SelfTestResult(passed=True)
    settings = settings or Settings()
    try:
        info = deps.activate_tesseract(settings.tesseract_path or None)
    except deps.MissingDependencyError as exc:
        res.add(False, f"Tesseract available: {exc}")
        return res
    res.add(True, f"Tesseract {info.version} found at {info.executable}"
                  f"{' (bundled)' if info.bundled else ''}")
    langs = ", ".join(info.languages)
    res.add("eng" in info.languages, f"English language data installed ({langs})")

    with tempfile.TemporaryDirectory(prefix="scansearch-selftest-") as tmp:
        base = Path(workdir) if workdir else Path(tmp)
        src_dir, out_dir = base / "input folder", base / "output folder"  # spaces on purpose
        src_dir.mkdir(parents=True, exist_ok=True)
        scan = samples.make_scanned_pdf(src_dir / "sample scan.pdf")
        before = sha256_file(scan)
        r = convert_pdf(scan, out_dir, settings, overwrite=True)
        res.add(r.status is Status.CONVERTED, f"Conversion status: {r.status.value} {r.message}")
        if r.output is None:
            return res
        texts = page_texts(r.output)
        expected = samples.expected_text()
        res.add(len(texts) == len(expected), f"Page count preserved ({len(texts)})")
        for i, (exp, got) in enumerate(zip(expected, texts, strict=False), 1):
            cer, rec = char_error_rate(exp, got), word_recall(exp, got)
            res.add(cer <= MAX_CER and rec >= MIN_RECALL,
                    f"Page {i} accuracy: {100 * (1 - cer):.1f}% characters, "
                    f"{100 * rec:.0f}% of words searchable")
        res.add("Riverside" in "".join(texts), "Searching for 'Riverside' finds a match")
        res.add(sha256_file(scan) == before, "Original file unchanged")
    return res
