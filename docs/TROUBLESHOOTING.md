# Troubleshooting

Start with **Help → Run self-test** (or `ScanSearch-cli.exe selftest`) and
`ScanSearch-cli.exe doctor`. Logs: **Help → Open log folder**
(`%LOCALAPPDATA%\ScanSearch\logs`). Logs never contain document text.

| Problem | Fix |
|---|---|
| “Windows protected your PC” | App isn’t code-signed yet: **More info → Run anyway**. |
| “Tesseract OCR was not found” | The ZIP wasn’t fully extracted, or `tesseract\` was moved away from `ScanSearch.exe`. Re-extract the whole ZIP (don’t run it from inside the ZIP viewer). |
| App doesn’t start from inside the ZIP | Extract first (right-click → Extract All). |
| Antivirus quarantines a file | Unsigned PyInstaller apps sometimes trigger false positives. Restore it / add an exception, and please report it. |
| “password-protected” | Remove the password (open in a PDF reader and *Print to PDF*), then convert the copy. |
| “digitally signed” | Adding OCR would invalidate the signature, so the file is left alone by design. |
| Status **Check ⚠**: “no text was recognized on page N” | Usually blank pages, photos or handwriting. For faint scans, rescan at 300 dpi. |
| Text in a digital PDF can’t be found | Its fonts may be broken (garbled text). Tick **Force OCR on all pages** and convert again. |
| Wrong language | Only English (`eng`) is bundled for now. More languages: see PACKAGING.md. |
| “Another conversion is already running” | Only one batch runs at a time. Wait for the other ScanSearch window / command prompt to finish (or close it). |
| A file shows **Done before** but you want it redone | Untick **Skip files converted before**, or use `--reprocess`. |
| A failed file isn’t retried | Permanent failures (password, damaged file) are only retried when the file changes, or with **Retry failed** / `--retry-failed`. |
| You found `name (2).pdf` in the output | The original output name was taken by a file ScanSearch didn’t create, or that was edited after conversion. It is never overwritten. |
| Very slow | OCR takes roughly 1–5 s per page per CPU core. Large batches run unattended. |

Reporting a bug: include the output of `ScanSearch-cli.exe doctor` and the relevant lines of
the log file — never attach private documents.
