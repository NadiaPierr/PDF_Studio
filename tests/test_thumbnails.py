"""Tests for the layout of the page thumbnails."""

from pathlib import Path
import sys

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ui_thumbnails import THUMB_HEIGHT, THUMB_WIDTH, gap_at, thumbnail_layout


SIZES = [(595, 842), (842, 595), (100, 5000), (5000, 100)]


@pytest.mark.parametrize("scale", [1.0, 1.5])
def test_thumbnails_fit_and_do_not_overlap(scale):
    boxes = thumbnail_layout(SIZES, 143 * scale, scale)
    for x, _y, width, height in boxes:
        assert 0 <= x and x + width <= 143 * scale
        assert 1 <= width <= THUMB_WIDTH * scale + 1
        assert 1 <= height <= THUMB_HEIGHT * scale + 1
    for above, below in zip(boxes, boxes[1:]):
        assert above[1] + above[3] < below[1]


def test_gap_follows_the_pointer():
    boxes = thumbnail_layout(SIZES[:1] * 3, 143)
    middles = [y + height / 2 for _x, y, _width, height in boxes]
    assert gap_at(boxes, -50) == 0
    assert [gap_at(boxes, middle - 1) for middle in middles] == [0, 1, 2]
    assert [gap_at(boxes, middle + 1) for middle in middles] == [1, 2, 3]
