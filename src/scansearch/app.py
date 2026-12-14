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


def _setup_multiprocessing() -> None:
    multiprocessing.freeze_support()  # required for OCRmyPDF workers in a frozen app
    # Same start method on every OS (Windows only has "spawn"); "fork" from a
    # multi-threaded process (GUI, batch runner) can deadlock on Linux.
    try:
        multiprocessing.set_start_method("spawn")
    except RuntimeError:
        pass  # already set


def main(argv: list[str] | None = None) -> int:
    _setup_multiprocessing()
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        return main_gui()
    _ensure_streams()
    from scansearch.cli import run_cli

    return run_cli(argv)


def main_gui() -> int:
    _setup_multiprocessing()
    _ensure_streams()
    from scansearch.winsupport import hide_child_console_windows

    hide_child_console_windows()
    from scansearch.gui.main_window import run_gui

    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
