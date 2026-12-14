"""Build ScanSearch-test-pack.zip: synthetic scanned-style PDFs for manual testing.

All text is invented. Each file contains distinctive made-up words, listed in
SEARCH-WORDS.txt inside the ZIP, so a successful OCR can be confirmed with Ctrl+F.

Usage:  uv run python tools/make_test_pack.py [output.zip]
"""

from __future__ import annotations

import sys
import tempfile
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from fpdf import FPDF
from PIL import Image, ImageFilter

from scansearch.samples import render_page_image

DPI = 200
FIXED_DATE = datetime(2026, 1, 1, 12, 0, 0)

NOTE = "SYNTHETIC TEST DOCUMENT - invented text for ScanSearch"


@dataclass
class Page:
    lines: list[str]
    rotate90: bool = False      # page scanned sideways
    skew: float = 0.0           # slight skew in degrees
    noise: bool = False


@dataclass
class Doc:
    path: str
    pages: list[Page] = field(default_factory=list)
    search: list[str] = field(default_factory=list)
    digital: bool = False
    note: str = ""


def p(*lines: str, **kw) -> Page:
    return Page([NOTE, "", *lines], **kw)


DOCS: list[Doc] = [
    Doc("harbor-report.pdf", [p(
        "Harbor Report for the Quillfeather Lighthouse",
        "The keeper logged forty-two vessels during the week.",
        "Fog horn tests were completed on Tuesday morning.",
        "A new brass lantern was ordered from the mainland.")],
        ["Quillfeather", "lantern"], note="1 page"),
    Doc("orchard-minutes.pdf", [
        p("Orchard Committee Minutes - page one",
          "Members discussed the Brambleton cider press.",
          "The apple harvest is expected in late September."),
        p("Orchard Committee Minutes - page two",
          "A budget of 310 coins was set for new ladders.",
          "Volunteers will prune the pear trees in March."),
        p("Orchard Committee Minutes - page three",
          "The marmalade stall raised funds for the beehives.",
          "Next meeting will be held at the old granary.")],
        ["Brambleton", "marmalade"], note="3 pages"),
    Doc("canal-survey.pdf", [
        p("Canal Survey - section A",
          "Lock gates near Thistlewick need new hinges."),
        p("Canal Survey - section B",
          "Towpath erosion was measured at six locations."),
        p("Canal Survey - section C (scanned sideways)",
          "The Gorsewater aqueduct shows minor cracking.",
          "Engineers recommend inspection before winter.", rotate90=True),
        p("Canal Survey - section D",
          "Water levels were stable throughout the summer.")],
        ["Thistlewick", "Gorsewater"], note="4 pages; page 3 is rotated 90 degrees"),
    Doc("skewed-notice.pdf", [p(
        "Public Notice from the Pemberwick Ferry Company",
        "The evening crossing will be suspended for repairs.",
        "Passengers may use the zeppelin shuttle instead.",
        "Tickets remain valid until the end of the month.", skew=2.5)],
        ["Pemberwick", "zeppelin"], note="1 page, scanned slightly crooked"),
    Doc("typed-memo.pdf", [Page([
        NOTE, "",
        "Internal memo about the Hollowmere library extension.",
        "Shelving for the periodicals room arrives next week.",
        "This file is born-digital and already searchable."])],
        ["Hollowmere", "periodicals"], digital=True,
        note="digital: already searchable, should NOT be OCR'd"),
    Doc("noisy-ledger.pdf", [
        p("Ledger of the Cobblestone Mill - folio 1",
          "Sacks of barley received: 118.",
          "Paid to the wheelwright: 14 coins.", noise=True),
        p("Ledger of the Cobblestone Mill - folio 2",
          "Sacks of oats received: 97.",
          "Repairs to the waterwheel completed.", noise=True)],
        ["Cobblestone", "wheelwright"], note="2 pages, speckled/noisy scan"),
    Doc("bakery-letter.pdf", [p(
        "Letter from the Saffronbury Bakery",
        "We thank the village for supporting the bread festival.",
        "The rye loaf competition will return next spring.",
        "Please collect your baskets from the side entrance.")],
        ["Saffronbury", "rye"], note="1 page"),
    Doc("subfolder/railway-timetable.pdf", [
        p("Railway Timetable - weekday service",
          "Departures from Larkspur Junction every hour."),
        p("Railway Timetable - weekend service",
          "The observation carriage runs on Saturdays only."),
        p("Railway Timetable - holiday service",
          "Extra trains to Fennimore Quay at noon and dusk.")],
        ["Larkspur", "Fennimore"], note="3 pages"),
    Doc("subfolder/garden-club.pdf", [p(
        "Garden Club Newsletter",
        "The Rhubarbington show had a record number of entries.",
        "First prize went to a giant pumpkin and some dahlias.")],
        ["Rhubarbington", "dahlias"], note="1 page"),
    Doc("subfolder/weather-log.pdf", [
        p("Weather Log - Windlecombe station, week one",
          "Barometer readings were steady at mid-range.",
          "Light drizzle on three afternoons."),
        p("Weather Log - Windlecombe station, week two",
          "A hailstorm passed over the valley on Friday.",
          "Rain gauge emptied twice.")],
        ["Windlecombe", "hailstorm"], note="2 pages"),
    Doc("subfolder/museum-inventory.pdf", [p(
        "Museum Inventory - Kestrelford collection",
        "Item 17: carved walnut music box, good condition.",
        "Item 18: porcelain teapot with a chipped spout.",
        "Item 19: astrolabe replica, on loan from storage.")],
        ["Kestrelford", "astrolabe"], note="1 page"),
]


def scan_image(page: Page) -> Image.Image:
    img = render_page_image(page.lines, dpi=DPI, noise=page.noise)
    if page.skew:
        img = img.rotate(page.skew, resample=Image.Resampling.BICUBIC, expand=False,
                         fillcolor=255)
        img = img.filter(ImageFilter.GaussianBlur(0.4))
    if page.rotate90:
        img = img.rotate(90, expand=True, fillcolor=255)
    return img


def write_scanned(doc: Doc, path: Path) -> None:
    images = [scan_image(pg) for pg in doc.pages]
    images[0].save(path, "PDF", resolution=DPI, save_all=True, append_images=images[1:],
                   creationDate=FIXED_DATE.timetuple(), modDate=FIXED_DATE.timetuple())


def write_digital(doc: Doc, path: Path) -> None:
    pdf = FPDF(unit="pt", format="letter")
    pdf.set_creation_date(FIXED_DATE)
    pdf.set_auto_page_break(False)
    for pg in doc.pages:
        pdf.add_page()
        pdf.set_font("Helvetica", size=12)
        y = 72.0
        for line in pg.lines:
            pdf.text(65, y, line)
            y += 20
    pdf.output(str(path))


def search_words_text() -> str:
    out = ["ScanSearch test pack - search words", "=" * 36, "",
           "All text in these files is invented. After converting, open each output",
           "and press Ctrl+F to search for the words listed.", ""]
    for d in DOCS:
        out.append(f"{d.path:<34} {', '.join(d.search):<28} ({d.note})")
    out.append(f"{'broken.pdf':<34} {'-':<28} (a text file renamed to .pdf: should FAIL)")
    out += ["", "Duplicate test (checklist step 4): in File Explorer select harbor-report.pdf,",
            "press Ctrl+C then Ctrl+V. Windows creates 'harbor-report - Copy.pdf'.",
            "Click Convert again: the copy should show 'Duplicate'.", ""]
    return "\n".join(out)


def build(zip_path: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "ScanSearch-test-pack"
        (root / "subfolder").mkdir(parents=True)
        for doc in DOCS:
            target = root / doc.path
            (write_digital if doc.digital else write_scanned)(doc, target)
        (root / "broken.pdf").write_text(
            "This is a plain text file renamed to .pdf.\n"
            "ScanSearch should report it as failed without stopping the batch.\n",
            encoding="utf-8")
        (root / "SEARCH-WORDS.txt").write_text(search_words_text(), encoding="utf-8")

        zip_path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in sorted(root.rglob("*")):
                if f.is_file():
                    info = zipfile.ZipInfo(str(f.relative_to(root.parent)).replace("\\", "/"),
                                           date_time=FIXED_DATE.timetuple()[:6])
                    info.compress_type = zipfile.ZIP_DEFLATED
                    zf.writestr(info, f.read_bytes())
    print(f"Wrote {zip_path} ({zip_path.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("test-pack/ScanSearch-test-pack.zip"))
