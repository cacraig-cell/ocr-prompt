import tomllib
from pathlib import Path

from scansearch import _build_version, paths
from scansearch.cli import run_cli
from scansearch.config import Settings, load_settings, save_settings
from scansearch.quality import char_error_rate, word_recall

ROOT = Path(__file__).resolve().parents[1]


def test_build_version_matches_pyproject():
    meta = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert _build_version.VERSION == meta["project"]["version"]


def test_settings_roundtrip(tmp_path):
    s = Settings(output_dir=str(tmp_path / "x y"), languages=["eng", "deu"], jobs=3)
    save_settings(s, tmp_path / "s.json")
    assert load_settings(tmp_path / "s.json") == s


def test_settings_ignores_unknown_and_corrupt(tmp_path):
    p = tmp_path / "s.json"
    p.write_text('{"jobs": 2, "from_the_future": true}', encoding="utf-8")
    assert load_settings(p).jobs == 2
    p.write_text("{not json", encoding="utf-8")
    assert load_settings(p) == Settings()


def test_data_dir_override(tmp_path, monkeypatch):
    monkeypatch.setenv("SCANSEARCH_DATA_DIR", str(tmp_path / "data"))
    assert paths.data_dir() == tmp_path / "data"
    assert (tmp_path / "data").is_dir()


def test_metrics():
    assert char_error_rate("hello world", "hello  world") == 0
    assert 0 < char_error_rate("hello world", "hel1o world") < 0.2
    assert word_recall("the quick fox", "The quick dog") == 2 / 3


def test_cli_inspect_and_text(tmp_path, capsys):
    from scansearch import samples

    pdf = samples.make_digital_pdf(tmp_path / "d.pdf")
    assert run_cli(["inspect", str(pdf)]) == 0
    assert "text" in capsys.readouterr().out
    assert run_cli(["text", str(pdf), "--contains", "riverside historical"]) == 0
    assert run_cli(["text", str(pdf), "--contains", "nonexistent phrase"]) == 1


def test_cli_sample(tmp_path):
    from scansearch.inspect_pdf import PageKind, analyze_pdf

    for kind in ("scanned", "digital", "mixed", "rotated"):
        out = tmp_path / "sub dir" / f"{kind}.pdf"
        assert run_cli(["sample", str(out), "--kind", kind]) == 0
        assert analyze_pdf(out).page_count >= 2
    assert analyze_pdf(tmp_path / "sub dir" / "scanned.pdf").pages[0].kind is PageKind.SCANNED
