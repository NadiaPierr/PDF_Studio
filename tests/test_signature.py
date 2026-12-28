"""Tests for making, remembering and placing a signature."""

from pathlib import Path
import sys

import fitz
from PIL import Image, ImageDraw, ImageFilter
import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pdf_edits import PdfEdits
from signature import NoSignatureFound, SignatureStore, from_picture, from_strokes


INK = (20, 60, 160)


def photo(path, ink=(30, 40, 110)):
    """A signature on paper that gets darker to the right, as in a photo."""
    image = Image.new("RGB", (900, 500))
    pen = ImageDraw.Draw(image)
    for x in range(900):
        shade = 235 - x // 9
        pen.line((x, 0, x, 500), fill=(shade, shade, shade - 8))
    if ink:
        pen.line((250, 300, 350, 180, 420, 320, 600, 220), fill=ink, width=9, joint="curve")
    image.filter(ImageFilter.GaussianBlur(1)).save(path)
    return path


def test_drawing_is_trimmed_and_transparent():
    picture = from_strokes([[(100, 50), (200, 100), (300, 50)]], (500, 200), INK, 3)
    assert picture.width == pytest.approx(406, abs=16)
    assert picture.getpixel((0, picture.height - 1))[3] == 0
    assert max(picture.getchannel("A").getextrema()) > 240
    assert picture.getpixel((picture.width // 2, picture.height // 2))[:3] == INK


def test_a_single_dot_is_a_drawing_but_nothing_is_not():
    assert from_strokes([[(50, 50)]], (100, 100), INK, 3).width > 5
    with pytest.raises(NoSignatureFound):
        from_strokes([], (100, 100), INK, 3)


def test_paper_and_shadow_are_removed_from_a_photo(tmp_path):
    picture = from_picture(photo(tmp_path / "photo.jpg"))
    assert picture.width == pytest.approx(360, abs=30)
    assert picture.height == pytest.approx(150, abs=30)
    alpha = picture.getchannel("A")
    assert alpha.getpixel((picture.width - 3, picture.height - 3)) == 0
    assert alpha.getextrema()[1] == 255
    red, _green, blue, _alpha = picture.getpixel((5, 5))
    assert blue > red + 40


def test_a_cut_out_picture_keeps_its_transparency(tmp_path):
    image = Image.new("RGBA", (200, 100))
    ImageDraw.Draw(image).line((50, 50, 150, 50), fill=(*INK, 255), width=6)
    image.save(tmp_path / "cut.png")
    picture = from_picture(tmp_path / "cut.png")
    assert picture.width == pytest.approx(101, abs=2) and picture.height < 9


def test_empty_paper_has_no_signature(tmp_path):
    with pytest.raises(NoSignatureFound):
        from_picture(photo(tmp_path / "photo.png", None))


def test_signature_is_remembered_only_when_wanted(tmp_path):
    path = tmp_path / "folder" / "signature.png"
    picture = Image.new("RGBA", (30, 10), (*INK, 128))
    store = SignatureStore(path)
    assert store.picture is None
    store.keep(picture, True)
    assert SignatureStore(path).picture.getpixel((0, 0)) == (*INK, 128)
    store.keep(picture, False)
    assert store.picture is not None and not path.exists()
    store.keep(picture, True)
    store.forget()
    assert store.picture is None and SignatureStore(path).picture is None


def test_a_damaged_file_is_no_signature(tmp_path):
    path = tmp_path / "signature.png"
    path.write_bytes(b"not a picture")
    assert SignatureStore(path).picture is None


@pytest.mark.parametrize("rotation", (0, 90, 180, 270))
@pytest.mark.parametrize("center", ((200, 300), (0, 0), (5000, 5000)))
def test_signature_lands_upright_where_it_was_placed(rotation, center):
    with fitz.open() as document:
        document.new_page(width=400, height=600).insert_text((190, 300), "text below")
        document[0].set_rotation(rotation)
        edits = PdfEdits(document.tobytes())
    image = Image.new("RGBA", (300, 100))
    ImageDraw.Draw(image).rectangle((0, 0, 149, 99), fill=(255, 0, 0, 255))
    expected = edits.signature_rect(0, image.size, center)
    xref = edits.add_signature(0, image, center)
    rect = edits.item(0, xref)["rect"]
    assert all(abs(a - b) < 1.5 for a, b in zip(rect, expected))
    assert edits.document[0].rect.contains(expected) and expected.width == pytest.approx(150)
    pixmap = edits.document[0].get_pixmap()
    y = int((expected.y0 + expected.y1) / 2)
    assert pixmap.pixel(int(expected.x0 + 20), y)[:3] == (255, 0, 0)
    assert pixmap.pixel(int(expected.x1 - 8), int(expected.y0 + 4))[:3] == (255, 255, 255)
    edits.undo()
    assert edits.items(0) == []
