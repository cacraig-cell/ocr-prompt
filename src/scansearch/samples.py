"""Generate synthetic test PDFs with known text.

Used by the automated tests and by the built-in self-test, so no real
documents are ever needed (or committed).  Text is rendered with Pillow's
bundled font, so this works identically on Linux, Windows and in the
packaged application.
"""

from __future__ import annotations

import random
from pathlib import Path

from fpdf import FPDF
from PIL import Image, ImageDraw, ImageFilter, ImageFont

LETTER_IN = (8.5, 11.0)

SAMPLE_PAGES: list[list[str]] = [
    [
        "Report of the Riverside Historical Society",
        "Meeting held on March 14, 1923 at the town hall.",
        "Present were Margaret Ellison, Thomas Whitfield",
        "and the Reverend Samuel Ortega.",
        "The treasurer reported a balance of 412 dollars.",
        "A motion to restore the old mill bridge was approved.",
    ],
    [
        "Correspondence received from the county archive",
        "concerning land records for the northern parcels.",
        "The surveyor noted that boundary stones were missing",
        "near the creek and recommended a new survey in spring.",
        "Committee members agreed to meet again in April.",
    ],
]


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    return ImageFont.load_default(size=size)


def render_page_image(
    lines: list[str], dpi: int = 200, rotate: int = 0, noise: bool = False,
    top_margin_in: float = 1.0,
) -> Image.Image:
    """Render text lines onto a white letter-size page image, like a scan."""
    w, h = int(LETTER_IN[0] * dpi), int(LETTER_IN[1] * dpi)
    img = Image.new("L", (w, h), 255)
    draw = ImageDraw.Draw(img)
    size = int(dpi * 0.17)  # ~12pt text
    font = _font(size)
    y = int(dpi * top_margin_in)
    for line in lines:
        draw.text((int(dpi * 0.9), y), line, font=font, fill=0)
        y += int(size * 1.7)
    if noise:
        rng = random.Random(42)
        px = img.load()
        for _ in range(w * h // 400):
            px[rng.randrange(w), rng.randrange(h)] = rng.choice((0, 160, 255))
        img = img.filter(ImageFilter.GaussianBlur(0.6))
    if rotate:
        img = img.rotate(rotate, expand=True, fillcolor=255)
    return img


def make_scanned_pdf(
    path: Path, pages: list[list[str]] | None = None, dpi: int = 200,
    rotate: int = 0, noise: bool = False,
) -> Path:
    """Image-only PDF (no text layer), one image per page."""
    pages = pages or SAMPLE_PAGES
    images = [render_page_image(p, dpi=dpi, rotate=rotate, noise=noise) for p in pages]
    path = Path(path)
    images[0].save(path, "PDF", resolution=dpi, save_all=True, append_images=images[1:])
    return path


def _new_fpdf() -> FPDF:
    pdf = FPDF(unit="pt", format="letter")
    pdf.set_auto_page_break(False)
    pdf.set_creator("ScanSearch synthetic sample")
    return pdf


def _add_digital_page(pdf: FPDF, lines: list[str]) -> None:
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    y = 72.0
    for line in lines:
        pdf.text(65, y, line)
        y += 20


def make_digital_pdf(path: Path, pages: list[list[str]] | None = None) -> Path:
    """Born-digital PDF with real text."""
    pdf = _new_fpdf()
    for lines in pages or SAMPLE_PAGES:
        _add_digital_page(pdf, lines)
    pdf.output(str(path))
    return Path(path)


def make_mixed_pdf(path: Path) -> Path:
    """Three pages: digital text, pure scan, and scan with a small digital stamp."""
    pdf = _new_fpdf()
    _add_digital_page(pdf, SAMPLE_PAGES[0])
    for i, lines in enumerate(SAMPLE_PAGES):
        pdf.add_page()
        img = render_page_image(lines, top_margin_in=1.3)
        pdf.image(img, x=0, y=0, w=612, h=792)
        if i == 1:  # digital stamp on top of a scanned page
            pdf.set_font("Helvetica", size=9)
            pdf.text(40, 30, "Exhibit 7 - Page 3 of 3")
    pdf.output(str(path))
    return Path(path)


def expected_text(pages: list[list[str]] | None = None) -> list[str]:
    return ["\n".join(p) for p in (pages or SAMPLE_PAGES)]
