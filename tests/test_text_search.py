"""Tests for finding text, including Greek accents and rotated pages."""

from pathlib import Path
import sys

import fitz
import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from text_search import find_on_page, fold, fold_page


@pytest.fixture
def page():
    with fitz.open() as document:
        page = document.new_page(width=400, height=600)
        page.insert_htmlbox(
            fitz.Rect(50, 50, 380, 300), "Καλημέρα κόσμος, ΚΟΣΜΟΣ<br>first line<br>second line"
        )
        yield page


@pytest.mark.parametrize(
    ("query", "count"),
    [
        ("καλημέρα", 1),
        ("ΚΑΛΗΜΕΡΑ", 1),
        ("καλημερα", 1),
        ("κοσμοσ", 2),
        ("Κόσμος", 2),
        ("LINE", 2),
        ("  line ", 2),
        ("missing", 0),
        ("", 0),
        ("   ", 0),
    ],
)
def test_case_accents_and_final_sigma_do_not_matter(page, query, count):
    assert len(find_on_page(page, query)) == count
    assert bool(count) == bool(query.strip() and fold(query)[0].strip() in fold_page(page))


def test_match_across_lines_marks_each_line(page):
    [rects] = find_on_page(page, "line second")
    assert len(rects) == 2
    assert rects[0].y0 < rects[1].y0 and rects[0].x0 > rects[1].x0


def test_fold_maps_back_to_the_source():
    text = "ά  ﬁ\u00adx"
    folded, sources = fold(text)
    assert folded == "α fix"
    assert [text[index] for index in sources] == ["ά", " ", "ﬁ", "ﬁ", "x"]


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_matches_are_where_the_reader_sees_them(rotation):
    with fitz.open() as document:
        page = document.new_page(width=400, height=600)
        page.insert_text((60, 80), "needle", color=(1, 0, 0), fontsize=20)
        page.set_rotation(rotation)
        box = fitz.Rect(150, 200, 300, 240)
        page.add_freetext_annot(
            (box * page.derotation_matrix).normalize(), "needle", fontsize=20, rotate=rotation
        )
        in_page, in_text_box = find_on_page(page, "needle")
        pixmap = page.get_pixmap()
        red = [
            (x, y) for y in range(pixmap.height) for x in range(pixmap.width)
            if pixmap.pixel(x, y)[0] > 200 and pixmap.pixel(x, y)[1] < 80
        ]
        assert red and all(in_page[0].contains(fitz.Point(point)) for point in red)
        assert (box + (-8, -8, 8, 8)).contains(in_text_box[0])
