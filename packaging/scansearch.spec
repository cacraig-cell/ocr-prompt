# PyInstaller spec for ScanSearch: one-folder build with two executables
# sharing one runtime:
#   ScanSearch      - windowed desktop app (double-click this)
#   ScanSearch-cli  - console version for scripting, self-test and smoke tests
#
# Build:  uv run pyinstaller packaging/scansearch.spec --noconfirm
# Tesseract is copied next to the executables afterwards by build_windows.ps1.

import sys
from pathlib import Path

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
    copy_metadata,
)

ROOT = Path(SPECPATH).parent  # noqa: F821 - provided by PyInstaller

datas = []
binaries = []
hiddenimports = collect_submodules("scansearch")
for pkg in ("fpdf", "pypdfium2", "pypdfium2_raw", "pikepdf", "ocrmypdf"):
    datas += collect_data_files(pkg)
binaries += collect_dynamic_libs("pypdfium2_raw")
for dist in ("ocrmypdf", "pikepdf", "pypdfium2", "fpdf2", "pillow", "pluggy", "scansearch"):
    try:
        datas += copy_metadata(dist)
    except Exception:  # metadata is optional; versions fall back gracefully
        pass

a = Analysis(  # noqa: F821
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["pytest", "IPython", "matplotlib", "numpy.tests", "PyInstaller"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821

common = dict(
    exclude_binaries=True,
    debug=False,
    strip=False,
    upx=False,  # UPX-packed executables trigger more antivirus false positives
)
gui_exe = EXE(pyz, a.scripts, [], name="ScanSearch", console=False, **common)  # noqa: F821
cli_exe = EXE(pyz, a.scripts, [], name="ScanSearch-cli", console=True, **common)  # noqa: F821

COLLECT(  # noqa: F821
    gui_exe,
    cli_exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="ScanSearch",
)
