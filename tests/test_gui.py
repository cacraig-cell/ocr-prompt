"""Drive the real window: add a scanned PDF, click Convert, wait for the result."""

from __future__ import annotations

import os
import sys
import time

import pytest

tk = pytest.importorskip("tkinter")
pytestmark = pytest.mark.ocr


@pytest.fixture
def root():
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        pytest.skip("no display (run under xvfb-run)")
    try:
        r = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk unavailable: {exc}")
    r.withdraw()
    yield r
    r.destroy()


def _pump(root, until, timeout=120):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        root.update()
        if until():
            return
        time.sleep(0.05)
    raise TimeoutError


def test_gui_converts_a_file(root, tmp_path, tesseract, monkeypatch):
    from scansearch import samples
    from scansearch.gui import main_window as mw
    from scansearch.ocr import Status

    monkeypatch.setattr(mw.messagebox, "showerror", lambda *a, **k: None)
    monkeypatch.setattr(mw.messagebox, "showwarning", lambda *a, **k: None)
    win = mw.MainWindow(root)
    _pump(root, lambda: win.tesseract is not None)

    src = samples.make_scanned_pdf(tmp_path / "scan one.pdf")
    win._add([tmp_path])
    assert win.files == [src]
    win.output_var.set(str(tmp_path / "out"))
    win.start()
    _pump(root, lambda: not win._busy() and str(src) in win.results)
    root.update()

    r = win.results[str(src)]
    assert r.status is Status.CONVERTED, r.message
    assert (tmp_path / "out" / "scan one.pdf").is_file()
    assert win.tree.set(str(src), "status") == mw.STATUS_LABELS[Status.CONVERTED]


def test_gui_second_run_skips_and_mirrors_folders(root, tmp_path, tesseract, monkeypatch):
    from scansearch import samples
    from scansearch.gui import main_window as mw
    from scansearch.ocr import Status

    monkeypatch.setattr(mw.messagebox, "showwarning", lambda *a, **k: None)
    (tmp_path / "in" / "sub").mkdir(parents=True)
    src = samples.make_scanned_pdf(tmp_path / "in" / "sub" / "scan.pdf")
    monkeypatch.setattr(mw.filedialog, "askdirectory", lambda **k: str(tmp_path / "in"))
    win = mw.MainWindow(root)
    _pump(root, lambda: win.tesseract is not None)
    win.add_folder()
    win.output_var.set(str(tmp_path / "out"))
    for expected in (Status.CONVERTED, Status.SKIPPED):
        win.results.clear()
        win.start()
        _pump(root, lambda: not win._busy() and str(src) in win.results)
        root.update()
        assert win.results[str(src)].status is expected
    assert (tmp_path / "out" / "sub" / "scan.pdf").is_file()
    assert win.last_report is not None and win.last_report.is_file()
