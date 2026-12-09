import pytest

from scansearch import samples
from scansearch.inspect_pdf import PageKind, PdfOpenError, analyze_pdf, text_quality
from scansearch.ocr import Plan, choose_plan


def test_scanned_pages_detected(tmp_path):
    a = analyze_pdf(samples.make_scanned_pdf(tmp_path / "s.pdf"))
    assert a.page_count == 2
    assert all(p.kind is PageKind.SCANNED for p in a.pages)
    assert all(p.image_coverage > 0.95 for p in a.pages)
    assert choose_plan(a)[0] is Plan.SKIP


def test_digital_pages_detected(tmp_path):
    a = analyze_pdf(samples.make_digital_pdf(tmp_path / "d.pdf"))
    assert all(p.kind is PageKind.TEXT for p in a.pages)
    assert choose_plan(a)[0] is Plan.NONE


def test_mixed_document(tmp_path):
    a = analyze_pdf(samples.make_mixed_pdf(tmp_path / "m.pdf"))
    assert [p.kind for p in a.pages] == [PageKind.TEXT, PageKind.SCANNED, PageKind.SCANNED]
    assert a.pages[2].text_chars > 0  # the small digital stamp
    # A scan with a stamp must not be skipped -> redo mode
    assert choose_plan(a)[0] is Plan.REDO


def test_force_plan(tmp_path):
    a = analyze_pdf(samples.make_digital_pdf(tmp_path / "d.pdf"))
    assert choose_plan(a, force=True)[0] is Plan.FORCE


def test_text_quality_heuristic():
    assert text_quality("The treasurer reported a balance of 412 dollars.") > 0.8
    assert text_quality("�� #$% ^& �") < 0.3
    assert text_quality("") == 0.0


def test_not_a_pdf(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"this is not a pdf")
    with pytest.raises(PdfOpenError):
        analyze_pdf(bad)
