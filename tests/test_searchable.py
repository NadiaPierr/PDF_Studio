"""Tests for word positions and the invisible text of scanned pages."""

from pathlib import Path
import sys

import fitz
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from main import PDFEditorApp
from ocr_lines import split_line, turn_back, word_quads
from pdf_edits import PdfEdits
import text_layer


def draw_line(words, gap=14, size=(900, 60)):
    """Return a picture of the words and where each of them was drawn."""
    image = Image.new("RGB", size, "white")
    pen = ImageDraw.Draw(image)
    font = ImageFont.truetype("arial.ttf", 34)
    x, places = 20, []
    for word in words:
        box = pen.textbbox((x, 8), word, font=font)
        pen.text((x, 8), word, font=font, fill="black")
        places.append((box[0], box[2]))
        x = box[2] + gap
    return np.asarray(image), places


@pytest.mark.parametrize("gap", (10, 14, 40))
@pytest.mark.parametrize("text", (
    "Η εφαρμογή διαβάζει το κείμενο", "iii WWWWWW ill mmm a", "42", "1.250,00 € σύνολο",
))
def test_words_are_found_in_a_line(text, gap):
    image, places = draw_line(text.split(), gap)
    found = split_line(image, text.split())
    assert len(found) == len(places)
    for (start, end), (left, right) in zip(found, places):
        assert abs(start - left) <= 4 and abs(end - right) <= 4


def test_words_without_visible_gaps_are_spread_by_length():
    black = np.zeros((40, 400, 3), dtype=np.uint8)
    (a, b), (c, d) = split_line(black, ["ab", "abcdef"])
    assert a == 0 and d == 400 and b <= c and b - a < d - c


def test_quads_follow_a_slanted_line():
    image, places = draw_line(["πρώτη", "δεύτερη"])
    turned = Image.fromarray(image).rotate(-5, expand=True, fillcolor="white")
    angle = np.radians(5)
    spin = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
    middle = np.array([450, 30])
    polygon = [
        spin @ (np.array(point) - middle) + np.array(turned.size) / 2
        for point in ((0, 0), (900, 0), (900, 60), (0, 60))
    ]
    quads = word_quads(np.asarray(turned), polygon, "πρώτη δεύτερη")
    for (_word, corners), (left, right) in zip(quads, places):
        assert np.linalg.norm(corners[0] - polygon[0]) == pytest.approx(left, abs=5)
        assert np.linalg.norm(corners[1] - polygon[0]) == pytest.approx(right, abs=5)


@pytest.mark.parametrize("angle", (0, 90, 180, 270))
def test_points_return_to_the_page_as_given(angle):
    page = np.zeros((30, 50), dtype=int)
    page[7, 11] = 1
    turned = np.rot90(page, angle // 90)
    y, x = np.argwhere(turned)[0]
    back = turn_back([(x + 0.5, y + 0.5)], angle, 50, 30)[0]
    assert tuple(back) == (11.5, 7.5)


def scan(rotation=0):
    document = fitz.open()
    page = document.new_page(width=400, height=600)
    picture = Image.new("RGB", (200, 300), "white")
    ImageDraw.Draw(picture).rectangle((20, 20, 90, 40), fill="gray")
    page.insert_image(page.rect, stream=_png(picture))
    page.set_rotation(rotation)
    return document


def _png(image):
    from io import BytesIO

    buffer = BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def box(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


LINES = [
    [("Καλημέρα", box(50, 60, 130, 80)), ("κόσμε", box(140, 60, 190, 80))],
    [("English", box(50, 100, 120, 120)), ("文字", box(130, 100, 170, 120))],
]


@pytest.mark.parametrize("rotation", (0, 90, 180, 270))
def test_text_is_invisible_searchable_and_in_place(rotation, tmp_path):
    with scan(rotation) as document:
        edits = PdfEdits(document.tobytes())
    before = edits.document[0].get_pixmap().samples
    edits.add_text_layer({0: LINES})
    edits.save(tmp_path / "out.pdf")
    with fitz.open(tmp_path / "out.pdf") as saved:
        page = saved[0]
        assert page.get_pixmap().samples == before
        assert page.get_text().split() == ["Καλημέρα", "κόσμε", "English", "文字"]
        assert page.get_text().splitlines()[0].strip() == "Καλημέρα κόσμε"
        for line in LINES:
            for text, corners in line:
                (found,) = page.search_for(text)
                shown = (found * page.rotation_matrix).normalize()
                assert tuple(shown) == pytest.approx((*corners[0], *corners[2]), abs=1.5)
    edits.undo()
    assert not edits.document[0].get_text().strip()


def test_text_layer_is_small_and_shared_by_the_pages(tmp_path):
    with scan() as document:
        for _ in range(9):
            document.fullcopy_page(0)
        edits = PdfEdits(document.tobytes())
    edits.save(tmp_path / "before.pdf")
    edits.add_text_layer({page: LINES for page in range(10)})
    edits.save(tmp_path / "after.pdf")
    assert (tmp_path / "after.pdf").stat().st_size < (tmp_path / "before.pdf").stat().st_size + 20_000


def test_a_protected_scan_stays_protected(tmp_path):
    with scan() as document:
        data = document.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="a", owner_pw="b")
    edits = PdfEdits(data, "a")
    edits.add_text_layer({0: LINES})
    edits.save(tmp_path / "out.pdf")
    with fitz.open(tmp_path / "out.pdf") as saved:
        assert saved.needs_pass and saved.authenticate("a")
        assert saved[0].search_for("Καλημέρα")


def test_only_unread_scans_are_offered():
    with scan() as document:
        document.new_page().insert_text((50, 50), "A digital page " * 5)
        edits = PdfEdits(document.tobytes())

    def unread():
        class Fake:
            pdf_document = edits.document
            page_is_scan = staticmethod(PDFEditorApp.page_is_scan)

        return PDFEditorApp.pages_without_text(Fake())

    assert unread() == [0]
    # A long note on top does not make the scan itself readable.
    edits.add_text(0, (50, 300), "a note that has more than forty letters in it, really", 12, (0, 0, 0))
    assert unread() == [0]
    edits.add_text_layer({0: LINES})
    assert text_layer.has_text_layer(edits.document[0]) and unread() == []
