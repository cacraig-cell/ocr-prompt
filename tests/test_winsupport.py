import sys
from pathlib import Path

import pytest

from scansearch import winsupport


def test_ascii_path_unchanged(tmp_path):
    p = tmp_path / "plain"
    p.mkdir()
    assert winsupport.ascii_safe_dir(p, "x") == p


def test_non_ascii_path_redirected_with_copy(tmp_path, monkeypatch):
    src = tmp_path / "Jos\u00e9 tessdata"
    (src / "configs").mkdir(parents=True)
    (src / "eng.traineddata").write_bytes(b"data")
    (src / "configs" / "hocr").write_text("tessedit_create_hocr 1")
    fallback = tmp_path / "ascii-root"
    monkeypatch.setattr(winsupport, "short_path", lambda p: None)
    monkeypatch.setattr(winsupport, "ascii_fallback_root", lambda: fallback)
    out = winsupport.ascii_safe_dir(src, "tessdata", copy_contents=True)
    if not str(tmp_path).isascii():
        pytest.skip("temp folder itself is not ASCII")
    assert out == fallback / "tessdata"
    assert (out / "eng.traineddata").read_bytes() == b"data"
    assert (out / "configs" / "hocr").is_file()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_fallback_root_is_ascii_and_writable():
    root = winsupport.ascii_fallback_root()
    assert str(root).isascii() and root.is_dir()


def test_short_path_none_off_windows():
    if sys.platform != "win32":
        assert winsupport.short_path(Path(".")) is None
