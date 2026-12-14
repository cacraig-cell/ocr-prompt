from __future__ import annotations

import multiprocessing

import pytest

from scansearch import deps


def pytest_configure(config):
    # Match the application (scansearch.app): spawn worker processes on every OS.
    multiprocessing.set_start_method("spawn", force=True)


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path_factory, monkeypatch):
    """Never touch the real user data folder during tests."""
    monkeypatch.setenv("SCANSEARCH_DATA_DIR", str(tmp_path_factory.mktemp("userdata")))


@pytest.fixture(scope="session")
def tesseract():
    try:
        return deps.activate_tesseract()
    except deps.MissingDependencyError as exc:
        pytest.skip(f"Tesseract not installed: {exc}")
