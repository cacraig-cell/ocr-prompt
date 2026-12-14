"""Locate and check external OCR dependencies (Tesseract).

Search order for ``tesseract``:

1. ``Settings.tesseract_path`` (explicit user choice)
2. the copy bundled with the Windows build: ``<app folder>/tesseract/``
3. the system ``PATH``
4. common Windows install folders (``Program Files\\Tesseract-OCR``)

When found, its folder is put first on ``PATH`` for this process only, so
OCRmyPDF uses exactly this copy. Nothing outside the process is changed.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from scansearch import paths

log = logging.getLogger(__name__)

EXE = "tesseract.exe" if sys.platform == "win32" else "tesseract"


class MissingDependencyError(RuntimeError):
    """A required external program is missing or broken."""


@dataclass
class TesseractInfo:
    executable: Path
    version: str
    languages: list[str] = field(default_factory=list)
    bundled: bool = False


def _no_window_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


def _candidates(explicit: str | None) -> list[tuple[Path, bool]]:
    found: list[tuple[Path, bool]] = []
    if explicit:
        p = Path(explicit).expanduser()
        found.append((p / EXE if p.is_dir() else p, False))
    bundled = paths.app_dir() / "tesseract" / EXE
    found.append((bundled, True))
    on_path = shutil.which("tesseract")
    if on_path:
        found.append((Path(on_path), False))
    if sys.platform == "win32":
        for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            base = os.environ.get(var)
            if base:
                found.append((Path(base) / "Tesseract-OCR" / EXE, False))
                found.append((Path(base) / "Programs" / "Tesseract-OCR" / EXE, False))
    return found


def _run(exe: Path, *args: str) -> str:
    proc = subprocess.run(
        [str(exe), *args], capture_output=True, text=True, timeout=60,
        creationflags=_no_window_flags(), errors="replace",
    )
    if proc.returncode != 0:
        raise MissingDependencyError(
            f"{exe} {' '.join(args)} failed (exit {proc.returncode}): {proc.stderr.strip()[:300]}"
        )
    return (proc.stdout or "") + (proc.stderr or "")


def probe_tesseract(exe: Path) -> TesseractInfo:
    """Run ``tesseract --version`` and ``--list-langs``; raise if unusable."""
    out = _run(exe, "--version")
    m = re.search(r"tesseract\s+v?(\d+\.\d+(?:\.\d+)?)", out, re.IGNORECASE)
    version = m.group(1) if m else "unknown"
    langs_out = _run(exe, "--list-langs")
    langs = [ln.strip() for ln in langs_out.splitlines()
             if ln.strip() and not ln.lower().startswith("list of available")]
    return TesseractInfo(executable=exe, version=version, languages=sorted(langs))


def find_tesseract(explicit: str | None = None) -> TesseractInfo:
    errors: list[str] = []
    for exe, bundled in _candidates(explicit):
        if not exe.is_file():
            continue
        if bundled:
            _set_bundled_env(exe)
        try:
            info = probe_tesseract(exe)
        except (OSError, subprocess.SubprocessError, MissingDependencyError) as exc:
            errors.append(f"{exe}: {exc}")
            continue
        info.bundled = bundled
        return info
    detail = ("\n  " + "\n  ".join(errors)) if errors else ""
    raise MissingDependencyError(
        "Tesseract OCR was not found. The Windows download of ScanSearch includes it in "
        "the 'tesseract' folder next to the program - make sure the whole ZIP was extracted. "
        "On Linux install it with: sudo apt install tesseract-ocr" + detail
    )


def _set_bundled_env(exe: Path) -> None:
    tessdata = exe.parent / "tessdata"
    if tessdata.is_dir():
        if sys.platform == "win32":
            from scansearch.winsupport import ascii_safe_dir

            tessdata = ascii_safe_dir(tessdata, "tessdata", copy_contents=True)
        os.environ["TESSDATA_PREFIX"] = str(tessdata)


def activate_tesseract(explicit: str | None = None) -> TesseractInfo:
    """Find Tesseract and make it the one OCRmyPDF will use (this process only)."""
    from scansearch.winsupport import use_ascii_safe_temp

    use_ascii_safe_temp()  # Tesseract on Windows cannot read non-ASCII temp paths
    # One thread per Tesseract process. Parallelism comes from running several
    # pages/files at once; letting each Tesseract also spawn OpenMP threads
    # oversubscribes the CPU and was measured to be up to 70x slower.
    os.environ.setdefault("OMP_THREAD_LIMIT", "1")
    info = find_tesseract(explicit)
    folder = str(info.executable.parent)
    current = os.environ.get("PATH", "")
    if not current.split(os.pathsep)[:1] == [folder]:
        os.environ["PATH"] = folder + os.pathsep + current
    log.info("Using Tesseract %s at %s (bundled=%s, languages=%s)",
             info.version, info.executable, info.bundled, ",".join(info.languages))
    return info


def check_languages(info: TesseractInfo, wanted: list[str]) -> list[str]:
    """Return the requested languages that are not installed."""
    return [lang for lang in wanted if lang not in info.languages]
