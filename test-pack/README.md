# Test pack for manual testing

`ScanSearch-test-pack.zip` contains 12 synthetic, scanned-style PDFs (8 in the top
folder, 4 in `subfolder`) with invented text only. It includes multi-page files, a page
scanned sideways, a slightly crooked scan, a noisy scan, a born-digital PDF that should
not be OCR'd, and `broken.pdf` (a text file) that should fail. `SEARCH-WORDS.txt` inside
the ZIP lists words to search for with Ctrl+F after converting.

Regenerate with:

```
uv run python tools/make_test_pack.py test-pack/ScanSearch-test-pack.zip
```
