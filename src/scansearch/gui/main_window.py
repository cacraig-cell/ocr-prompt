"""Minimal desktop window: pick PDFs, convert, open results.

All OCR work happens in a background thread; the window is updated by
polling a queue, so it never freezes.
"""

from __future__ import annotations

import logging
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from dataclasses import replace
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from scansearch import APP_NAME, __version__, deps, paths
from scansearch.config import Settings, load_settings, save_settings
from scansearch.ocr import ConversionResult, Status, convert_pdf, find_pdfs

log = logging.getLogger(__name__)

STATUS_LABELS = {
    Status.CONVERTED: "Searchable ✓",
    Status.ALREADY_SEARCHABLE: "Already searchable",
    Status.NEEDS_REVIEW: "Check ⚠",
    Status.FAILED: "Failed ✗",
}


def open_path(path: Path) -> None:
    """Open a file or folder with the system's default application."""
    try:
        if sys.platform == "win32":
            os.startfile(str(path))  # type: ignore[attr-defined]  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except OSError as exc:
        messagebox.showerror(APP_NAME, f"Could not open {path}:\n{exc}")


class MainWindow:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.settings: Settings = load_settings()
        self.files: list[Path] = []
        self.results: dict[str, ConversionResult] = {}
        self.events: queue.Queue = queue.Queue()
        self.worker: threading.Thread | None = None
        self.cancel = threading.Event()
        self.tesseract: deps.TesseractInfo | None = None

        root.title(f"{APP_NAME} {__version__}")
        root.minsize(820, 600)
        root.geometry("980x700")
        self._build_menu()
        self._build_ui()
        self.root.after(100, self._poll_events)
        threading.Thread(target=self._check_dependencies, daemon=True).start()

    # ---------- layout ----------
    def _build_menu(self) -> None:
        menubar = tk.Menu(self.root)
        helpmenu = tk.Menu(menubar, tearoff=False)
        helpmenu.add_command(label="Run self-test", command=self.run_selftest)
        helpmenu.add_command(label="Open log folder", command=lambda: open_path(paths.logs_dir()))
        helpmenu.add_separator()
        helpmenu.add_command(label="About", command=self.show_about)
        menubar.add_cascade(label="Help", menu=helpmenu)
        self.root.config(menu=menubar)

    def _build_ui(self) -> None:
        pad = {"padx": 8, "pady": 4}
        main = ttk.Frame(self.root, padding=10)
        main.pack(fill="both", expand=True)

        ttk.Label(main, text="Make scanned PDFs searchable (Ctrl+F). Originals are never changed.",
                  font=("TkDefaultFont", 11, "bold")).pack(anchor="w", **pad)

        # File list
        files_box = ttk.LabelFrame(main, text="1. Choose PDFs", padding=6)
        files_box.pack(fill="both", expand=True, **pad)
        btns = ttk.Frame(files_box)
        btns.pack(fill="x")
        ttk.Button(btns, text="Add PDF files…", command=self.add_files).pack(side="left")
        ttk.Button(btns, text="Add folder…", command=self.add_folder).pack(side="left", padx=4)
        ttk.Button(btns, text="Remove selected", command=self.remove_selected).pack(side="left")
        ttk.Button(btns, text="Clear", command=self.clear_files).pack(side="left", padx=4)

        cols = ("status", "pages", "details")
        self.tree = ttk.Treeview(files_box, columns=cols, height=10, selectmode="extended")
        self.tree.heading("#0", text="File")
        self.tree.heading("status", text="Status")
        self.tree.heading("pages", text="Pages")
        self.tree.heading("details", text="Details")
        self.tree.column("#0", width=260)
        self.tree.column("status", width=130, stretch=False)
        self.tree.column("pages", width=60, stretch=False, anchor="e")
        self.tree.column("details", width=300)
        scroll = ttk.Scrollbar(files_box, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True, pady=(6, 0))
        scroll.pack(side="right", fill="y", pady=(6, 0))
        self.tree.bind("<Double-1>", self._open_selected_result)

        # Output + options
        opts = ttk.LabelFrame(main, text="2. Options", padding=6)
        opts.pack(fill="x", **pad)
        ttk.Label(opts, text="Save searchable PDFs to:").grid(row=0, column=0, sticky="w")
        self.output_var = tk.StringVar(value=str(self.settings.resolved_output_dir()))
        ttk.Entry(opts, textvariable=self.output_var).grid(row=0, column=1, sticky="ew", padx=4)
        ttk.Button(opts, text="Browse…", command=self.choose_output).grid(row=0, column=2)
        ttk.Button(opts, text="Open", command=self.open_output).grid(row=0, column=3, padx=4)
        opts.columnconfigure(1, weight=1)

        row2 = ttk.Frame(opts)
        row2.grid(row=1, column=0, columnspan=4, sticky="w", pady=(6, 0))
        ttk.Label(row2, text="Language:").pack(side="left")
        self.lang_var = tk.StringVar(value="+".join(self.settings.languages))
        self.lang_combo = ttk.Combobox(row2, textvariable=self.lang_var, width=14)
        self.lang_combo.pack(side="left", padx=(4, 12))
        self.rotate_var = tk.BooleanVar(value=self.settings.rotate_pages)
        ttk.Checkbutton(row2, text="Fix page rotation", variable=self.rotate_var).pack(side="left")
        self.pdfa_var = tk.BooleanVar(value=self.settings.archival_pdfa)
        ttk.Checkbutton(row2, text="Archival PDF/A", variable=self.pdfa_var).pack(
            side="left", padx=12)
        self.force_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(row2, text="Force OCR on all pages",
                        variable=self.force_var).pack(side="left")

        # Run
        run = ttk.LabelFrame(main, text="3. Convert", padding=6)
        run.pack(fill="x", **pad)
        self.convert_btn = ttk.Button(run, text="Convert", command=self.start)
        self.convert_btn.pack(side="left")
        self.cancel_btn = ttk.Button(run, text="Stop after current file",
                                     command=self.request_cancel, state="disabled")
        self.cancel_btn.pack(side="left", padx=6)
        self.progress = ttk.Progressbar(run, mode="determinate", maximum=1000)
        self.progress.pack(side="left", fill="x", expand=True, padx=6)

        self.status_var = tk.StringVar(value="Checking OCR engine…")
        ttk.Label(main, textvariable=self.status_var, anchor="w").pack(fill="x", **pad)

    # ---------- dependency check ----------
    def _check_dependencies(self) -> None:
        try:
            info = deps.activate_tesseract(self.settings.tesseract_path or None)
            self.events.put(("deps_ok", info))
        except deps.MissingDependencyError as exc:
            self.events.put(("deps_missing", str(exc)))

    # ---------- file list ----------
    def _add(self, items: list[Path]) -> None:
        existing = {p.resolve() for p in self.files}
        added = 0
        for p in find_pdfs(items):
            if p.resolve() not in existing:
                self.files.append(p)
                existing.add(p.resolve())
                self.tree.insert("", "end", iid=str(p), text=p.name,
                                 values=("Waiting", "", str(p.parent)))
                added += 1
        self.status_var.set(f"{len(self.files)} PDF(s) selected.")
        if items and not added:
            self.status_var.set("No new PDF files found there.")

    def add_files(self) -> None:
        chosen = filedialog.askopenfilenames(
            title="Choose PDF files", filetypes=[("PDF files", "*.pdf"), ("All files", "*.*")])
        self._add([Path(c) for c in chosen])

    def add_folder(self) -> None:
        chosen = filedialog.askdirectory(title="Choose a folder (subfolders are included)")
        if chosen:
            self._add([Path(chosen)])

    def remove_selected(self) -> None:
        if self._busy():
            return
        for iid in self.tree.selection():
            self.tree.delete(iid)
            self.files = [p for p in self.files if str(p) != iid]

    def clear_files(self) -> None:
        if self._busy():
            return
        self.tree.delete(*self.tree.get_children())
        self.files.clear()
        self.results.clear()

    def choose_output(self) -> None:
        chosen = filedialog.askdirectory(title="Where should searchable PDFs be saved?")
        if chosen:
            self.output_var.set(chosen)

    def open_output(self) -> None:
        out = Path(self.output_var.get()).expanduser()
        out.mkdir(parents=True, exist_ok=True)
        open_path(out)

    def _open_selected_result(self, _event=None) -> None:
        for iid in self.tree.selection():
            r = self.results.get(iid)
            if r and r.output and r.output.exists():
                open_path(r.output)
            elif r:
                messagebox.showinfo(APP_NAME, f"{r.source.name}\n\n{r.message}\n"
                                    + "\n".join(r.warnings))

    # ---------- conversion ----------
    def _busy(self) -> bool:
        return self.worker is not None and self.worker.is_alive()

    def _current_settings(self) -> Settings:
        langs = [s for s in self.lang_var.get().replace(",", "+").split("+") if s.strip()]
        return replace(
            self.settings,
            output_dir=self.output_var.get().strip(),
            languages=[s.strip() for s in langs] or ["eng"],
            rotate_pages=self.rotate_var.get(),
            archival_pdfa=self.pdfa_var.get(),
            force_ocr=self.force_var.get(),
        )

    def start(self) -> None:
        if self._busy():
            return
        if self.tesseract is None:
            messagebox.showerror(APP_NAME, "The OCR engine (Tesseract) is not available.\n"
                                 "See Help > Run self-test for details.")
            return
        if not self.files:
            messagebox.showinfo(APP_NAME, "Add some PDF files or a folder first.")
            return
        settings = self._current_settings()
        missing = deps.check_languages(self.tesseract, settings.languages)
        if missing:
            messagebox.showerror(APP_NAME, f"Language not installed: {', '.join(missing)}\n"
                                 f"Available: {', '.join(self.tesseract.languages)}")
            return
        if settings.force_ocr and not messagebox.askyesno(
                APP_NAME, "Force OCR turns every page into an image plus OCR text, which can "
                "reduce quality of pages that already have real text.\n\nContinue?"):
            return
        try:
            save_settings(replace(settings, force_ocr=False))
        except OSError:
            log.warning("Could not save settings", exc_info=True)
        out_dir = settings.resolved_output_dir()
        self.cancel.clear()
        self.convert_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        self.progress["value"] = 0
        for p in self.files:
            self.tree.set(str(p), "status", "Waiting")
        self.worker = threading.Thread(
            target=self._work, args=(list(self.files), out_dir, settings), daemon=True)
        self.worker.start()

    def request_cancel(self) -> None:
        self.cancel.set()
        self.status_var.set("Stopping after the current file…")

    def _work(self, files: list[Path], out_dir: Path, settings: Settings) -> None:
        total = len(files)
        for n, f in enumerate(files):
            if self.cancel.is_set():
                break
            self.events.put(("file_start", (n, total, f)))

            def progress(stage, done, sub_total, n=n):
                frac = (done / sub_total) if sub_total else 0.0
                self.events.put(("file_progress", (n, total, stage, done, sub_total, frac)))

            try:
                r = convert_pdf(f, out_dir, settings, progress=progress)
            except Exception as exc:  # noqa: BLE001 - keep the batch going
                log.exception("Unexpected error converting %s", f)
                r = ConversionResult(source=f, status=Status.FAILED,
                                     message=f"Unexpected error: {exc}")
            self.events.put(("file_done", (n, total, r)))
        self.events.put(("all_done", out_dir))

    def _poll_events(self) -> None:
        try:
            while True:
                kind, data = self.events.get_nowait()
                getattr(self, f"_on_{kind}")(data)
        except queue.Empty:
            pass
        self.root.after(100, self._poll_events)

    def _on_deps_ok(self, info: deps.TesseractInfo) -> None:
        self.tesseract = info
        self.lang_combo.configure(values=[x for x in info.languages if x != "osd"])
        self.status_var.set(f"Ready. OCR engine: Tesseract {info.version}"
                            f"{' (bundled)' if info.bundled else ''}.")

    def _on_deps_missing(self, msg: str) -> None:
        self.status_var.set("OCR engine missing - conversion is unavailable.")
        messagebox.showerror(APP_NAME, msg)

    def _on_file_start(self, data) -> None:
        n, total, f = data
        self.tree.set(str(f), "status", "Working…")
        self.tree.see(str(f))
        self.status_var.set(f"File {n + 1} of {total}: {f.name}")
        self.progress["value"] = 1000 * n / total

    def _on_file_progress(self, data) -> None:
        n, total, stage, done, sub_total, frac = data
        if stage == "OCR" and sub_total:
            self.status_var.set(f"File {n + 1} of {total}: OCR page {int(done)} of "
                                f"{int(sub_total)}")
            self.progress["value"] = 1000 * (n + 0.1 + 0.85 * frac) / total

    def _on_file_done(self, data) -> None:
        n, total, r = data
        iid = str(r.source)
        self.results[iid] = r
        details = r.message + ("  " + " ".join(r.warnings) if r.warnings else "")
        if self.tree.exists(iid):
            self.tree.item(iid, values=(STATUS_LABELS[r.status], r.pages or "", details))
        self.progress["value"] = 1000 * (n + 1) / total

    def _on_all_done(self, out_dir: Path) -> None:
        self.convert_btn.configure(state="normal")
        self.cancel_btn.configure(state="disabled")
        counts: dict[Status, int] = {}
        for r in self.results.values():
            counts[r.status] = counts.get(r.status, 0) + 1
        summary = ", ".join(f"{v} {STATUS_LABELS[k].rstrip(' ✓⚠✗').lower()}"
                            for k, v in counts.items())
        self.status_var.set(f"Finished: {summary}. Double-click a file to open it.")
        if counts.get(Status.FAILED) or counts.get(Status.NEEDS_REVIEW):
            messagebox.showwarning(APP_NAME, f"Finished: {summary}.\n\nDouble-click a row "
                                   "marked Failed or Check for details.")

    # ---------- help ----------
    def run_selftest(self) -> None:
        if self._busy():
            return
        self.status_var.set("Running self-test…")

        def work() -> None:
            from scansearch.selftest import run_selftest

            res = run_selftest(settings=self.settings)
            self.events.put(("selftest_done", res))

        threading.Thread(target=work, daemon=True).start()

    def _on_selftest_done(self, res) -> None:
        self.status_var.set("Self-test passed." if res.passed else "Self-test FAILED.")
        show = messagebox.showinfo if res.passed else messagebox.showerror
        show(APP_NAME, ("Self-test passed.\n\n" if res.passed else "Self-test failed.\n\n")
             + "\n".join(res.lines))

    def show_about(self) -> None:
        tess = f"Tesseract {self.tesseract.version}" if self.tesseract else "Tesseract: missing"
        messagebox.showinfo(
            APP_NAME,
            f"{APP_NAME} {__version__}\n\nMakes scanned PDFs searchable, entirely on this "
            f"computer. Nothing is uploaded.\n\nOCR: OCRmyPDF + {tess}\n"
            f"Data folder: {paths.data_dir()}\n\nOpen-source licenses are in the "
            "'licenses' folder next to the program.",
        )


def run_gui() -> int:
    from scansearch.logging_setup import setup_logging

    setup_logging(console=False)
    root = tk.Tk()
    try:
        ttk.Style(root).theme_use("vista" if sys.platform == "win32" else "clam")
    except tk.TclError:
        pass
    MainWindow(root)
    root.mainloop()
    return 0
