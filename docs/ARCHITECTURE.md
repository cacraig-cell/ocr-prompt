# Architecture

## Technology choices

| Need | Choice | Why |
|---|---|---|
| OCR engine | **Tesseract 5** (LSTM) | Most accurate mature free engine for printed text; Apache-2.0; offline; well-supported Windows builds (UB Mannheim). |
| Searchable-PDF pipeline | **OCRmyPDF 17** | Industry standard. Keeps original page images untouched and adds an invisible, correctly positioned text layer; handles rotation, mixed pages, PDF/A, many PDF edge cases. Reimplementing this would be worse. |
| Rasterizer | **pypdfium2** (via OCRmyPDF) | OCRmyPDF 17 rasterizes with PDFium and writes PDF/A itself, so **Ghostscript is not needed**. That removes the hardest Windows dependency (and its AGPL license). |
| PDF inspection / text extraction | **pypdfium2** | Already required; Apache/BSD licensed. |
| GUI | **Tkinter (ttk)** | Ships with Python, packages reliably, no extra runtime. Can be swapped later without touching the engine. |
| Packaging | **PyInstaller one-folder** in a ZIP | See [PACKAGING.md](PACKAGING.md). |
| Dependencies | **uv** + `uv.lock` | Reproducible installs on Linux and Windows. |

### Why not PyMuPDF?

PyMuPDF is excellent but **AGPL-3.0**: shipping it inside the Windows app would put the
whole distributed app under AGPL terms. pypdfium2 covers inspection and text extraction
with permissive licenses, so the bundle stays MIT-compatible. PyMuPDF can still be
reconsidered later if a feature truly needs it.

### Alternatives considered

- **Ghostscript** – no longer needed (see above).
- **PyMuPDF's built-in Tesseract OCR** – simpler packaging, but rebuilds pages rather than
  adding a text layer to the original, weaker handling of mixed/rotated documents, AGPL.
- **RapidOCR / PaddleOCR (ONNX)** – good on some scripts, but large models, heavier runtime,
  and Tesseract is more accurate on typical printed English documents. OCRmyPDF supports
  it as a plugin, so it can be evaluated later without architecture changes.
- **Cloud OCR** – rejected: privacy, cost, needs internet.

## Code layout

```
src/scansearch/
  app.py           entry point: GUI with no arguments, CLI otherwise
  cli.py           command line (convert, inspect, text, sample, selftest, doctor)
  gui/             Tkinter window (background worker thread + event queue)
  ocr.py           conversion engine: plan → OCRmyPDF → validate → atomic move
  inspect_pdf.py   per-page classification (text / scanned / partial / poor text)
  validate.py      output checks (opens, page count, page sizes, text present)
  deps.py          finds Tesseract (bundled → PATH → Program Files)
  config.py        settings (JSON in the user data folder)
  paths.py         app folder vs. user data folder, portable mode
  logging_setup.py rotating log file (no document text)
  ocr_progress.py  OCRmyPDF plugin forwarding page progress to the GUI
  samples.py       synthetic test PDFs with known text
  quality.py       OCR accuracy metrics (character error rate, word recall)
  selftest.py      built-in end-to-end self-test
  winsupport.py    Windows fixes (no console windows flashing for Tesseract)
```

## How a file is converted

1. Hash the original (SHA-256). It is only ever opened read-only.
2. Classify every page with pypdfium2:
   - `text` — enough good text → leave alone
   - `scanned` — little or no text → OCR
   - `partial` — image-dominated page with only a little digital text → OCR the image
   - `poor_text` — garbled text (broken font encoding / bad old OCR)
3. Choose the OCRmyPDF mode:
   - nothing to do → copy unchanged (“already searchable”)
   - partial pages, scans with a digital stamp, or garbled hidden OCR → **redo**
     (OCR images, keep real digital text)
   - otherwise → **skip** (OCR only pages without text)
   - user chose *Force OCR* → **force** (rasterize everything)
4. OCRmyPDF writes to a temporary file in the output folder (lossless optimization only).
5. Validate; on success move into place atomically; never overwrite an existing file
   unless asked (`name (2).pdf` instead).
6. Re-hash the original to prove it is unchanged.

A failure in one file never stops the others; each produces a result with a readable reason.
