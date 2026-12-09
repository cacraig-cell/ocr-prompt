ScanSearch - make scanned PDFs searchable
=========================================

HOW TO USE
 1. Double-click ScanSearch.exe
 2. Click "Add PDF files..." or "Add folder..."
 3. Click "Convert"
 4. Double-click a finished file to open it, then press Ctrl+F to search.

Searchable copies are saved to "Documents\ScanSearch Output" (you can choose
another folder). Your original PDFs are never changed.

Everything runs on this computer. Nothing is uploaded. No internet needed.

REQUIREMENTS
 * Windows 10 or 11, 64-bit. No Python or other installation needed.
 * Keep all files in this folder together (ScanSearch.exe needs the
   "_internal" and "tesseract" folders next to it).

PORTABLE MODE (e.g. USB stick)
 Create an empty file named portable.txt next to ScanSearch.exe. Settings,
 logs and default output then stay in a "UserData" folder here instead of
 your Windows user profile.

TROUBLESHOOTING
 * "Windows protected your PC": the app is not code-signed yet. Click
   "More info" > "Run anyway".
 * Help > Run self-test checks that OCR works.
 * Help > Open log folder shows the logs (they never contain document text).
 * Command line: ScanSearch-cli.exe --help

Licenses of included open-source components are in the "licenses" folder.
