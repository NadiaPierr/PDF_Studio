"""Tests for the edits behind the toolbar, checked on real PDF documents."""

from itertools import combinations
from pathlib import Path
import sys

import fitz
from PIL import Image
import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pdf_edits import PdfEdits


RED = (1, 0, 0)
BLUE = (0, 0, 1)
ROTATIONS = (0, 90, 180, 270)


def make_edits(rotation=0, pages=1):
    with fitz.open() as document:
        for number in range(1, pages + 1):
            page = document.new_page(width=400, height=600)
            page.insert_text((60, 80), f"Page {number} text")
            page.set_rotation(rotation)
        return PdfEdits(document.tobytes())


def assert_close(actual, expected, tolerance=2):
    assert list(actual) == pytest.approx(list(expected), abs=tolerance)


def colored_box(edits, matches):
    """Return the box of the rendered pixels whose colour satisfies *matches*."""
    pixmap = edits.document[0].get_pixmap()
    mask = Image.new("1", (pixmap.width, pixmap.height))
    mask.putdata([matches(*pixel) for pixel in zip(*[iter(pixmap.samples)] * 3)])
    return mask.getbbox()


def is_red(r, g, b):
    return r > 180 and g < 90 and b < 90


def is_blue(r, g, b):
    return b > 180 and r < 90 and g < 90


@pytest.mark.parametrize("rotation", ROTATIONS)
@pytest.mark.parametrize("kind", ["rectangle", "ellipse", "line", "arrow"])
def test_shapes_appear_where_they_are_drawn(rotation, kind):
    edits = make_edits(rotation)
    edits.add_shape(0, kind, (100, 120), (250, 220), RED, 2)
    assert_close(colored_box(edits, is_red), (100, 120, 250, 220), 8 if kind == "arrow" else 3)
    assert edits.document[0].rotation == rotation


@pytest.mark.parametrize("rotation", ROTATIONS)
@pytest.mark.parametrize("kind", ["rectangle", "line", "ink", "text"])
def test_moving_shifts_an_item_without_changing_its_size(rotation, kind):
    edits = make_edits(rotation)
    if kind == "ink":
        xref = edits.add_drawing(0, [(100, 100), (130, 140), (160, 100)], RED, 3)
    elif kind == "text":
        xref = edits.add_text(0, (100, 100), "Move me", 16, RED)
    else:
        xref = edits.add_shape(0, kind, (100, 100), (160, 140), RED, 3)
    before = colored_box(edits, is_red)
    for _ in range(3):
        xref = edits.move(0, xref, 20, 30)
    assert_close(colored_box(edits, is_red), [a + b for a, b in zip(before, (60, 90, 60, 90))])
    assert len(edits.items(0)) == 1


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_greek_text_is_upright_and_its_box_fits(rotation):
    edits = make_edits(rotation)
    xref = edits.add_text(0, (80, 150), "Καλημέρα κόσμε\nδεύτερη γραμμή", 16, RED)
    left, top, right, bottom = colored_box(edits, is_red)
    assert_close((left, top), (80, 150), 6)
    assert right - left > 2 * (bottom - top)
    box = edits.item(0, xref)["rect"]
    assert box.x0 - 1 <= left and right <= box.x1 + 1 and bottom <= box.y1 + 1
    assert box.height < 60
    text, size, color = edits.text_of(0, xref)
    assert (text, size, color) == ("Καλημέρα κόσμε\nδεύτερη γραμμή", 16, RED)


def test_text_near_the_page_edge_is_kept_on_the_page():
    edits = make_edits()
    xref = edits.add_text(0, (390, 595), "A sentence that needs several lines here", 16, RED)
    assert edits.document[0].rect.contains(edits.item(0, xref)["rect"])


def test_text_can_be_replaced_and_emptied():
    edits = make_edits()
    xref = edits.add_text(0, (80, 150), "Before", 12, RED)
    xref = edits.replace_text(0, xref, "After", 12, RED)
    assert edits.text_of(0, xref)[0] == "After"
    assert len(edits.items(0)) == 1
    assert edits.replace_text(0, xref, "  ", 12, RED) is None
    assert edits.items(0) == []


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_picture_is_upright_and_centred(rotation, tmp_path):
    path = tmp_path / "picture.png"
    picture = Image.new("RGB", (100, 40), "blue")
    picture.paste("red", (0, 0, 50, 40))
    picture.save(path)
    edits = make_edits(rotation)
    xref = edits.add_image(0, path)
    red, blue = colored_box(edits, is_red), colored_box(edits, is_blue)
    assert red[2] <= blue[0] + 2
    middle = edits.document[0].rect.width / 2
    assert red[2] == pytest.approx(middle, abs=2)
    assert edits.style_of(0, xref)[0] == ()
    edits.resize(0, xref, (20, 200, 120, 240))
    assert_close(edits.item(0, xref)["rect"], (20, 200, 120, 240))


@pytest.mark.parametrize("rotation", ROTATIONS)
@pytest.mark.parametrize("kind", ["highlight", "underline", "strikeout"])
def test_markup_covers_the_text(rotation, kind):
    edits = make_edits(rotation)
    page = edits.document[0]
    word = fitz.Rect(page.get_text("words")[0][:4])
    expected = (word * page.rotation_matrix).normalize()
    edits.add_markup(0, kind, [word], RED)
    assert not (fitz.Rect(colored_box(edits, is_red)) & expected).is_empty


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_only_the_marked_part_of_two_lines_reacts(rotation):
    edits = make_edits(rotation)
    matrix = edits.document[0].rotation_matrix
    end_of_first, start_of_second = fitz.Rect(200, 100, 300, 120), fitz.Rect(50, 120, 100, 140)
    xref = edits.add_markup(0, "highlight", [end_of_first, start_of_second], RED)
    for x, y in ((250, 110), (75, 130)):
        assert edits.item_at(0, *(fitz.Point(x, y) * matrix))["xref"] == xref
    for x, y in ((100, 108), (250, 132)):
        assert edits.item_at(0, *(fitz.Point(x, y) * matrix)) is None


def test_restyle_changes_colour_and_width():
    edits = make_edits()
    xref = edits.add_shape(0, "rectangle", (100, 100), (200, 200), RED, 1)
    xref = edits.restyle(0, xref, color=BLUE)
    xref = edits.restyle(0, xref, size=5)
    assert colored_box(edits, is_red) is None
    assert colored_box(edits, is_blue) is not None
    page = edits.document[0]
    assert page.load_annot(xref).border["width"] == 5
    assert edits.style_of(0, xref) == (BLUE, 5)
    text = edits.add_text(0, (80, 300), "Text", 16, RED)
    assert edits.style_of(0, text) == (RED, 16)


def test_smallest_item_is_picked_first():
    edits = make_edits()
    small = edits.add_shape(0, "rectangle", (150, 150), (180, 180), RED, 1)
    large = edits.add_shape(0, "rectangle", (100, 100), (300, 300), RED, 1)
    assert edits.item_at(0, 160, 160)["xref"] == small
    assert edits.item_at(0, 250, 250)["xref"] == large
    assert edits.item_at(0, 350, 350) is None


def test_undo_and_redo_track_unsaved_changes(tmp_path):
    edits = make_edits(pages=2)
    assert not edits.has_changes and not edits.can_undo
    edits.add_shape(0, "line", (10, 10), (90, 90), RED, 1)
    edits.rotate_pages([0])
    edits.delete_pages([1])
    assert edits.document.page_count == 1

    edits.save(tmp_path / "saved.pdf")
    assert not edits.has_changes
    assert edits.undo() is None
    assert edits.has_changes and edits.document.page_count == 2
    edits.undo()
    edits.undo()
    assert not edits.can_undo
    assert edits.document[0].rotation == 0 and edits.items(0) == []
    assert edits.redo() == 0
    assert len(edits.items(0)) == 1
    edits.rotate_pages([1])
    assert not edits.can_redo


@pytest.mark.parametrize(
    ("page", "gap", "order", "position"),
    [
        (0, 3, "2314", 2),
        (0, 4, "2341", 3),
        (3, 0, "4123", 0),
        (2, 1, "1324", 1),
        (1, 3, "1324", 2),
    ],
)
def test_pages_can_be_reordered(page, gap, order, position):
    def numbers():
        return "".join(page.get_text().split()[1] for page in edits.document)

    edits = make_edits(pages=4)
    assert edits.move_pages([page], gap) == [position]
    assert numbers() == order
    edits.undo()
    assert numbers() == "1234"


def test_groups_of_pages_move_together():
    edits = make_edits(pages=6)
    for size in range(1, 7):
        for pages in combinations(range(6), size):
            for gap in range(7):
                rest = [page for page in range(6) if page not in pages]
                left = [page for page in rest if page < gap]
                expected = [*left, *pages, *rest[len(left):]]
                places = edits.move_pages(pages, gap)
                order = [int(page.get_text().split()[1]) - 1 for page in edits.document]
                assert order == expected, (pages, gap)
                assert [order[place] for place in places] == list(pages)
                edits.undo()


def test_several_pages_are_one_undo_step():
    edits = make_edits(pages=5)
    edits.rotate_pages([0, 2, 4])
    assert [page.rotation for page in edits.document] == [90, 0, 90, 0, 90]
    edits.delete_pages([4, 1, 2])
    assert [page.get_text().split()[1] for page in edits.document] == ["1", "4"]
    edits.undo()
    assert edits.document.page_count == 5
    edits.undo()
    assert not edits.can_undo and not any(page.rotation for page in edits.document)


def test_a_failed_edit_leaves_the_document_unchanged():
    edits = make_edits()
    with pytest.raises(Exception):
        with edits.step():
            edits.document[0].set_rotation(90)
            raise RuntimeError("stop")
    assert edits.document[0].rotation == 0
    assert not edits.can_undo and not edits.has_changes


def test_saving_over_the_opened_file_keeps_edits_editable(tmp_path):
    path = tmp_path / "file.pdf"
    path.write_bytes(make_edits().snapshots[0])
    edits = PdfEdits(path.read_bytes())
    xref = edits.add_text(0, (80, 150), "Σημείωση", 14, RED)
    edits.save(path)
    edits.move(0, xref, 10, 10)
    assert edits.has_changes
    assert [file.name for file in tmp_path.iterdir()] == ["file.pdf"]

    reopened = PdfEdits(path.read_bytes())
    [item] = reopened.items(0)
    assert reopened.text_of(0, item["xref"])[0] == "Σημείωση"


def protected_pdf(password, permissions=-4):
    with fitz.open() as document:
        document.new_page().insert_text((60, 80), "Secret text")
        return document.tobytes(
            encryption=fitz.PDF_ENCRYPT_AES_256, user_pw=password, owner_pw="owner",
            permissions=permissions,
        )


def test_protection_survives_editing_undo_and_saving(tmp_path):
    path = tmp_path / "protected.pdf"
    edits = PdfEdits(protected_pdf("κωδικός"), "κωδικός")
    for _ in range(3):
        edits.add_shape(0, "rectangle", (100, 100), (200, 200), RED, 2)
    edits.undo()
    edits.redo()
    edits.undo()
    edits.save(path)

    with fitz.open(path) as saved:
        assert saved.needs_pass and not saved.authenticate("wrong")
        assert saved.authenticate("owner")
        assert saved.authenticate("κωδικός")
        assert saved[0].get_text().strip() == "Secret text"
        assert len(list(saved[0].annots())) == 2


def test_restrictions_without_a_password_are_kept(tmp_path):
    path = tmp_path / "restricted.pdf"
    edits = PdfEdits(protected_pdf("", permissions=fitz.PDF_PERM_PRINT))
    edits.rotate_pages([0])
    edits.save(path)
    with fitz.open(path) as saved:
        assert not saved.needs_pass and saved.metadata["encryption"]
        assert not saved.permissions & fitz.PDF_PERM_MODIFY


def test_wrong_password_is_refused():
    with pytest.raises(ValueError):
        PdfEdits(protected_pdf("right"), "wrong")
