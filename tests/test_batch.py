"""Batch processing: incremental runs, duplicates, resume, retries, parallel workers."""

from __future__ import annotations

import csv
import os
import shutil
import time
from pathlib import Path

import pytest

from scansearch import samples
from scansearch.batch import (
    BatchBusyError,
    BatchOptions,
    BatchRunner,
    StateDB,
    batch_lock,
)
from scansearch.config import Settings
from scansearch.inspect_pdf import page_texts
from scansearch.ocr import Status, sha256_file

pytestmark = pytest.mark.ocr

FAST = Settings(jobs=2)


@pytest.fixture
def library(tmp_path):
    """A small document collection with subfolders, a duplicate and a broken file."""
    root = tmp_path / "Scans"
    (root / "1923").mkdir(parents=True)
    (root / "letters").mkdir()
    samples.make_scanned_pdf(root / "1923" / "minutes.pdf")
    samples.make_mixed_pdf(root / "1923" / "exhibit.pdf")
    samples.make_digital_pdf(root / "letters" / "typed.pdf")
    shutil.copy2(root / "1923" / "minutes.pdf", root / "letters" / "minutes copy.pdf")
    (root / "letters" / "broken.pdf").write_bytes(b"%PDF-1.4\nnot really a pdf")
    return root


def run(inputs, out, events=None, **kw) -> tuple:
    opts = BatchOptions(inputs=list(inputs), output_dir=out, settings=kw.pop("settings", FAST),
                        **kw)
    runner = BatchRunner(opts, on_event=(events.append if events is not None else None))
    summary = runner.run()
    by_name = {r.source.name: r for r in summary.results}
    return summary, by_name


def test_first_run_converts_and_mirrors_folders(library, tmp_path):
    out = tmp_path / "Searchable"
    before = {p: sha256_file(p) for p in library.rglob("*.pdf")}
    summary, r = run([library], out, workers=1)

    assert r["minutes.pdf"].status is Status.CONVERTED
    assert r["exhibit.pdf"].status is Status.CONVERTED
    assert r["typed.pdf"].status is Status.ALREADY_SEARCHABLE
    assert r["minutes copy.pdf"].status is Status.DUPLICATE
    assert r["broken.pdf"].status is Status.FAILED
    # folder structure mirrored
    assert (out / "1923" / "minutes.pdf").is_file()
    assert (out / "letters" / "typed.pdf").is_file()
    assert (out / "letters" / "minutes copy.pdf").is_file()
    assert "Riverside" in page_texts(out / "letters" / "minutes copy.pdf")[0]
    # duplicates are not OCR'd twice
    assert len([r for r in summary.results if r.status is Status.CONVERTED]) == 2
    # originals untouched
    assert all(sha256_file(p) == h for p, h in before.items())
    # report written, readable as CSV
    rows = list(csv.DictReader(open(summary.report_path, encoding="utf-8-sig")))
    assert len(rows) == 5 and {"file", "status", "message"} <= set(rows[0])
    assert "converted" in summary.text()


def test_second_run_skips_unchanged(library, tmp_path):
    out = tmp_path / "Searchable"
    run([library], out, workers=1)
    outputs = {p: p.stat().st_mtime_ns for p in out.rglob("*.pdf")}

    t = time.monotonic()
    summary, r = run([library], out, workers=1)
    assert time.monotonic() - t < 10
    assert r["minutes.pdf"].status is Status.SKIPPED
    assert r["exhibit.pdf"].status is Status.SKIPPED
    assert r["typed.pdf"].status is Status.SKIPPED
    assert r["minutes copy.pdf"].status is Status.SKIPPED
    # permanent failure, file unchanged -> not retried, still reported
    assert r["broken.pdf"].status is Status.FAILED
    assert "not retried" in r["broken.pdf"].message
    assert {p: p.stat().st_mtime_ns for p in out.rglob("*.pdf")} == outputs


def test_retry_failed_option(library, tmp_path):
    out = tmp_path / "Searchable"
    run([library], out, workers=1)
    _, r = run([library], out, workers=1, retry_failed=True)
    assert r["broken.pdf"].status is Status.FAILED
    assert "not retried" not in r["broken.pdf"].message


def test_changed_source_replaces_own_output(library, tmp_path):
    out = tmp_path / "Searchable"
    run([library], out, workers=1)
    src = library / "1923" / "minutes.pdf"
    samples.make_scanned_pdf(src, pages=[["A completely new page about lighthouse keepers."]])
    _, r = run([library], out, workers=1)
    assert r["minutes.pdf"].status is Status.CONVERTED
    assert r["minutes.pdf"].output == out / "1923" / "minutes.pdf"   # replaced, no "(2)"
    assert "lighthouse" in page_texts(out / "1923" / "minutes.pdf")[0]
    assert not (out / "1923" / "minutes (2).pdf").exists()


def test_user_modified_output_is_never_overwritten(library, tmp_path):
    out = tmp_path / "Searchable"
    run([library], out, workers=1)
    mine = out / "1923" / "minutes.pdf"
    mine.write_bytes(mine.read_bytes() + b"\n% my annotations")   # user edited it
    edited = mine.read_bytes()
    samples.make_scanned_pdf(library / "1923" / "minutes.pdf", pages=[["Changed source."]])
    _, r = run([library], out, workers=1)
    assert mine.read_bytes() == edited
    assert r["minutes.pdf"].output == out / "1923" / "minutes (2).pdf"


def test_existing_foreign_file_not_overwritten(library, tmp_path):
    out = tmp_path / "Searchable"
    (out / "1923").mkdir(parents=True)
    (out / "1923" / "minutes.pdf").write_bytes(b"someone else's file")
    _, r = run([library], out, workers=1)
    assert (out / "1923" / "minutes.pdf").read_bytes() == b"someone else's file"
    assert r["minutes.pdf"].output == out / "1923" / "minutes (2).pdf"


def test_settings_change_reprocesses(library, tmp_path):
    out = tmp_path / "Searchable"
    run([library], out, workers=1)
    _, r = run([library], out, workers=1, settings=Settings(jobs=2, rotate_pages=False))
    assert r["minutes.pdf"].status is Status.CONVERTED


def test_new_copy_of_converted_file_reuses_result(library, tmp_path):
    out = tmp_path / "Searchable"
    run([library], out, workers=1)
    shutil.copy2(library / "1923" / "minutes.pdf", library / "1923" / "minutes again.pdf")
    _, r = run([library], out, workers=1)
    assert r["minutes again.pdf"].status is Status.DUPLICATE
    assert (out / "1923" / "minutes again.pdf").is_file()


def test_resume_after_interruption(library, tmp_path):
    """Simulate a crash: a 'running' record and a leftover temporary file."""
    out = tmp_path / "Searchable"
    run([library], out, workers=1)
    db = StateDB()
    rec = db.get(library / "1923" / "exhibit.pdf", out)
    rec.status = "running"
    db.put(rec)
    db.close()
    leftover = out / "1923" / f".exhibit.partial-{os.getpid() + 1}.pdf"
    leftover.write_bytes(b"half written")
    (out / "1923" / "exhibit.pdf").unlink()

    _, r = run([library], out, workers=1)
    assert r["exhibit.pdf"].status is Status.CONVERTED
    assert r["minutes.pdf"].status is Status.SKIPPED
    assert not leftover.exists()


def test_output_folder_inside_input_folder(library):
    out = library / "Searchable"
    run([library], out, workers=1)
    _, r = run([library], out, workers=1)
    # results of the first run were not picked up as new inputs
    assert all(not str(x).startswith(str(out)) for x in
               [res.source for res in r.values()])
    assert len(r) == 5


def test_parallel_workers(library, tmp_path):
    out = tmp_path / "Searchable"
    events: list = []
    summary, r = run([library], out, events=events, workers=2)
    assert r["minutes.pdf"].status is Status.CONVERTED
    assert r["exhibit.pdf"].status is Status.CONVERTED
    assert r["minutes copy.pdf"].status is Status.DUPLICATE
    assert r["broken.pdf"].status is Status.FAILED
    assert "Riverside" in page_texts(out / "1923" / "minutes.pdf")[0]
    kinds = {e.kind for e in events}
    assert {"scanning", "planned", "started", "finished", "done"} <= kinds


def test_stop_leaves_rest_for_next_run(library, tmp_path):
    out = tmp_path / "Searchable"
    holder: dict = {}

    def on_event(e):
        if e.kind == "finished" and e.result.status is Status.CONVERTED:
            holder["runner"].stop()

    opts = BatchOptions(inputs=[library], output_dir=out, settings=FAST, workers=1)
    runner = BatchRunner(opts, on_event=on_event)
    holder["runner"] = runner
    summary = runner.run()
    assert summary.stopped
    assert summary.not_processed >= 1
    _, r = run([library], out, workers=1)    # picks up the rest
    assert Status.FAILED not in {x.status for x in r.values() if x.source.name != "broken.pdf"}
    assert r["exhibit.pdf"].status in (Status.SKIPPED, Status.CONVERTED)


def test_only_one_batch_at_a_time(tmp_path):
    lock = tmp_path / "batch.lock"
    with batch_lock(lock):
        with pytest.raises(BatchBusyError):
            with batch_lock(lock):
                pass
    with batch_lock(lock):  # released again
        pass


def test_file_inputs_with_same_name(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    samples.make_scanned_pdf(a / "scan.pdf")
    samples.make_scanned_pdf(b / "scan.pdf", pages=[["Different content entirely here."]])
    out = tmp_path / "out"
    summary, _ = run([a / "scan.pdf", b / "scan.pdf"], out, workers=1)
    outputs = sorted(p.name for p in out.iterdir())
    assert outputs == ["scan (2).pdf", "scan.pdf"]
    assert all(r.ok for r in summary.results)


def test_missing_input_reported(tmp_path):
    summary, r = run([tmp_path / "nope.pdf"], tmp_path / "out", workers=1)
    assert r["nope.pdf"].status is Status.FAILED
    assert "not found" in r["nope.pdf"].message.lower()


def test_report_has_no_document_text(library, tmp_path):
    summary, _ = run([library], tmp_path / "out", workers=1)
    content = Path(summary.report_path).read_text(encoding="utf-8-sig")
    assert "Riverside" not in content and "treasurer" not in content


def test_files_with_roots_mirror_folders(library, tmp_path):
    out = tmp_path / "out"
    files = [library / "1923" / "minutes.pdf", library / "letters" / "typed.pdf"]
    run(files, out, workers=1, roots=[library])
    assert (out / "1923" / "minutes.pdf").is_file()
    assert (out / "letters" / "typed.pdf").is_file()


def test_reports_never_overwrite_each_other(tmp_path):
    from scansearch.batch import BatchSummary, write_report
    from scansearch.ocr import ConversionResult

    summary = BatchSummary(results=[ConversionResult(source=tmp_path / "a.pdf",
                                                     status=Status.SKIPPED)])
    paths = {write_report(summary, tmp_path) for _ in range(3)}
    assert len(paths) == 3
