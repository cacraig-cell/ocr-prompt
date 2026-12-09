"""OCRmyPDF plugin that forwards progress updates to a Python callback."""

from __future__ import annotations

from collections.abc import Callable

from ocrmypdf import hookimpl

# callback(stage: str, done: float, total: float | None)
ProgressCallback = Callable[[str, float, "float | None"], None]

_global_cb: ProgressCallback | None = None


def set_callback(cb: ProgressCallback | None) -> None:
    global _global_cb
    _global_cb = cb


def _emit(stage: str, done: float, total: float | None) -> None:
    cb = _global_cb
    if cb is not None:
        try:
            cb(stage, done, total)
        except Exception:  # noqa: BLE001 - progress display must never break OCR
            pass


class _ForwardingBar:
    def __init__(self, *, total=None, desc=None, unit=None, disable=False, **kwargs):
        self.total = total
        self.desc = desc or "Working"
        self.done = 0.0

    def __enter__(self):
        _emit(self.desc, 0, self.total)
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def update(self, n=1, *, completed=None):
        self.done = completed if completed is not None else self.done + (n or 0)
        _emit(self.desc, self.done, self.total)


@hookimpl
def get_progressbar_class():
    return _ForwardingBar
