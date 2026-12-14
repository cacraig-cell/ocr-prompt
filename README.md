# ScanSearch

Turn scanned PDFs into **searchable PDFs** (Ctrl+F works) — locally, offline, free.

- Pages keep their exact original appearance; an invisible text layer is added.
- Original files are never modified (checked with a SHA-256 fingerprint).
- Detects which pages actually need OCR — including scans that carry only a small
  digital stamp, and old garbled OCR layers — and leaves good digital PDFs untouched.
- Every output is validated (opens, page count, page sizes, text present).
- No cloud services, no accounts, no subscriptions.

> **Status:** Phase 1 (searchable PDF conversion) + minimal desktop app.
> The portable Windows build is produced by GitHub Actions, passes an automated
> clean-folder smoke test, and has been validated manually on Windows 11. Batch automation, search library and local AI
> research features come next (see [Roadmap](#roadmap)).

## Download and run (Windows 10/11, 64-bit)

Until official releases exist, every push builds a test version:

1. Open the repository's **Actions** tab → latest **CI** run on the branch → **Artifacts**.
2. Download **ScanSearch-windows-x64** and extract the ZIP.
3. Double-click **ScanSearch.exe** inside the extracted folder. No Python or installer needed.

Full manual test steps: [docs/WINDOWS_TEST_CHECKLIST.md](docs/WINDOWS_TEST_CHECKLIST.md).

## Using it

1. **Add PDF files…** or **Add folder…** (subfolders are included).
2. Choose where searchable copies go (default `Documents\ScanSearch Output`).
3. Click **Convert**. Double-click a finished row to open the PDF.

| Status | Meaning |
|---|---|
| Searchable ✓ | OCR added and checked |
| Already searchable | The PDF already had good text; copied unchanged |
| Check ⚠ | Converted, but some pages produced no text (blank, photo, handwriting, poor scan) |
| Failed ✗ | Not converted; double-click for the reason (e.g. password-protected) |

Command line (also in the Windows build as `ScanSearch-cli.exe`):

```
scansearch convert "C:\Scans" -o "D:\Searchable"   # files or folders
scansearch inspect file.pdf                           # which pages need OCR
scansearch text file.pdf --contains "phrase"          # verify searchability
scansearch selftest                                   # end-to-end check
scansearch doctor                                     # dependency/folder info
```

## Where things are stored

| What | Where |
|---|---|
| Application | wherever you extracted it (any folder, spaces OK) |
| Settings, logs | `%LOCALAPPDATA%\ScanSearch` (Linux: `~/.local/share/ScanSearch`) |
| Searchable PDFs | `Documents\ScanSearch Output` unless you choose another folder |
| Portable mode | create `portable.txt` next to `ScanSearch.exe` → data stays in `UserData\` beside it |

Logs never contain document text. Override the data folder with `SCANSEARCH_DATA_DIR`.

## Development

Requirements: [uv](https://docs.astral.sh/uv/), Tesseract (`sudo apt install tesseract-ocr`
on Linux; `choco install tesseract` on Windows).

```bash
uv sync                      # creates .venv from uv.lock
uv run pytest                # tests (GUI test needs a display: xvfb-run -a uv run pytest)
uv run ruff check src tests packaging
uv run scansearch selftest
uv run scansearch-gui        # desktop app
```

Tests generate synthetic PDFs with known text — no real documents are used or committed.

## Documentation

- [Architecture and technology choices](docs/ARCHITECTURE.md)
- [Packaging the Windows app](docs/PACKAGING.md)
- [Releasing](docs/RELEASING.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Windows test checklist](docs/WINDOWS_TEST_CHECKLIST.md)

## Roadmap

1. ✅ Searchable PDF conversion engine + tests
2. ✅ Portable Windows build validated on a real PC (Windows 11)
3. Batch automation: file-hash tracking, resume, skip unchanged, retries, reports
4. Search library: SQLite FTS5 index, phrase search, page numbers, snippets
5. Optional local AI research with page-level citations (no cloud APIs)

## License

MIT for ScanSearch's own code. The Windows build bundles third-party open-source
components under their own licenses (Apache-2.0, MPL-2.0, BSD, MIT, LGPL-3.0); see the
`licenses` folder in the download.
