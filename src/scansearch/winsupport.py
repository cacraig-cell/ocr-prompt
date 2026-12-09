"""Windows-specific runtime fixes."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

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


# --- Non-ASCII paths --------------------------------------------------------
# The Windows build of Tesseract cannot handle non-ASCII characters in the
# paths it is given ("Cannot convert character sequence: Illegal byte
# sequence").  That breaks users whose folder names contain accents or other
# scripts, e.g. C:\Users\José.  Tesseract sees two kinds of paths: its
# language-data folder (TESSDATA_PREFIX) and the page images OCRmyPDF writes
# into the temp folder.  Both are redirected to ASCII-only paths when needed.


def short_path(path: Path) -> str | None:
    """Windows 8.3 short form of an existing path (ASCII), if available."""
    if sys.platform != "win32":
        return None
    import ctypes

    buf = ctypes.create_unicode_buffer(32768)
    n = ctypes.windll.kernel32.GetShortPathNameW(str(path), buf, len(buf))  # type: ignore[attr-defined]
    return buf.value if 0 < n < len(buf) else None


def ascii_fallback_root() -> Path:
    """An ASCII-only, user-writable folder for copies Tesseract can read."""
    candidates = [os.environ.get("ProgramData", ""), os.environ.get("PUBLIC", ""),
                  (os.environ.get("SystemDrive", "C:") + "\\")]
    for base in candidates:
        if base and base.isascii():
            root = Path(base) / "ScanSearch"
            try:
                root.mkdir(parents=True, exist_ok=True)
                probe = root / ".write-test"
                probe.write_text("ok", encoding="ascii")
                probe.unlink()
                return root
            except OSError:
                continue
    raise OSError("No ASCII-only writable folder found for OCR working files.")


def ascii_safe_dir(path: Path, fallback_name: str, copy_contents: bool = False) -> Path:
    """Return ``path`` or an equivalent location whose name is plain ASCII.

    Order: the path itself if ASCII, its 8.3 short name, else a folder under
    :func:`ascii_fallback_root` (optionally refreshed with a copy of ``path``).
    """
    if str(path).isascii():
        return path
    short = short_path(path)
    if short and short.isascii():
        return Path(short)
    target = ascii_fallback_root() / fallback_name
    if copy_contents:
        _sync_tree(path, target)
    else:
        target.mkdir(parents=True, exist_ok=True)
    return target


def _sync_tree(src: Path, dst: Path) -> None:
    for item in src.rglob("*"):
        rel = item.relative_to(src)
        out = dst / rel
        if item.is_dir():
            out.mkdir(parents=True, exist_ok=True)
        elif not out.exists() or out.stat().st_size != item.stat().st_size:
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, out)


def use_ascii_safe_temp() -> None:
    """Point this process's temp folder at an ASCII-only path if needed."""
    if sys.platform != "win32":
        return
    current = Path(tempfile.gettempdir())
    safe = ascii_safe_dir(current, "temp")
    if safe != current:
        for var in ("TMP", "TEMP"):
            os.environ[var] = str(safe)
        tempfile.tempdir = str(safe)
