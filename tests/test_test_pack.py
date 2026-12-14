"""The manual-testing pack generator builds the promised layout."""

import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import make_test_pack  # noqa: E402

from scansearch.inspect_pdf import PageKind, analyze_pdf  # noqa: E402


def test_pack_layout(tmp_path):
    zpath = tmp_path / "pack.zip"
    make_test_pack.build(zpath)
    with zipfile.ZipFile(zpath) as zf:
        names = zf.namelist()
        zf.extractall(tmp_path)
    pdfs = [n for n in names if n.endswith(".pdf")]
    assert len(pdfs) == 12
    assert sum(1 for n in pdfs if "/subfolder/" in n) == 4
    root = tmp_path / "ScanSearch-test-pack"
    pages = {n: analyze_pdf(tmp_path / n).page_count for n in pdfs if "broken" not in n}
    assert sum(1 for c in pages.values() if c >= 3) >= 2
    assert analyze_pdf(root / "typed-memo.pdf").pages[0].kind is PageKind.TEXT
    assert analyze_pdf(root / "harbor-report.pdf").pages[0].kind is PageKind.SCANNED
    assert not (root / "broken.pdf").read_bytes().startswith(b"%PDF")
    assert "Quillfeather" in (root / "SEARCH-WORDS.txt").read_text(encoding="utf-8")


def test_pack_is_reproducible(tmp_path):
    a, b = tmp_path / "a.zip", tmp_path / "b.zip"
    make_test_pack.build(a)
    make_test_pack.build(b)
    assert a.read_bytes() == b.read_bytes()
