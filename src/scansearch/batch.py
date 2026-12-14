"""Batch processing of many PDFs: incremental, resumable, parallel.

A small SQLite database in the user data folder remembers every file that was
processed into a given output folder: its fingerprint (SHA-256, size,
modification time), the settings used, the outcome and the output's own
fingerprint.  With it a batch can:

* skip files that are unchanged since a successful earlier run;
* reuse the result for duplicate files (same content, different name/place);
* resume after a crash or a stop - unfinished files simply run again;
* not retry files that failed for a permanent reason (password, damaged)
  unless asked, while retrying temporary failures automatically;
* replace an earlier output only if ScanSearch wrote it and nobody has
  changed it since - any other existing file is never overwritten.

Output files mirror the input folder structure:
``<input folder>/2023/minutes.pdf`` -> ``<output folder>/2023/minutes.pdf``.
"""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import logging.handlers
import multiprocessing
import os
import shutil
import sqlite3
import sys
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from scansearch import deps, paths
from scansearch.config import Settings
from scansearch.ocr import (
    ConversionResult,
    Plan,
    Status,
    convert_pdf,
    find_pdfs,
    is_partial_file,
    sha256_file,
    unique_path,
)

log = logging.getLogger(__name__)

DB_NAME = "processing.sqlite"
SCHEMA_VERSION = 1
DONE = {Status.CONVERTED, Status.NEEDS_REVIEW, Status.ALREADY_SEARCHABLE, Status.DUPLICATE}
MAX_ATTEMPTS_PER_RUN = 2


# --------------------------------------------------------------------------- state database
def _key(path: Path) -> str:
    """Stable identity for a path (case-insensitive on Windows)."""
    return os.path.normcase(str(Path(path).resolve()))


def _abs(path: Path) -> str:
    """Absolute path as stored for output files (keeps the original letter case)."""
    return str(Path(path).resolve())


def _status(value: str) -> Status | None:
    """Stored status, or None for unfinished/unknown states (e.g. 'running')."""
    try:
        return Status(value)
    except ValueError:
        return None


def settings_key(settings: Settings) -> str:
    """Fingerprint of the settings that change what the output looks like."""
    relevant = {
        "languages": sorted(settings.languages),
        "rotate_pages": settings.rotate_pages,
        "rotate_threshold": settings.rotate_threshold,
        "archival_pdfa": settings.archival_pdfa,
        "force_ocr": settings.force_ocr,
        "copy_already_searchable": settings.copy_already_searchable,
    }
    return hashlib.sha1(json.dumps(relevant, sort_keys=True).encode()).hexdigest()[:12]


@dataclass
class FileRecord:
    source: str
    output_dir: str
    size: int
    mtime_ns: int
    sha256: str
    settings_key: str
    status: str
    plan: str = ""
    pages: int = 0
    ocr_pages: int = 0
    message: str = ""
    warnings: str = "[]"
    output: str | None = None
    output_sha256: str | None = None
    attempts: int = 0
    retryable: int = 0
    seconds: float = 0.0
    updated_at: str = ""


class StateDB:
    """Per-user record of processed files (no document text is stored)."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (paths.data_dir() / DB_NAME)
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False, timeout=30)
        self.conn.row_factory = sqlite3.Row
        with self.conn:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS files (
                    source TEXT NOT NULL, output_dir TEXT NOT NULL,
                    size INTEGER, mtime_ns INTEGER, sha256 TEXT, settings_key TEXT,
                    status TEXT, plan TEXT, pages INTEGER, ocr_pages INTEGER,
                    message TEXT, warnings TEXT, output TEXT, output_sha256 TEXT,
                    attempts INTEGER, retryable INTEGER, seconds REAL, updated_at TEXT,
                    PRIMARY KEY (source, output_dir))""")
            self.conn.execute("CREATE INDEX IF NOT EXISTS files_sha ON files(sha256)")
            self.conn.execute("CREATE INDEX IF NOT EXISTS files_output ON files(output)")
            self.conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
            self.conn.execute("INSERT OR IGNORE INTO meta VALUES ('schema_version', ?)",
                              (str(SCHEMA_VERSION),))

    def close(self) -> None:
        self.conn.close()

    def get(self, source: Path, output_dir: Path) -> FileRecord | None:
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM files WHERE source=? AND output_dir=?",
                (_key(source), _key(output_dir))).fetchone()
        return FileRecord(**dict(row)) if row else None

    def put(self, rec: FileRecord) -> None:
        rec.updated_at = datetime.now().isoformat(timespec="seconds")
        data = asdict(rec)
        cols = ", ".join(data)
        marks = ", ".join("?" for _ in data)
        with self._lock, self.conn:
            self.conn.execute(f"INSERT OR REPLACE INTO files ({cols}) VALUES ({marks})",
                              tuple(data.values()))

    def find_done_by_hash(self, sha: str, skey: str, output_dir: Path) -> FileRecord | None:
        """An earlier successful result for identical content and settings."""
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM files WHERE sha256=? AND settings_key=? AND output_dir=?",
                (sha, skey, _key(output_dir))).fetchall()
        for row in rows:
            rec = FileRecord(**dict(row))
            if _status(rec.status) in DONE and (rec.output is None or Path(rec.output).is_file()):
                return rec
        return None

    def owner_of_output(self, output: Path) -> FileRecord | None:
        """The record whose output is this file *and* still has identical content."""
        with self._lock:
            rows = self.conn.execute("SELECT * FROM files WHERE output=?",
                                     (_abs(output),)).fetchall()
        if not rows or not output.is_file():
            return None
        current = sha256_file(output)
        for row in rows:
            rec = FileRecord(**dict(row))
            if rec.output_sha256 == current:
                return rec
        return None


# --------------------------------------------------------------------------- batch lock
@contextmanager
def batch_lock(lock_path: Path | None = None) -> Iterator[None]:
    """Only one batch at a time per user (GUI and command line share data).

    Uses an OS file lock, which is released automatically if the process dies.
    """
    lock_path = lock_path or (paths.data_dir() / "batch.lock")
    fh = open(lock_path, "a+b")  # noqa: SIM115
    try:
        try:
            if sys.platform == "win32":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise BatchBusyError(
                "Another conversion is already running (in another ScanSearch window or "
                "command prompt). Wait for it to finish and try again.") from exc
        yield
    finally:
        try:
            if sys.platform == "win32":
                import msvcrt

                fh.seek(0)
                try:
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
        finally:
            fh.close()


class BatchBusyError(RuntimeError):
    pass


# --------------------------------------------------------------------------- planning
@dataclass
class BatchOptions:
    inputs: list[Path]
    output_dir: Path
    settings: Settings = field(default_factory=Settings)
    workers: int = 0              # files converted at once; 0 = automatic
    skip_done: bool = True        # skip files unchanged since a successful run
    retry_failed: bool = False    # also retry files that failed permanently before
    recursive: bool = True
    # Folders the user chose; individual files inside them keep their relative
    # sub-folder in the output (used by the GUI, which lists files one by one).
    roots: list[Path] = field(default_factory=list)


@dataclass
class BatchItem:
    source: Path
    target: Path
    size: int = 0
    mtime_ns: int = 0
    sha256: str = ""
    previous: FileRecord | None = None
    action: str = "convert"       # convert | skip | duplicate | not_retried
    duplicate_of: Path | None = None
    attempts: int = 0


@dataclass
class BatchSummary:
    results: list[ConversionResult] = field(default_factory=list)
    seconds: float = 0.0
    stopped: bool = False
    not_processed: int = 0
    report_path: Path | None = None

    def count(self, status: Status) -> int:
        return sum(1 for r in self.results if r.status is status)

    @property
    def ocr_pages(self) -> int:
        return sum(len(r.ocr_pages) for r in self.results
                   if r.status in (Status.CONVERTED, Status.NEEDS_REVIEW))

    @property
    def pages_per_minute(self) -> float:
        busy = sum(r.seconds for r in self.results
                   if r.status in (Status.CONVERTED, Status.NEEDS_REVIEW))
        return 60.0 * self.ocr_pages / busy if busy else 0.0

    @property
    def needs_attention(self) -> list[ConversionResult]:
        return [r for r in self.results if r.status in (Status.FAILED, Status.NEEDS_REVIEW)]

    def text(self) -> str:
        parts = [f"{self.count(s)} {label}" for s, label in (
            (Status.CONVERTED, "converted"), (Status.NEEDS_REVIEW, "need review"),
            (Status.ALREADY_SEARCHABLE, "already searchable"), (Status.SKIPPED,
            "unchanged (skipped)"), (Status.DUPLICATE, "duplicate(s)"),
            (Status.FAILED, "failed")) if self.count(s)]
        if self.not_processed:
            parts.append(f"{self.not_processed} not processed (stopped)")
        speed = f", {self.pages_per_minute:.0f} pages/min" if self.ocr_pages else ""
        return (", ".join(parts) or "nothing to do") + \
            f" - {self.ocr_pages} pages OCR'd in {self.seconds:.0f}s{speed}"


def auto_workers(n_files: int) -> int:
    """Files at once: OCRmyPDF already parallelizes pages *within* a file, so a
    few concurrent files mainly help with many small documents."""
    cpus = os.cpu_count() or 1
    return max(1, min(n_files, cpus // 2, 4))


# --------------------------------------------------------------------------- events
@dataclass
class BatchEvent:
    kind: str                     # scanning | planned | started | progress | finished | done
    index: int = 0
    total: int = 0
    source: Path | None = None
    result: ConversionResult | None = None
    stage: str = ""
    fraction: float = 0.0
    summary: BatchSummary | None = None


EventCallback = Callable[[BatchEvent], None]


# --------------------------------------------------------------------------- worker process
def _worker_init(log_queue) -> None:  # pragma: no cover - runs in child processes
    from scansearch.winsupport import hide_child_console_windows

    hide_child_console_windows()
    root = logging.getLogger()
    root.handlers[:] = [logging.handlers.QueueHandler(log_queue)]
    root.setLevel(logging.INFO)


def _worker_convert(source: str, target: str, sha: str, settings: dict) -> dict:
    """Runs in a worker process; returns a picklable result."""
    r = convert_pdf(Path(source), Path(target).parent, Settings(**settings),
                    target=Path(target), source_hash=sha, use_threads=True)
    return _result_to_dict(r)


def _result_to_dict(r: ConversionResult) -> dict:
    return {
        "source": str(r.source), "status": r.status.value,
        "output": str(r.output) if r.output else None, "plan": r.plan.value,
        "pages": r.pages, "ocr_pages": r.ocr_pages, "message": r.message,
        "warnings": r.warnings, "seconds": r.seconds, "source_sha256": r.source_sha256,
        "retryable": r.retryable,
    }


def _result_from_dict(d: dict) -> ConversionResult:
    return ConversionResult(
        source=Path(d["source"]), status=Status(d["status"]),
        output=Path(d["output"]) if d["output"] else None, plan=Plan(d["plan"]),
        pages=d["pages"], ocr_pages=list(d["ocr_pages"]), message=d["message"],
        warnings=list(d["warnings"]), seconds=d["seconds"],
        source_sha256=d["source_sha256"], retryable=d["retryable"])


class _ForwardToLogger(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        logging.getLogger(record.name).handle(record)


# --------------------------------------------------------------------------- runner
class BatchRunner:
    def __init__(self, options: BatchOptions, db: StateDB | None = None,
                 on_event: EventCallback | None = None) -> None:
        self.opt = options
        self.db = db or StateDB()
        self._own_db = db is None
        self.on_event = on_event or (lambda e: None)
        self.cancel = threading.Event()
        self.skey = settings_key(options.settings)
        self._prior_results: dict[str, ConversionResult] = {}

    def stop(self) -> None:
        """Finish the files currently being converted, then stop."""
        self.cancel.set()

    def _emit(self, **kw) -> None:
        try:
            self.on_event(BatchEvent(**kw))
        except Exception:  # noqa: BLE001 - a display problem must not stop the batch
            log.exception("event callback failed")

    # ---- planning -----------------------------------------------------------
    def _sources_with_targets(self) -> list[tuple[Path, Path]]:
        out = self.opt.output_dir
        pairs: list[tuple[Path, Path]] = []
        for item in self.opt.inputs:
            item = Path(item)
            if item.is_dir():
                for f in find_pdfs([item], recursive=self.opt.recursive, exclude=[out]):
                    pairs.append((f, out / f.relative_to(item)))
            else:  # a file (or a missing path, reported as "not found" later)
                pairs.append((item, out / self._relative_for(item)))
        seen: set[str] = set()
        unique: list[tuple[Path, Path]] = []
        for src, tgt in pairs:
            if _key(src) not in seen:
                seen.add(_key(src))
                unique.append((src, tgt))
        return unique

    def _relative_for(self, file: Path) -> Path:
        resolved = file.resolve()
        for root in self.opt.roots:
            try:
                return resolved.relative_to(Path(root).resolve())
            except ValueError:
                continue
        return Path(file.name)

    def plan(self) -> list[BatchItem]:
        pairs = self._sources_with_targets()
        items: list[BatchItem] = []
        reserved: set[str] = set()
        first_by_hash: dict[str, BatchItem] = {}
        for n, (src, tgt) in enumerate(pairs):
            self._emit(kind="scanning", index=n, total=len(pairs), source=src)
            item = BatchItem(source=src, target=tgt)
            items.append(item)
            try:
                st = src.stat()
            except OSError:
                continue  # convert_pdf reports "file not found"
            item.size, item.mtime_ns = st.st_size, st.st_mtime_ns
            prev = self.db.get(src, self.opt.output_dir)
            item.previous = prev
            if prev and prev.size == item.size and prev.mtime_ns == item.mtime_ns and prev.sha256:
                item.sha256 = prev.sha256          # unchanged: no need to re-read the file
            else:
                try:
                    item.sha256 = sha256_file(src)
                except OSError:
                    continue
            if self.opt.skip_done and prev and prev.sha256 == item.sha256 \
                    and prev.settings_key == self.skey:
                status = _status(prev.status)
                if status in DONE and (prev.output is None or Path(prev.output).is_file()):
                    item.action = "skip"
                    if prev.output:
                        reserved.add(_key(Path(prev.output)))
                    continue
                if status is Status.FAILED and not prev.retryable and not self.opt.retry_failed:
                    item.action = "not_retried"
                    continue
            prior = self.db.find_done_by_hash(item.sha256, self.skey, self.opt.output_dir) \
                if self.opt.skip_done else None
            if prior and prior.source != _key(src):
                # Identical content was converted in an earlier run: reuse it.
                item.action = "duplicate"
                item.duplicate_of = Path(prior.source)
                self._prior_results.setdefault(item.sha256, ConversionResult(
                    source=Path(prior.source), status=_status(prior.status) or Status.CONVERTED,
                    output=Path(prior.output) if prior.output else None,
                    plan=Plan(prior.plan) if prior.plan else Plan.NONE, pages=prior.pages,
                    warnings=json.loads(prior.warnings or "[]")))
            elif item.sha256 in first_by_hash:
                item.action = "duplicate"
                item.duplicate_of = first_by_hash[item.sha256].source
            else:
                first_by_hash[item.sha256] = item
            item.target = self._choose_target(item, reserved)
            reserved.add(_key(item.target))
        self._clean_partials(items)
        return items

    def _choose_target(self, item: BatchItem, reserved: set[str]) -> Path:
        target = item.target
        if _key(target) == _key(item.source):
            target = target.with_name(f"{target.stem} (searchable){target.suffix}")
        prev = item.previous
        # Re-use the path of our own earlier output for this file, if untouched.
        if prev and prev.output and Path(prev.output).is_file() \
                and _key(Path(prev.output)) not in reserved:
            owner = self.db.owner_of_output(Path(prev.output))
            if owner and owner.source == _key(item.source):
                return Path(prev.output)
        if target.exists():
            owner = self.db.owner_of_output(target)
            if not (owner and owner.source == _key(item.source)):
                target = unique_path(target)      # never overwrite someone else's file
        while _key(target) in reserved:
            target = unique_path(target.with_name(f"{target.stem} (2){target.suffix}"))
        return target

    def _clean_partials(self, items: list[BatchItem]) -> None:
        """Remove temporary files left behind by an interrupted earlier run."""
        folders = {i.target.parent for i in items if i.action in ("convert", "duplicate")}
        for folder in folders:
            if not folder.is_dir():
                continue
            for p in folder.iterdir():
                if p.is_file() and is_partial_file(p) and p.suffix.lower() == ".pdf":
                    try:
                        p.unlink()
                        log.info("Removed leftover temporary file %s", p.name)
                    except OSError:
                        pass

    # ---- execution ----------------------------------------------------------
    def run(self) -> BatchSummary:
        start = time.monotonic()
        summary = BatchSummary()
        try:
            # Find Tesseract and configure the environment that worker processes inherit.
            deps.activate_tesseract(self.opt.settings.tesseract_path or None)
            missing = deps.check_languages(
                deps.find_tesseract(self.opt.settings.tesseract_path or None),
                self.opt.settings.languages)
            if missing:
                raise deps.MissingDependencyError(
                    f"OCR language data not installed: {', '.join(missing)}")
            with batch_lock():
                summary = self._run_locked(start)
        except (BatchBusyError, deps.MissingDependencyError) as exc:
            summary.results.append(ConversionResult(
                source=Path("-"), status=Status.FAILED, message=str(exc)))
        finally:
            summary.seconds = round(time.monotonic() - start, 1)
            if self._own_db:
                self.db.close()
        self._emit(kind="done", summary=summary)
        return summary

    def _run_locked(self, start: float) -> BatchSummary:
        summary = BatchSummary()
        self.opt.output_dir.mkdir(parents=True, exist_ok=True)
        items = self.plan()
        total = len(items)
        self._emit(kind="planned", total=total)
        index_of = {id(it): n for n, it in enumerate(items)}

        def finish(item: BatchItem, r: ConversionResult) -> None:
            summary.results.append(r)
            self._record(item, r)
            self._emit(kind="finished", index=index_of[id(item)], total=total,
                       source=item.source, result=r)

        to_convert: list[BatchItem] = []
        duplicates: list[BatchItem] = []
        for item in items:
            if item.action == "skip":
                prev = item.previous
                assert prev is not None
                finish(item, ConversionResult(
                    source=item.source, status=Status.SKIPPED,
                    output=Path(prev.output) if prev.output else None, pages=prev.pages,
                    message=f"Unchanged since last run ({prev.status.replace('_', ' ')}).",
                    source_sha256=item.sha256))
            elif item.action == "not_retried":
                prev = item.previous
                assert prev is not None
                finish(item, ConversionResult(
                    source=item.source, status=Status.FAILED, pages=prev.pages,
                    message=f"Failed before and unchanged, not retried: {prev.message}",
                    source_sha256=item.sha256))
            elif item.action == "duplicate":
                duplicates.append(item)
            else:
                to_convert.append(item)

        results_by_hash: dict[str, ConversionResult] = dict(self._prior_results)
        workers = self.opt.workers or auto_workers(len(to_convert))
        if workers <= 1 or len(to_convert) <= 1:
            self._run_inline(to_convert, total, index_of, finish, results_by_hash)
        else:
            self._run_pool(to_convert, workers, total, index_of, finish, results_by_hash)

        for item in duplicates:
            if self.cancel.is_set() and item.duplicate_of is not None \
                    and item.sha256 not in results_by_hash:
                summary.not_processed += 1
                continue
            finish(item, self._resolve_duplicate(item, results_by_hash.get(item.sha256)))

        done_sources = {_key(r.source) for r in summary.results}
        summary.not_processed += sum(1 for it in to_convert
                                     if _key(it.source) not in done_sources)
        summary.stopped = self.cancel.is_set()
        summary.seconds = round(time.monotonic() - start, 1)
        summary.report_path = write_report(summary)
        return summary

    def _settings_for(self, workers: int) -> Settings:
        s = Settings(**asdict(self.opt.settings))
        if workers > 1 and not s.jobs:
            s.jobs = max(1, (os.cpu_count() or 1) // workers)
        return s

    def _run_inline(self, items, total, index_of, finish, results_by_hash) -> None:
        settings = self._settings_for(1)
        queue = list(items)
        while queue and not self.cancel.is_set():
            item = queue.pop(0)
            n = index_of[id(item)]
            item.attempts += 1
            self._mark_running(item)
            self._emit(kind="started", index=n, total=total, source=item.source)

            def progress(stage, done, sub_total, n=n, src=item.source):
                frac = (done / sub_total) if sub_total else 0.0
                self._emit(kind="progress", index=n, total=total, source=src,
                           stage=f"{stage} {int(done)}/{int(sub_total)}" if sub_total
                           else stage, fraction=frac)

            try:
                r = convert_pdf(item.source, item.target.parent, settings, progress=progress,
                                target=item.target, source_hash=item.sha256 or None)
            except Exception as exc:  # noqa: BLE001 - never stop the batch
                log.exception("Unexpected error converting %s", item.source)
                r = ConversionResult(source=item.source, status=Status.FAILED,
                                     message=f"Unexpected error: {exc}", retryable=True)
            if self._should_retry(item, r):
                queue.append(item)
                continue
            if r.ok and item.sha256:
                results_by_hash[item.sha256] = r
            finish(item, r)

    def _run_pool(self, items, workers, total, index_of, finish, results_by_hash) -> None:
        settings = asdict(self._settings_for(workers))
        ctx = multiprocessing.get_context("spawn")
        log_queue = ctx.Queue()
        listener = logging.handlers.QueueListener(log_queue, _ForwardToLogger())
        listener.start()
        queue = list(items)
        running: dict[Future, BatchItem] = {}
        try:
            with ProcessPoolExecutor(max_workers=workers, mp_context=ctx,
                                     initializer=_worker_init, initargs=(log_queue,)) as pool:
                while queue or running:
                    while queue and len(running) < workers and not self.cancel.is_set():
                        item = queue.pop(0)
                        item.attempts += 1
                        self._mark_running(item)
                        self._emit(kind="started", index=index_of[id(item)], total=total,
                                   source=item.source)
                        fut = pool.submit(_worker_convert, str(item.source), str(item.target),
                                          item.sha256, settings)
                        running[fut] = item
                    if not running:
                        break
                    finished, _ = wait(list(running), timeout=0.5,
                                       return_when=FIRST_COMPLETED)
                    for fut in finished:
                        item = running.pop(fut)
                        try:
                            r = _result_from_dict(fut.result())
                        except Exception as exc:  # noqa: BLE001 - worker crashed
                            log.exception("Worker failed on %s", item.source)
                            r = ConversionResult(source=item.source, status=Status.FAILED,
                                                 message=f"Worker process failed: {exc}",
                                                 retryable=True)
                        if self._should_retry(item, r) and not self.cancel.is_set():
                            queue.append(item)
                            continue
                        if r.ok and item.sha256:
                            results_by_hash[item.sha256] = r
                        finish(item, r)
        finally:
            listener.stop()

    def _should_retry(self, item: BatchItem, r: ConversionResult) -> bool:
        if r.status is Status.FAILED and r.retryable and item.attempts < MAX_ATTEMPTS_PER_RUN:
            log.info("Retrying %s after: %s", item.source.name, r.message)
            return True
        return False

    def _resolve_duplicate(self, item: BatchItem, original: ConversionResult | None
                           ) -> ConversionResult:
        source_name = item.duplicate_of.name if item.duplicate_of else "another file"
        if original is None or not original.ok:
            return ConversionResult(source=item.source, status=Status.FAILED,
                                    message=f"Same content as {source_name}, which failed.",
                                    source_sha256=item.sha256)
        r = ConversionResult(source=item.source, status=Status.DUPLICATE, plan=original.plan,
                             pages=original.pages, warnings=list(original.warnings),
                             message=f"Same content as {source_name}; its result was reused.",
                             source_sha256=item.sha256)
        if original.output and original.output.is_file():
            item.target.parent.mkdir(parents=True, exist_ok=True)
            tmp = item.target.with_name(f".{item.target.stem}.partial-{os.getpid()}.pdf")
            try:
                shutil.copy2(original.output, tmp)
                os.replace(tmp, item.target)
                r.output = item.target
            except OSError as exc:
                tmp.unlink(missing_ok=True)
                r.status, r.message = Status.FAILED, f"Could not copy duplicate result: {exc}"
        return r

    def _mark_running(self, item: BatchItem) -> None:
        """Record that work started, so a crash leaves a visible 'running' state."""
        if not item.sha256:
            return
        prev = item.previous
        self.db.put(FileRecord(
            source=_key(item.source), output_dir=_key(self.opt.output_dir),
            size=item.size, mtime_ns=item.mtime_ns, sha256=item.sha256,
            settings_key=self.skey, status="running",
            attempts=(prev.attempts if prev else 0) + 1,
            output=prev.output if prev else None,
            output_sha256=prev.output_sha256 if prev else None))

    def _record(self, item: BatchItem, r: ConversionResult) -> None:
        if r.status is Status.SKIPPED or item.action == "not_retried":
            return  # earlier record is still accurate
        if not item.sha256:
            return  # unreadable file: nothing reliable to remember
        out_sha = sha256_file(r.output) if r.output and r.output.is_file() else None
        prev = item.previous
        self.db.put(FileRecord(
            source=_key(item.source), output_dir=_key(self.opt.output_dir),
            size=item.size, mtime_ns=item.mtime_ns, sha256=item.sha256,
            settings_key=self.skey, status=r.status.value, plan=r.plan.value,
            pages=r.pages, ocr_pages=len(r.ocr_pages), message=r.message,
            warnings=json.dumps(r.warnings), output=_abs(r.output) if r.output else None,
            output_sha256=out_sha, attempts=(prev.attempts if prev else 0) + item.attempts,
            retryable=int(r.retryable), seconds=r.seconds))


# --------------------------------------------------------------------------- reports
def write_report(summary: BatchSummary, folder: Path | None = None) -> Path | None:
    """CSV with one row per file (names and outcomes only - no document text)."""
    if not summary.results:
        return None
    folder = folder or (paths.data_dir() / "reports")
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path = unique_path(folder / f"batch-{datetime.now():%Y%m%d-%H%M%S}.csv")
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:  # BOM: opens in Excel
            w = csv.writer(fh)
            w.writerow(["file", "status", "pages", "pages_ocr", "seconds", "output",
                        "message", "warnings"])
            for r in summary.results:
                w.writerow([r.source, r.status.value, r.pages, len(r.ocr_pages), r.seconds,
                            r.output or "", r.message, " | ".join(r.warnings)])
        return path
    except OSError:
        log.warning("Could not write batch report", exc_info=True)
        return None
