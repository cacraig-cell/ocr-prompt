# Packaging the Windows app

## Decision: PyInstaller one-folder build, shipped as a portable ZIP

| Option | Verdict |
|---|---|
| PyInstaller **one-file** | Rejected. Unpacks ~150 MB to a temp folder on every launch (slow start), is flagged by antivirus more often, and Tesseract must exist as real files anyway. |
| PyInstaller **one-folder** in a ZIP | **Chosen.** Fast start, transparent layout, fewer false positives, simplest reliable option. Extract anywhere and run. |
| Windows installer (Inno Setup / MSI) | Later, optional, wrapping the same folder (Start-menu shortcut, uninstaller). |
| Nuitka / Briefcase / embedded Python | More complexity for no clear gain here. |

## Layout of the built app

```
ScanSearch/
  ScanSearch.exe        windowed app (double-click)
  ScanSearch-cli.exe    console version (scripts, self-test, troubleshooting)
  _internal/            Python runtime + libraries (PyInstaller)
  tesseract/            tesseract.exe + DLLs + tessdata (eng, osd, configs)
  licenses/             third-party license texts
  README.txt
```

Both executables share one `_internal` folder. The app finds `tesseract\` next to itself
and uses it for its own process only — nothing is installed or changed on the PC.
No administrator rights are needed.

## Where Tesseract comes from

The CI job installs the UB Mannheim Tesseract build with Chocolatey (which verifies the
installer checksum) and copies `tesseract.exe`, its DLLs and the `eng` + `osd` language
data into the app folder. Tesseract and its libraries are Apache-2.0/BSD-style licensed
and may be redistributed; the notices are included under `licenses/`.

To add languages later, copy more `*.traineddata` files (from
<https://github.com/tesseract-ocr/tessdata>) into `tesseract\tessdata\`, or pass
`-Languages eng,osd,deu` to the build script.

## Building

Automatic: `.github/workflows/ci.yml` → job **Build portable Windows app** on every push.

Manually on Windows (PowerShell 7):

```powershell
choco install tesseract -y
uv sync --frozen --no-dev --group build
pwsh packaging\build_windows.ps1
pwsh packaging\smoke_test.ps1 -AppDir dist\ScanSearch
```

Output: `dist\ScanSearch\` and `dist\ScanSearch-<version>-windows-x64.zip` (+ `.sha256`).

## Smoke test (runs in CI on a fresh Windows runner)

`packaging/smoke_test.ps1`:

- copies the app into a new folder whose path contains spaces and non-ASCII characters;
- hides the system-wide Tesseract and strips `PATH` to Windows system folders (no Python,
  no uv, no dev tools);
- runs `doctor` (must report the *bundled* Tesseract) and `selftest`;
- converts generated scanned, mixed, rotated and digital PDFs and checks with `text
  --contains` that the expected words are searchable;
- verifies the originals are byte-for-byte unchanged;
- repeats a conversion with `TEMP` set to a folder with accented characters (users like
  `C:\Users\José`);
- launches `ScanSearch.exe` and checks it stays running and finds the bundled Tesseract.

## Linux build (development check only)

```bash
uv sync --group build && uv run pyinstaller packaging/scansearch.spec --noconfirm
dist/ScanSearch/ScanSearch-cli selftest   # uses the system Tesseract
```
