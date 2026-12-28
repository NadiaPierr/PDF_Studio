"""Tests for filling in PDF forms, on real PDF documents."""

from pathlib import Path
import sys

import fitz
import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pdf_edits import PdfEdits


CITIES = "[[(ATH)(Athens)][(PAR)(Paris)]]"


def add_radio_group(document, page):
    """Add buttons that share one field, as form programs write them."""
    parent, kids = document.get_new_xref(), []

    def drawing(content):
        xref = document.get_new_xref()
        document.update_object(xref, "<</Type/XObject/Subtype/Form/BBox[0 0 16 16]>>")
        document.update_stream(xref, content)
        return xref

    for index, name in enumerate(("Small", "Large")):
        kid = document.get_new_xref()
        x, y = 50 + 30 * index, page.rect.height - 386
        on, off = drawing(b"1 1 14 14 re S 4 4 8 8 re f"), drawing(b"1 1 14 14 re S")
        document.update_object(kid, (
            f"<</Type/Annot/Subtype/Widget/F 4/Parent {parent} 0 R/P {page.xref} 0 R"
            f"/Rect[{x} {y} {x + 16} {y + 16}]/AS/Off"
            f"/AP<</N<</{name} {on} 0 R/Off {off} 0 R>>>>>>"
        ))
        kids.append(f"{kid} 0 R")
    document.update_object(
        parent, f"<</FT/Btn/Ff {1 << 15}/T(size)/V/Off/Kids[{' '.join(kids)}]>>"
    )
    append(document, page.xref, "Annots", " ".join(kids))
    append(document, *fields_key(document), f"{parent} 0 R")


def fields_key(document):
    kind, value = document.xref_get_key(document.pdf_catalog(), "AcroForm")
    if kind == "xref":
        return int(value.split()[0]), "Fields"
    return document.pdf_catalog(), "AcroForm/Fields"


def append(document, xref, key, entries):
    kind, value = document.xref_get_key(xref, key)
    if kind == "xref":
        value = document.xref_object(int(value.split()[0]))
    document.xref_set_key(xref, key, f"{value.rstrip()[:-1]} {entries}]")


def make_form(rotation=0, **options):
    document = fitz.open()
    page = document.new_page()

    def add(kind, name, y, height=22, width=250, **values):
        widget = fitz.Widget()
        widget.field_type, widget.field_name = kind, name
        widget.rect = fitz.Rect(50, y, 50 + width, y + height)
        widget.text_fontsize = 12
        for key, value in values.items():
            setattr(widget, key, value)
        page.add_widget(widget)

    add(fitz.PDF_WIDGET_TYPE_TEXT, "name", 50)
    add(fitz.PDF_WIDGET_TYPE_TEXT, "notes", 80, 70, field_flags=fitz.PDF_TX_FIELD_IS_MULTILINE)
    add(fitz.PDF_WIDGET_TYPE_TEXT, "code", 160, text_maxlen=5)
    add(fitz.PDF_WIDGET_TYPE_TEXT, "locked", 190, field_value="fixed", field_flags=1)
    add(fitz.PDF_WIDGET_TYPE_CHECKBOX, "agree", 220, 16, 16)
    add(fitz.PDF_WIDGET_TYPE_COMBOBOX, "city", 250, choice_values=["x"])
    add(fitz.PDF_WIDGET_TYPE_LISTBOX, "list", 280, 60, choice_values=["One", "Δύο", "Three"])
    add_radio_group(document, page)
    page = document[0]
    city = next(widget for widget in page.widgets() if widget.field_name == "city")
    document.xref_set_key(city.xref, "Opt", CITIES)
    page.set_rotation(rotation)
    return PdfEdits(document.tobytes(**options), options.get("user_pw", ""))


def field(edits, name, number=0, page=0):
    return [field for field in edits.fields(page) if field["name"] == name][number]


def fill(edits, name, value, number=0):
    edits.fill_field(0, field(edits, name, number), value)


def test_fields_are_described_in_order_without_the_locked_one():
    edits = make_form()
    assert [(item["name"], item["kind"]) for item in edits.fields(0)] == [
        ("name", "text"), ("notes", "text"), ("code", "text"), ("agree", "check"),
        ("city", "choice"), ("list", "list"), ("size", "radio"), ("size", "radio"),
    ]
    assert field(edits, "notes")["multiline"] and not field(edits, "name")["multiline"]
    assert field(edits, "city")["choices"] == [("ATH", "Athens"), ("PAR", "Paris")]
    assert PdfEdits(plain_pdf()).fields(0) == []


def plain_pdf():
    document = fitz.open()
    document.new_page()
    return document.tobytes()


def test_greek_text_is_shown_and_saved(tmp_path):
    edits = make_form()
    fill(edits, "name", "Γειά σου Ελένη é")
    fill(edits, "notes", "Πρώτη γραμμή\nSecond")
    path = tmp_path / "filled.pdf"
    edits.save(path)
    with fitz.open(path) as saved:
        text = saved[0].get_text()
        assert "Γειά σου Ελένη é" in text and "Πρώτη γραμμή\nSecond" in text
        values = {widget.field_name: widget.field_value for widget in saved[0].widgets()}
    assert values["name"] == "Γειά σου Ελένη é"


def test_text_is_cut_at_the_limit_of_the_field():
    edits = make_form()
    fill(edits, "code", "1234567")
    assert field(edits, "code")["value"] == "12345"


def test_boxes_and_radio_buttons():
    edits = make_form()
    fill(edits, "agree", True)
    assert field(edits, "agree")["value"]
    fill(edits, "size", True, 0)
    fill(edits, "size", True, 1)
    assert [field(edits, "size", number)["value"] for number in (0, 1)] == [False, True]
    fill(edits, "agree", False)
    assert not field(edits, "agree")["value"]


def test_filling_in_keeps_the_design_of_a_button():
    edits = make_form()
    button = field(edits, "size")
    before = edits.document.xref_get_key(button["xref"], "AP")
    fill(edits, "size", True)
    assert edits.document.xref_get_key(button["xref"], "AP") == before


def test_a_choice_shows_its_text_and_stores_its_value(tmp_path):
    edits = make_form()
    fill(edits, "city", "PAR")
    path = tmp_path / "filled.pdf"
    edits.save(path)
    again = PdfEdits(path.read_bytes())
    assert field(again, "city")["value"] == "PAR"
    assert "Paris" in again.document[0].get_text()
    fill(again, "city", "")
    assert field(again, "city")["value"] == "" and "Paris" not in again.document[0].get_text()


def test_the_chosen_line_of_a_list_is_coloured():
    edits = make_form()

    def colored_rows():
        pixmap = edits.document[0].get_pixmap(clip=(60, 280, 290, 340), alpha=False)
        return [
            y for y in range(pixmap.height)
            if 140 < pixmap.pixel(pixmap.width - 5, y)[0] < 190
        ]

    assert not colored_rows()
    fill(edits, "list", "One")
    first = colored_rows()
    fill(edits, "list", "Δύο")
    second = colored_rows()
    assert field(edits, "list")["value"] == "Δύο"
    assert first and second and 10 < second[0] - first[0] < 18


def test_each_value_is_one_undo_step():
    edits = make_form()
    fill(edits, "name", "Anna")
    fill(edits, "agree", True)
    assert edits.undo() == 0
    assert field(edits, "name")["value"] == "Anna" and not field(edits, "agree")["value"]
    edits.undo()
    assert field(edits, "name")["value"] == "" and not edits.can_undo


@pytest.mark.parametrize("rotation", [90, 180, 270])
def test_fields_of_turned_pages_are_where_the_reader_sees_them(rotation):
    edits = make_form(rotation)
    fill(edits, "name", "Anna")
    page = edits.document[0]
    word = next(word for word in page.get_text("words") if word[4] == "Anna")
    seen = (fitz.Rect(word[:4]) * page.rotation_matrix).normalize()
    assert field(edits, "name")["rect"].contains(seen + (2, 2, -2, -2))


def test_a_field_on_two_pages_changes_everywhere():
    document = fitz.open()
    pages = [document.new_page().xref, document.new_page().xref]
    font = document.get_new_xref()
    document.update_object(font, "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>")
    parent, kids = document.get_new_xref(), []
    for page in pages:
        kid = document.get_new_xref()
        document.update_object(kid, (
            f"<</Type/Annot/Subtype/Widget/F 4/Parent {parent} 0 R/P {page} 0 R"
            "/Rect[50 700 300 722]>>"
        ))
        document.xref_set_key(page, "Annots", f"[{kid} 0 R]")
        kids.append(f"{kid} 0 R")
    document.update_object(
        parent, f"<</FT/Tx/T(name)/DA(/Helv 12 Tf 0 g)/Kids[{' '.join(kids)}]>>"
    )
    document.xref_set_key(
        document.pdf_catalog(), "AcroForm",
        f"<</Fields[{parent} 0 R]/DR<</Font<</Helv {font} 0 R>>>>/XFA(old)>>",
    )
    edits = PdfEdits(document.tobytes())
    assert field(edits, "name")["shared"]
    fill(edits, "name", "Άννα")
    assert ["Άννα" in page.get_text() for page in edits.document] == [True, True]
    assert field(edits, "name", page=1)["value"] == "Άννα"
    assert edits.undo() is None
    edits.redo()
    catalog = edits.document.pdf_catalog()
    assert edits.document.xref_get_key(catalog, "AcroForm/XFA")[0] == "null"


def test_protection_survives_filling_in(tmp_path):
    edits = make_form(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner")
    fill(edits, "name", "Anna")
    path = tmp_path / "filled.pdf"
    edits.save(path)
    with fitz.open(path) as saved:
        assert saved.needs_pass and saved.authenticate("secret")
        assert "Anna" in saved[0].get_text()


def test_extracted_and_moved_pages_keep_their_values():
    edits = make_form()
    fill(edits, "name", "Anna")
    edits.document.new_page()
    edits.move_pages([0], 2)
    assert field(edits, "name", page=1)["value"] == "Anna"
    with fitz.open() as extracted:
        extracted.insert_pdf(edits.document, from_page=1, to_page=1)
        assert "Anna" in extracted[0].get_text()
        assert next(extracted[0].widgets()).field_value == "Anna"
