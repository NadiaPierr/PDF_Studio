"""Tests for placing pages on paper. Nothing is sent to a printer."""

from pathlib import Path
import sys
from types import SimpleNamespace

import fitz
import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from printing import PrintJob, Sheet, page_picture, place_page


# A4 at 600 dpi with margins of 100 dots, upright and lying.
UPRIGHT = Sheet(4960, 7016, 100, 100, 4760, 6816, 600, 600)
LYING = Sheet(7016, 4960, 100, 100, 6816, 4760, 600, 600)
A4 = (595.2, 841.9)


def test_fitted_page_fills_the_printable_area_and_is_centred():
    turned, (left, top, right, bottom) = place_page(*A4, UPRIGHT, True)
    assert not turned
    assert (left, right) == (0, 4760) or (top, bottom) == (0, 6816)
    assert abs(left - (4760 - right)) <= 1 and abs(top - (6816 - bottom)) <= 1
    assert (right - left) / (bottom - top) == pytest.approx(A4[0] / A4[1], abs=0.001)


def test_actual_size_ignores_the_margins():
    turned, box = place_page(*A4, UPRIGHT, False)
    assert not turned
    assert box == pytest.approx((-100, -100, 4860, 6916), abs=2)
    _turned, (left, top, right, bottom) = place_page(144, 72, LYING, False)
    assert (right - left, bottom - top) == (1200, 600)


@pytest.mark.parametrize("sheet", (UPRIGHT, LYING))
def test_pages_are_turned_to_match_the_paper(sheet):
    across = sheet.width > sheet.height
    assert place_page(*A4, sheet, True)[0] == across
    assert place_page(*reversed(A4), sheet, True)[0] != across
    assert place_page(500, 500, sheet, True)[0] is False


@pytest.mark.parametrize("gray", (False, True))
def test_picture_matches_its_box(gray):
    with fitz.open() as document:
        page = document.new_page(width=400, height=200)
        page.draw_rect((0, 0, 100, 200), fill=(1, 0, 0), color=(1, 0, 0))
        turned, box = place_page(400, 200, UPRIGHT, True)
        picture = page_picture(page, box, turned, UPRIGHT, gray)
    assert turned and picture.height > picture.width
    ratio = (box[2] - box[0]) / (box[3] - box[1])
    assert picture.width / picture.height == pytest.approx(ratio, abs=0.01)
    # The left side of the page is at the bottom of the upright sheet.
    red, green, _blue = picture.getpixel((picture.width // 2, picture.height - 5))
    assert (red == green) if gray else (red > 240 and green < 20)
    assert picture.getpixel((picture.width // 2, 5)) == (255, 255, 255)


def test_a_huge_page_does_not_use_all_memory():
    with fitz.open() as document:
        page = document.new_page(width=5000, height=7000)
        turned, box = place_page(5000, 7000, UPRIGHT, False)
        picture = page_picture(page, box, turned, UPRIGHT, False)
    assert picture.width * picture.height < 41_000_000


def test_copies_are_repeated_only_when_the_printer_cannot():
    with fitz.open() as document:
        document.new_page()
        document.new_page(width=800, height=400)
        document.new_page(width=800, height=400)
        simple = SimpleNamespace(max_copies=1, two_sided=False)
        job = PrintJob(document, [0, 2], simple, copies=2, two_sided=True)
        assert (job.pages, job.copies, job.two_sided) == ([0, 2, 0, 2], 1, False)
        assert not job.landscape
        able = SimpleNamespace(max_copies=99, two_sided=True)
        job = PrintJob(document, [1, 2], able, copies=2, two_sided=True)
        assert (job.pages, job.copies, job.two_sided) == ([1, 2], 2, True)
        assert job.landscape
