"""Decide, page by page, whether a PDF already has *usable* searchable text.

Having *some* text is not enough: a scanned page may carry only a digital
stamp ("Page 3", a Bates number) or a garbled OCR layer from an old scanner.
Each page is classified as:

* ``EMPTY``    - no content at all
* ``TEXT``     - enough good-quality text; leave alone
* ``SCANNED``  - (almost) no text: needs OCR
* ``PARTIAL``  - mostly a scanned image with only a little digital text
* ``POOR_TEXT``- text exists but looks garbled (broken encoding / bad OCR)
"""

from __future__ import annotations

import enum
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

MIN_TEXT_CHARS = 25          # fewer alphanumeric chars than this = "no real text"
PARTIAL_MAX_CHARS = 200      # image-dominated page with less text than this = partial
IMAGE_DOMINANT = 0.5         # fraction of page area covered by images
POOR_QUALITY = 0.45          # text_quality below this = garbled
_GRID = 40                   # resolution of the image-coverage grid


class PageKind(enum.StrEnum):
    EMPTY = "empty"
    TEXT = "text"
    SCANNED = "scanned"
    PARTIAL = "partial"
    POOR_TEXT = "poor_text"


class PdfOpenError(RuntimeError):
    """The file could not be opened as a PDF (damaged, encrypted, not a PDF)."""


@dataclass
class PageInfo:
    number: int                 # 1-based
    width: float                # points
    height: float
    rotation: int
    text_chars: int             # alphanumeric characters of extractable text
    text_quality: float         # 0..1 heuristic
    image_coverage: float       # 0..1 fraction of page covered by images
    invisible_text: bool        # text drawn invisibly (typical OCR layer)
    object_count: int
    kind: PageKind = PageKind.EMPTY

    @property
    def needs_ocr(self) -> bool:
        return self.kind in (PageKind.SCANNED, PageKind.PARTIAL)


@dataclass
class PdfAnalysis:
    path: Path
    pages: list[PageInfo] = field(default_factory=list)

    @property
    def page_count(self) -> int:
        return len(self.pages)

    def pages_of(self, *kinds: PageKind) -> list[int]:
        return [p.number for p in self.pages if p.kind in kinds]

    @property
    def summary(self) -> str:
        counts: dict[str, int] = {}
        for p in self.pages:
            counts[p.kind.value] = counts.get(p.kind.value, 0) + 1
        return ", ".join(f"{v} {k}" for k, v in sorted(counts.items()))


def text_quality(text: str) -> float:
    """Rough 0..1 score of how much ``text`` looks like real words."""
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return 0.0
    bad = sum(1 for c in chars if c == "�" or unicodedata.category(c) in ("Cc", "Co", "Cn"))
    alnum = sum(1 for c in chars if c.isalnum()) / len(chars)
    tokens = re.findall(r"\w+", text)
    if tokens:
        wordlike = sum(
            1 for t in tokens if re.fullmatch(r"[^\W\d_]{2,}|\d+|[^\W\d_]", t)
        ) / len(tokens)
        # Garbled text tends to have many 1-2 char fragments mixed with symbols
        avg_len = sum(len(t) for t in tokens) / len(tokens)
        length_ok = min(1.0, avg_len / 3.0)
    else:
        wordlike = length_ok = 0.0
    score = 0.35 * alnum + 0.45 * wordlike + 0.2 * length_ok - 3.0 * (bad / len(chars))
    return max(0.0, min(1.0, score))


def _image_coverage(page: pdfium.PdfPage, width: float, height: float) -> float:
    if width <= 0 or height <= 0:
        return 0.0
    grid = [[False] * _GRID for _ in range(_GRID)]
    any_image = False
    for obj in page.get_objects(filter=(pdfium_c.FPDF_PAGEOBJ_IMAGE,), max_depth=4):
        getter = getattr(obj, "get_bounds", None) or obj.get_pos  # pypdfium2 v5 / v4
        try:
            left, bottom, right, top = getter()
        except pdfium.PdfiumError:  # malformed objects are just skipped
            continue
        any_image = True
        x0 = max(0, int(left / width * _GRID))
        x1 = min(_GRID, int(right / width * _GRID + 0.999))
        y0 = max(0, int(bottom / height * _GRID))
        y1 = min(_GRID, int(top / height * _GRID + 0.999))
        for y in range(y0, y1):
            row = grid[y]
            for x in range(x0, x1):
                row[x] = True
    if not any_image:
        return 0.0
    return sum(sum(row) for row in grid) / (_GRID * _GRID)


def _has_invisible_text(page: pdfium.PdfPage) -> bool:
    for obj in page.get_objects(filter=(pdfium_c.FPDF_PAGEOBJ_TEXT,), max_depth=4):
        mode = pdfium_c.FPDFTextObj_GetTextRenderMode(obj.raw)
        if mode == pdfium_c.FPDF_TEXTRENDERMODE_INVISIBLE:
            return True
    return False


def classify(p: PageInfo) -> PageKind:
    if p.object_count == 0 and p.text_chars == 0:
        return PageKind.EMPTY
    if p.text_chars < MIN_TEXT_CHARS:
        return PageKind.SCANNED
    if p.text_quality < POOR_QUALITY:
        return PageKind.POOR_TEXT
    if p.image_coverage >= IMAGE_DOMINANT and p.text_chars < PARTIAL_MAX_CHARS \
            and not p.invisible_text:
        return PageKind.PARTIAL
    return PageKind.TEXT


def page_texts(path: Path) -> list[str]:
    """Extract the text of every page (used for validation and, later, indexing)."""
    pdf = _open(path)
    try:
        out = []
        for i in range(len(pdf)):
            page = pdf[i]
            tp = page.get_textpage()
            out.append(tp.get_text_bounded())
            tp.close()
            page.close()
        return out
    finally:
        pdf.close()


def _open(path: Path) -> pdfium.PdfDocument:
    try:
        return pdfium.PdfDocument(str(path))
    except pdfium.PdfiumError as exc:
        msg = str(exc)
        if "password" in msg.lower():
            raise PdfOpenError("The PDF is password-protected.") from exc
        raise PdfOpenError(f"The file could not be opened as a PDF ({msg}).") from exc


def analyze_pdf(path: Path) -> PdfAnalysis:
    path = Path(path)
    pdf = _open(path)
    analysis = PdfAnalysis(path=path)
    try:
        for i in range(len(pdf)):
            page = pdf[i]
            # Use the unrotated media size: object coordinates are in that space.
            width, height = page.get_width(), page.get_height()
            rotation = page.get_rotation()
            if rotation in (90, 270):
                width, height = height, width
            tp = page.get_textpage()
            text = tp.get_text_bounded()
            tp.close()
            info = PageInfo(
                number=i + 1,
                width=width,
                height=height,
                rotation=rotation,
                text_chars=sum(1 for c in text if c.isalnum()),
                text_quality=text_quality(text),
                image_coverage=_image_coverage(page, width, height),
                invisible_text=_has_invisible_text(page),
                object_count=pdfium_c.FPDFPage_CountObjects(page.raw),
            )
            info.kind = classify(info)
            analysis.pages.append(info)
            page.close()
    finally:
        pdf.close()
    return analysis
