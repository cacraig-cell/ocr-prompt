"""Check a generated PDF before it replaces anything.

Errors (output is rejected):
  * output cannot be opened
  * page count differs from the original
  * a page's size changed

Warnings (output kept, document flagged for review):
  * a page that was OCR'd still has no searchable text (blank page,
    photograph, handwriting, or very poor scan)
  * a page that had text before has less text afterwards
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from scansearch.inspect_pdf import PdfAnalysis, PdfOpenError, analyze_pdf

SIZE_TOLERANCE_PT = 2.0


@dataclass
class ValidationReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    text_chars_per_page: list[int] = field(default_factory=list)


def validate_output(original: PdfAnalysis, output: Path, ocr_pages: list[int]) -> ValidationReport:
    report = ValidationReport()
    try:
        result = analyze_pdf(output)
    except PdfOpenError as exc:
        report.errors.append(f"output PDF cannot be opened ({exc})")
        return report

    report.text_chars_per_page = [p.text_chars for p in result.pages]
    if result.page_count != original.page_count:
        report.errors.append(
            f"page count changed from {original.page_count} to {result.page_count}"
        )
        return report

    no_text: list[int] = []
    for before, after in zip(original.pages, result.pages, strict=True):
        if (abs(before.width - after.width) > SIZE_TOLERANCE_PT
                or abs(before.height - after.height) > SIZE_TOLERANCE_PT):
            report.errors.append(
                f"page {before.number} size changed "
                f"({before.width:.0f}x{before.height:.0f} -> {after.width:.0f}x{after.height:.0f})"
            )
        if before.number in ocr_pages and after.text_chars == 0 and before.object_count > 0:
            no_text.append(before.number)
        if before.text_chars > 50 and after.text_chars < before.text_chars * 0.5:
            report.warnings.append(
                f"page {before.number} has less searchable text than the original"
            )
    if no_text:
        report.warnings.append(
            "no text was recognized on page(s) " + ", ".join(map(str, no_text))
            + " (blank, photo, handwriting or a poor scan?)"
        )
    return report
