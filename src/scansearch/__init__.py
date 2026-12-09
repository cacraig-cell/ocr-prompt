"""ScanSearch: turn scanned PDFs into searchable PDFs, locally and offline."""

from importlib.metadata import PackageNotFoundError, version

APP_NAME = "ScanSearch"

try:
    __version__ = version("scansearch")
except PackageNotFoundError:  # running from a PyInstaller bundle without metadata
    from scansearch._build_version import VERSION as __version__  # type: ignore  # noqa: F401
