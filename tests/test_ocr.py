"""End-to-end OCR tests on synthetic documents (need Tesseract)."""

from __future__ import annotations

from pathlib import Path

import pytest

from scansearch import samples
from scansearch.config import Settings
from scansearch.inspect_pdf import analyze_pdf, page_texts
from scansearch.ocr import Plan, Status, convert_pdf, find_pdfs, sha256_file
from scansearch.quality import char_error_rate, word_recall

pytestmark = pytest.mark.ocr

FAST = Settings(jobs=2)


def _check_accuracy(output: Path, max_cer: float = 0.03) -> None:
    for expected, got in zip(samples.expected_text(), page_texts(output), strict=True):
        assert char_error_rate(expected, got) <= max_cer, got
        assert word_recall(expected, got) >= 0.97, got


def test_scanned_pdf_becomes_searchable(tmp_path, tesseract):
    (tmp_path / "in").mkdir()
    src = samples.make_scanned_pdf(tmp_path / "in" / "scan.pdf")
    before = sha256_file(src)
    r = convert_pdf(src, tmp_path / "out", FAST)
    assert r.status is Status.CONVERTED, r.message
    assert r.plan is Plan.SKIP and r.ocr_pages == [1, 2]
    assert r.output == tmp_path / "out" / "scan.pdf"
    assert sha256_file(src) == before, "original must be unchanged"
    assert analyze_pdf(r.output).page_count == 2
    _check_accuracy(r.output)


def test_page_appearance_preserved(tmp_path, tesseract):
    """The output page images must look the same as the original pages."""
    import pypdfium2 as pdfium
    from PIL import ImageChops

    src = samples.make_scanned_pdf(tmp_path / "scan.pdf")
    r = convert_pdf(src, tmp_path / "out", FAST)
    a, b = pdfium.PdfDocument(str(src)), pdfium.PdfDocument(str(r.output))
    for i in range(len(a)):
        ia = a[i].render(scale=1).to_pil().convert("L")
        ib = b[i].render(scale=1).to_pil().convert("L")
        assert ia.size == ib.size
        diff = ImageChops.difference(ia, ib)
        mean = sum(i * n for i, n in enumerate(diff.histogram())) / (ia.size[0] * ia.size[1])
        assert mean < 1.0, f"page {i + 1} looks different (mean diff {mean:.2f})"


def test_noisy_scan(tmp_path, tesseract):
    src = samples.make_scanned_pdf(tmp_path / "noisy.pdf", noise=True)
    r = convert_pdf(src, tmp_path / "out", FAST)
    assert r.status is Status.CONVERTED
    _check_accuracy(r.output, max_cer=0.05)


def test_rotated_scan_is_fixed(tmp_path, tesseract):
    src = samples.make_scanned_pdf(tmp_path / "rot.pdf", rotate=90)
    r = convert_pdf(src, tmp_path / "out", FAST)
    assert r.status is Status.CONVERTED, (r.message, r.warnings)
    _check_accuracy(r.output, max_cer=0.05)
    assert all(p.rotation in (90, 270) for p in analyze_pdf(r.output).pages)


def test_digital_pdf_left_untouched(tmp_path, tesseract):
    src = samples.make_digital_pdf(tmp_path / "digital.pdf")
    r = convert_pdf(src, tmp_path / "out", FAST)
    assert r.status is Status.ALREADY_SEARCHABLE
    assert sha256_file(r.output) == sha256_file(src)  # exact copy, not re-processed


def test_mixed_pdf_all_pages_searchable(tmp_path, tesseract):
    src = samples.make_mixed_pdf(tmp_path / "mixed.pdf")
    r = convert_pdf(src, tmp_path / "out", FAST)
    assert r.status is Status.CONVERTED, r.message
    assert r.plan is Plan.REDO
    texts = page_texts(r.output)
    assert len(texts) == 3
    assert "Riverside" in texts[0]                       # digital text kept
    assert "Riverside" in texts[1]                       # scanned page OCR'd
    assert "surveyor" in texts[2]                        # stamped scan OCR'd too
    assert "Exhibit 7" in texts[2]                       # digital stamp kept


def test_blank_scan_flagged_for_review(tmp_path, tesseract):
    src = samples.make_scanned_pdf(tmp_path / "blank.pdf", pages=[[]])
    r = convert_pdf(src, tmp_path / "out", FAST)
    assert r.status is Status.NEEDS_REVIEW
    assert any("no text was recognized" in w for w in r.warnings)


def test_corrupt_pdf_reports_failure(tmp_path, tesseract):
    bad = tmp_path / "broken.pdf"
    bad.write_bytes(b"%PDF-1.4\n garbage garbage")
    r = convert_pdf(bad, tmp_path / "out", FAST)
    assert r.status is Status.FAILED and r.message
    assert not list((tmp_path / "out").glob("*.pdf")) if (tmp_path / "out").exists() else True


def test_existing_output_not_overwritten(tmp_path, tesseract):
    src = samples.make_scanned_pdf(tmp_path / "scan.pdf")
    out = tmp_path / "out"
    out.mkdir()
    (out / "scan.pdf").write_bytes(b"keep me")
    r = convert_pdf(src, out, FAST)
    assert r.output == out / "scan (2).pdf"
    assert (out / "scan.pdf").read_bytes() == b"keep me"


def test_output_dir_equal_to_input_dir_refused(tmp_path, tesseract):
    src = samples.make_scanned_pdf(tmp_path / "scan.pdf")
    r = convert_pdf(src, tmp_path, FAST, overwrite=True)
    assert r.status is Status.FAILED
    assert "same as the input folder" in r.message


def test_paths_with_spaces_and_unicode(tmp_path, tesseract):
    folder = tmp_path / "My Scans – Ärchive 1923"
    folder.mkdir()
    src = samples.make_scanned_pdf(folder / "minutes of meeting.pdf")
    r = convert_pdf(src, tmp_path / "Output Folder", FAST)
    assert r.status is Status.CONVERTED, r.message


def test_no_leftover_temp_files(tmp_path, tesseract):
    src = samples.make_scanned_pdf(tmp_path / "scan.pdf")
    convert_pdf(src, tmp_path / "out", FAST)
    assert [p.name for p in (tmp_path / "out").iterdir()] == ["scan.pdf"]


def test_find_pdfs_recursive(tmp_path):
    (tmp_path / "a" / "b").mkdir(parents=True)
    for p in ("a/1.pdf", "a/b/2.PDF", "a/notes.txt"):
        (tmp_path / p).write_bytes(b"%PDF-1.4")
    found = find_pdfs([tmp_path / "a", tmp_path / "a" / "1.pdf"])
    assert sorted(p.name for p in found) == ["1.pdf", "2.PDF"]
    assert [p.name for p in find_pdfs([tmp_path / "a"], recursive=False)] == ["1.pdf"]


def test_rotation_disabled(tmp_path, tesseract):
    """Regression: turning off rotation must not break conversion."""
    src = samples.make_scanned_pdf(tmp_path / "scan.pdf")
    r = convert_pdf(src, tmp_path / "out", Settings(jobs=2, rotate_pages=False))
    assert r.status is Status.CONVERTED, r.message
