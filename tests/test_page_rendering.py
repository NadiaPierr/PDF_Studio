"""Tests for choosing which pages of the preview to render."""

from pathlib import Path
import sys

import fitz
import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from main import PDFEditorApp, page_pixel_size, pages_near_view


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_predicted_size_matches_the_rendered_page(rotation):
    with fitz.open() as document:
        for width, height in ((595, 842), (595.276, 841.89), (612.5, 791.4), (3, 900)):
            page = document.new_page(width=width, height=height)
            page.set_rotation(rotation)
            cropped = document.new_page(width=width, height=height)
            cropped.set_cropbox(fitz.Rect(0.4, 10.3, width - 0.7, height - 20.6))
            cropped.set_rotation(rotation)
        for page in document:
            for scale in (0.31, 0.7412, 1, 1.337, 2.5):
                image = PDFEditorApp.render_page_image(None, page, scale)
                assert page_pixel_size(page, scale) == image.size


def test_pages_near_view_starts_with_the_visible_ones():
    layouts = [{"page_index": index, "y": index * 110, "height": 100} for index in range(10)]
    assert pages_near_view(layouts, 330, 430, 0) == [3]
    assert pages_near_view(layouts, 380, 500, 0) == [3, 4]
    assert pages_near_view(layouts, 330, 430, 100) == [3, 2, 4]
    assert pages_near_view([], 0, 100, 100) == []
