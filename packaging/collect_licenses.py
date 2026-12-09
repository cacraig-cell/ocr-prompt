"""Gather license texts for everything shipped in the Windows build.

Usage:  python packaging/collect_licenses.py <dist folder>

Writes <dist>/licenses/ with one folder per Python package (copied from its
installed metadata), Python's own license, Tesseract's Apache-2.0 notice and
a THIRD_PARTY_NOTICES.txt summary.
"""

from __future__ import annotations

import shutil
import sys
from importlib.metadata import distributions
from pathlib import Path

SKIP = {"pyinstaller", "pyinstaller-hooks-contrib", "pytest", "ruff", "pluggy-dev",
        "iniconfig", "pygments", "altgraph", "setuptools", "pip", "packaging",
        "pefile", "pywin32-ctypes"}


def main(dist: Path) -> None:
    out = dist / "licenses"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    lines = ["ScanSearch bundles the following open-source components.", ""]
    apache_text: Path | None = None
    for d in sorted(distributions(), key=lambda d: d.metadata["Name"].lower()):
        name = d.metadata["Name"]
        if name.lower() in SKIP:
            continue
        lic = d.metadata.get("License-Expression") or d.metadata.get("License") or ""
        if len(lic) > 80:
            lic = lic.splitlines()[0][:80]
        lines.append(f"{name} {d.version}  -  {lic or 'see license files'}")
        target = out / f"{name}-{d.version}"
        for f in d.files or []:
            parts = [p.lower() for p in f.parts]
            if any(p.startswith(("licen", "copying", "notice", "authors")) for p in parts):
                src = Path(d.locate_file(f))
                if src.is_file():
                    dest = target / Path(*f.parts[1:]) if len(f.parts) > 1 else target / f.name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dest)
                    if src.name == "Apache-2.0.txt" and apache_text is None:
                        apache_text = src
    py_license = Path(sys.base_prefix) / "LICENSE.txt"
    if py_license.is_file():
        shutil.copy2(py_license, out / "Python-LICENSE.txt")
    lines.append(f"Python {sys.version.split()[0]}  -  PSF-2.0")

    tess = out / "Tesseract-OCR"
    tess.mkdir()
    (tess / "NOTICE.txt").write_text(
        "Tesseract OCR (https://github.com/tesseract-ocr/tesseract) is licensed under the\n"
        "Apache License 2.0. The Windows binaries are the UB Mannheim build\n"
        "(https://github.com/UB-Mannheim/tesseract). Leptonica and the other bundled\n"
        "libraries are under their own permissive licenses (BSD-2-Clause, libpng, zlib,\n"
        "libtiff, libjpeg, giflib, libwebp, ICU). Language data from\n"
        "https://github.com/tesseract-ocr/tessdata is Apache-2.0.\n", encoding="utf-8")
    if apache_text:
        shutil.copy2(apache_text, tess / "Apache-2.0.txt")
    lines.append("Tesseract OCR + Leptonica + language data  -  Apache-2.0 / BSD "
                 "(see Tesseract-OCR)")
    (out / "THIRD_PARTY_NOTICES.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote licenses for {len(lines) - 2} components to {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
