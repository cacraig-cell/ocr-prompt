"""Logging: a rotating log file in the user data folder.

Logs contain file names, page counts, timings and errors - never the text
content of documents.
"""

from __future__ import annotations

import logging
import logging.handlers
import sys

from scansearch import paths

_configured = False


def setup_logging(verbose: bool = False, console: bool = True) -> None:
    global _configured
    if _configured:
        return
    _configured = True
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    try:
        fh = logging.handlers.RotatingFileHandler(
            paths.logs_dir() / "scansearch.log", maxBytes=2_000_000, backupCount=3,
            encoding="utf-8",
        )
        fh.setFormatter(fmt)
        fh.setLevel(logging.INFO)
        root.addHandler(fh)
    except OSError:
        pass  # a read-only data folder must not stop the app
    if console and sys.stderr is not None:
        ch = logging.StreamHandler(sys.stderr)
        ch.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
        ch.setLevel(logging.DEBUG if verbose else logging.WARNING)
        root.addHandler(ch)
    # OCRmyPDF is chatty at INFO; keep its details in the file only.
    logging.getLogger("ocrmypdf").setLevel(logging.INFO)
    for noisy in ("PIL", "pikepdf", "fpdf", "fontTools"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
