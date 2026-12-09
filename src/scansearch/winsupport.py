"""Windows-specific runtime fixes."""

from __future__ import annotations

import subprocess
import sys

_patched = False


def hide_child_console_windows() -> None:
    """Stop console windows flashing up for every Tesseract call.

    A windowed (no-console) program that starts a console program such as
    ``tesseract.exe`` gets a new black console window per call.  OCRmyPDF does
    not pass ``CREATE_NO_WINDOW``, so we add it as the default for this process.
    """
    global _patched
    if _patched or sys.platform != "win32":
        return
    _patched = True
    flag = subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
    original_init = subprocess.Popen.__init__

    def patched_init(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        if not kwargs.get("creationflags"):
            kwargs["creationflags"] = flag
        original_init(self, *args, **kwargs)

    subprocess.Popen.__init__ = patched_init  # type: ignore[method-assign]
