"""Tests for the order in which the keyboard visits controls."""

from pathlib import Path
import sys


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ui_keyboard import neighbour, reading_order


# Four columns, with a last row that is not full, like the grid of page numbers.
GRID = [(column * 60, row * 60, 50, 50) for row in range(3) for column in range(4)][:10]


def test_controls_are_read_in_rows():
    boxes = [(300, 12, 40, 30), (0, 200, 100, 40), (10, 10, 40, 36), (120, 0, 40, 60)]
    assert reading_order(boxes) == [2, 3, 0, 1]
    assert reading_order([]) == []


def test_columns_that_start_together_are_read_from_the_left():
    assert reading_order([(900, 60, 340, 700), (0, 60, 150, 700), (150, 60, 750, 700)]) == [1, 2, 0]


def test_arrows_move_to_the_neighbour():
    assert neighbour(GRID, 5, 1, 0) == 6
    assert neighbour(GRID, 5, -1, 0) == 4
    assert neighbour(GRID, 5, 0, -1) == 1
    assert neighbour(GRID, 5, 0, 1) == 9


def test_arrows_stop_at_the_edges():
    assert neighbour(GRID, 3, 1, 0) is None
    assert neighbour(GRID, 0, 0, -1) is None
    assert neighbour(GRID, 9, 0, 1) is None


def test_down_reaches_a_wide_button_or_the_closest_one():
    assert neighbour([*GRID, (0, 200, 230, 40)], 9, 0, 1) == 10
    assert neighbour(GRID, 7, 0, 1) == 9
