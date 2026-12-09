"""Where the application lives and where user data goes.

Application files (code, bundled Tesseract) and user data (settings, logs,
outputs) are kept apart.  User data defaults to the standard per-user folder
(``%LOCALAPPDATA%\\ScanSearch`` on Windows, ``~/.local/share/ScanSearch`` on
Linux).  Two overrides exist:

* environment variable ``SCANSEARCH_DATA_DIR`` - use that folder;
* *portable mode* - if a file named ``portable.txt`` sits next to the
  application, data is kept in a ``UserData`` folder beside it, so the whole
  application can be carried on a USB stick.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from platformdirs import user_data_dir, user_documents_dir

from scansearch import APP_NAME

PORTABLE_MARKER = "portable.txt"


def is_frozen() -> bool:
    """True when running from a PyInstaller bundle."""
    return bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    """Folder containing the application executable (or the source package)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def bundle_dir() -> Path:
    """Folder holding bundled resources (PyInstaller's ``_internal``)."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", app_dir()))
    return Path(__file__).resolve().parent


def is_portable() -> bool:
    return (app_dir() / PORTABLE_MARKER).is_file()


def data_dir() -> Path:
    """Per-user writable folder for settings, logs and (later) indexes."""
    override = os.environ.get("SCANSEARCH_DATA_DIR")
    if override:
        path = Path(override).expanduser()
    elif is_portable():
        path = app_dir() / "UserData"
    else:
        path = Path(user_data_dir(APP_NAME, appauthor=False, roaming=False))
    path.mkdir(parents=True, exist_ok=True)
    return path


def logs_dir() -> Path:
    path = data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def default_output_dir() -> Path:
    """Default place for searchable PDFs: ``Documents/ScanSearch Output``."""
    if is_portable():
        return app_dir() / "UserData" / "Output"
    return Path(user_documents_dir()) / f"{APP_NAME} Output"
