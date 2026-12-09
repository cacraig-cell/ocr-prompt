import pytest

from scansearch.cli import run_cli

pytestmark = pytest.mark.ocr


def test_selftest_passes(tesseract, capsys):
    assert run_cli(["selftest"]) == 0
    assert "SELF-TEST PASSED" in capsys.readouterr().out


def test_cli_convert_folder(tmp_path, tesseract):
    from scansearch import samples

    (tmp_path / "in" / "sub").mkdir(parents=True)
    samples.make_scanned_pdf(tmp_path / "in" / "a.pdf")
    samples.make_digital_pdf(tmp_path / "in" / "sub" / "b.pdf")
    report = tmp_path / "report.json"
    rc = run_cli(["convert", str(tmp_path / "in"), "-o", str(tmp_path / "out"),
                  "--jobs", "2", "--report", str(report)])
    assert rc == 0
    import json
    statuses = sorted(r["status"] for r in json.loads(report.read_text()))
    assert statuses == ["already_searchable", "converted"]
