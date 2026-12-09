"""User settings, stored as JSON in the user data folder."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from scansearch import paths

log = logging.getLogger(__name__)

SETTINGS_FILE = "settings.json"


@dataclass
class Settings:
    output_dir: str = ""              # empty -> paths.default_output_dir()
    languages: list[str] = field(default_factory=lambda: ["eng"])
    rotate_pages: bool = True         # fix sideways/upside-down pages (sets /Rotate only)
    rotate_threshold: float = 5.0     # Tesseract orientation confidence needed to rotate
    archival_pdfa: bool = False       # write PDF/A instead of a regular PDF
    force_ocr: bool = False           # rasterize + re-OCR every page (changes digital pages!)
    jobs: int = 0                     # 0 -> one worker per CPU core
    copy_already_searchable: bool = True  # put untouched copies of good PDFs in output
    tesseract_path: str = ""          # empty -> automatic discovery

    def resolved_output_dir(self) -> Path:
        return Path(self.output_dir).expanduser() if self.output_dir else paths.default_output_dir()


def settings_path() -> Path:
    return paths.data_dir() / SETTINGS_FILE


def load_settings(path: Path | None = None) -> Settings:
    path = path or settings_path()
    if not path.is_file():
        return Settings()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log.warning("Could not read settings (%s); using defaults.", exc)
        return Settings()
    known = {f.name for f in fields(Settings)}
    return Settings(**{k: v for k, v in raw.items() if k in known})


def save_settings(settings: Settings, path: Path | None = None) -> None:
    path = path or settings_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(settings), indent=2), encoding="utf-8")
    tmp.replace(path)
