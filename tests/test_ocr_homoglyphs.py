"""Tests for repairing mixed Greek/Latin words in OCR output."""

from docx import Document
from PIL import Image
import pytest

from src.ocr_homoglyphs import GREEK_TO_LATIN, LATIN_TO_GREEK, fix_mixed_scripts, fix_mixed_scripts_html
from src.ocr_to_word_worker import add_layout_blocks


def test_lookalike_tables_map_between_the_expected_scripts():
    assert all(ord(key) < 256 and ord(value) >= 0x370 for key, value in LATIN_TO_GREEK.items())
    assert all(ord(key) >= 0x370 and ord(value) < 128 for key, value in GREEK_TO_LATIN.items())


@pytest.mark.parametrize("text, expected", [
    ("Wind\u03bfws Ser\u03bder", "Windows Server"),
    ("W\u03af\u03b7d\u03bfws", "Windows"),
    ("E\u03c0\u03b9\u03bao\u03b9v\u03c9v\u03af\u03b1:", "Επικοινωνία:"),
    ("\u03bba\u03b8o\u03c2,  \u03bda\u03b9\n", "λαθος,  ναι\n"),
    ("H υπηρεσία και o πελάτης", "Η υπηρεσία και ο πελάτης"),
])
def test_mixed_words_are_given_a_single_script(text, expected):
    assert fix_mixed_scripts(text) == expected


@pytest.mark.parametrize("text", [
    "Cloud Backup και API access",
    "Η παρούσα σύμβαση",
    "4471/B AΒ-1234 \u03b1b12",
    "supp\u03bfrt@example.com www.ex\u03b1mple.com ex\u03b1mple.com/p\u03b1th",
    "C:\\D\u03bfcs my_\u03bdar",
    "Vitamin H is O negative",
    "W\u03c8q",  # Exclusive letters from both scripts: no safe answer.
])
def test_codes_addresses_and_unambiguous_text_are_unchanged(text):
    assert fix_mixed_scripts(text) == text


def test_table_markup_is_preserved():
    html = '<table><tr><td colspan="2">Wind\u03bfws</td><td>H υπηρεσία</td></tr></table>'
    assert fix_mixed_scripts_html(html) == (
        '<table><tr><td colspan="2">Windows</td><td>Η υπηρεσία</td></tr></table>'
    )


@pytest.mark.parametrize("fix_greek, first", [(True, "Η"), (False, "H")])
def test_layout_applies_correction_and_keeps_visual_rows(fix_greek, first):
    # The lone article cannot be corrected in its own fragment, only in the block.
    result = {
        "overall_ocr_res": {
            "rec_texts": ["H υπηρεσία Wind\u03bfws", "o", "πελάτης"],
            "rec_boxes": [[100, 100, 500, 130], [100, 140, 115, 170], [125, 140, 300, 170]],
            "rec_scores": [0.9, 0.9, 0.9],
        },
        "parsing_res_list": [
            {"label": "text", "content": "H υπηρεσία Wind\u03bfws\no πελάτης", "bbox": [90, 90, 510, 180]}
        ],
    }
    document = Document()
    add_layout_blocks(document, result, Image.new("RGB", (1000, 1400), "white"),
                      document.sections[0], fix_greek=fix_greek)
    rows = document.paragraphs[0].text.split("\n")
    assert len(rows) == 2
    assert rows[0] == f"{first} υπηρεσία " + ("Windows" if fix_greek else "Wind\u03bfws")
