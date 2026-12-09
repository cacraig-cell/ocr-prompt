# Windows test checklist

Use a Windows 10/11 PC. Python does **not** need to be installed (if it is, that's fine —
the app doesn't use it).

1. On GitHub, open **Actions** → the latest green **CI** run on the development branch →
   scroll to **Artifacts** → download **ScanSearch-windows-x64**.
2. Right-click the downloaded ZIP → **Extract All…** → choose e.g. `Desktop`.
3. Open the extracted folder (it contains `ScanSearch.exe`, `_internal`, `tesseract`).
   Double-click **ScanSearch.exe**. If SmartScreen warns: **More info → Run anyway**.
   ✔ The window opens and the bottom line says *“Ready. OCR engine: Tesseract … (bundled)”*.
4. **Help → Run self-test**. ✔ “Self-test passed”.
5. Click **Add PDF files…** and pick a scanned PDF (one where Ctrl+F finds nothing today).
6. Click **Convert**. ✔ The row shows **Searchable ✓** (or *Already searchable*).
7. Double-click the row to open the result. ✔ The pages look the same as the original.
8. Press **Ctrl+F** and search for a word you can see on a page. ✔ It is found.
9. ✔ The original PDF is still in its original place and unchanged.
10. Optional: move the whole extracted folder somewhere else (e.g. a USB stick or a folder
    with spaces in its name) and repeat steps 3–8.

Please report back: which steps passed/failed, your Windows version, any error message
(a screenshot is fine), and if something failed, the output of
`ScanSearch-cli.exe doctor` (open the folder, type `cmd` in the address bar, press Enter,
then run it).
