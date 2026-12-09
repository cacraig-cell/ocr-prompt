"""PyInstaller entry script (kept outside the package so imports are absolute)."""

import sys

from scansearch.app import main

if __name__ == "__main__":
    sys.exit(main())
