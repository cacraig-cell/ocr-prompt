"""Application entry point: GUI with no arguments, command line otherwise."""

from __future__ import annotations

import multiprocessing
import os
import sys


def _ensure_streams() -> None:
    # A windowed (no console) Windows build has no stdout/stderr at all.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115


def main(argv: list[str] | None = None) -> int:
    multiprocessing.freeze_support()  # required for OCRmyPDF workers in a frozen app
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        return main_gui()
    _ensure_streams()
    from scansearch.cli import run_cli

    return run_cli(argv)


def main_gui() -> int:
    multiprocessing.freeze_support()
    _ensure_streams()
    from scansearch.winsupport import hide_child_console_windows

    hide_child_console_windows()
    from scansearch.gui.main_window import run_gui

    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
