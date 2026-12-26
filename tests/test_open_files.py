"""Tests for routing opened files and for recognising scanned pages."""

from io import BytesIO
from pathlib import Path
import sys
from types import SimpleNamespace

import fitz
from PIL import Image
import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import main
from main import PDFEditorApp
from ui_shell import format_page_ranges, shorten


def open_target(screen="start", file_kind="merge", file_list=(), converting=False, discard=True):
    target = SimpleNamespace(
        screen=screen,
        file_kind=file_kind,
        file_list=list(file_list),
        block_while_converting=lambda: converting,
        resolve_unsaved_changes=lambda: discard,
        opened=[],
    )
    target.load_pdf = lambda path: target.opened.append(("pdf", path))
    target.show_files = lambda kind, paths: target.opened.append((kind, list(paths)))
    return target


def paths(*names):
    return [Path(name) for name in names]


@pytest.mark.parametrize(
    ("names", "kind"),
    [
        (["a.pdf", "b.PDF"], "merge"),
        (["a.png", "b.JPG"], "images"),
        (["a.doc"], "word"),
        (["a.DOCX"], "word"),
    ],
)
def test_files_go_to_the_screen_for_their_type(names, kind):
    target = open_target()
    PDFEditorApp.open_paths(target, paths(*names))
    assert target.opened == [(kind, paths(*names))]


def test_a_single_pdf_is_opened():
    target = open_target()
    PDFEditorApp.open_paths(target, paths("a.pdf"))
    assert target.opened == [("pdf", Path("a.pdf"))]


def test_dropping_on_a_file_list_adds_to_it():
    target = open_target("files", "merge", paths("a.pdf"))
    PDFEditorApp.open_paths(target, paths("b.pdf"))
    assert target.opened == [("merge", paths("a.pdf", "b.pdf"))]


@pytest.mark.parametrize("names", [["a.pdf", "b.png"], ["a.docx", "b.docx"], ["a.txt"]])
def test_unsupported_selections_are_explained(names, monkeypatch):
    warnings = []
    monkeypatch.setattr(main.messagebox, "showwarning", lambda *args: warnings.append(args))
    target = open_target()
    PDFEditorApp.open_paths(target, paths(*names))
    assert target.opened == []
    assert len(warnings) == 1


def test_files_cannot_be_opened_during_a_conversion():
    target = open_target(converting=True)
    PDFEditorApp.open_paths(target, paths("a.pdf"))
    assert target.opened == []


@pytest.mark.parametrize("names", [["a.pdf"], ["a.png"]])
def test_cancelling_the_save_question_keeps_the_document_open(names):
    target = open_target("tools", discard=False)
    PDFEditorApp.open_paths(target, paths(*names))
    assert target.opened == []


def page_with(image_rect=None, text=""):
    document = fitz.open()
    page = document.new_page(width=600, height=800)
    if image_rect:
        buffer = BytesIO()
        Image.new("RGB", (60, 80), "gray").save(buffer, format="PNG")
        page.insert_image(fitz.Rect(image_rect), stream=buffer.getvalue(), keep_proportion=False)
    if text:
        page.insert_textbox(fitz.Rect(50, 50, 550, 750), text)
    return document, page


@pytest.mark.parametrize(
    ("image_rect", "text", "expected"),
    [
        ((0, 0, 600, 800), "", True),
        ((0, 0, 600, 800), "12", True),
        ((0, 0, 600, 800), "Readable text over a background picture. " * 3, False),
        ((50, 50, 200, 200), "", False),
        (None, "", False),
        (None, "Readable text without any pictures. " * 3, False),
    ],
)
def test_page_is_scan(image_rect, text, expected):
    document, page = page_with(image_rect, text)
    try:
        assert PDFEditorApp.page_is_scan(page) is expected
    finally:
        document.close()


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("Analyzing scanned page 4 of 12 at 4.2x...", "Reading page 4 of 12"),
        ("Extracting digital text from page 1 of 3...", "Reading page 1 of 3"),
        ("Creating Word document...", "Creating Word document..."),
    ],
)
def test_friendly_progress(status, expected):
    assert PDFEditorApp.friendly_progress(status) == expected


@pytest.mark.parametrize(
    ("pages", "expected"),
    [(set(), ""), ({2}, "2"), ({1, 3, 5, 6, 7}, "1, 3, 5-7"), ({4, 3}, "3-4")],
)
def test_format_page_ranges_round_trips(pages, expected):
    assert format_page_ranges(pages) == expected
    if pages:
        parsed = PDFEditorApp.parse_page_selection(None, expected, total_pages=10)
        assert {index + 1 for index in parsed} == pages


def test_shorten_keeps_the_extension():
    assert shorten("short.pdf", 20) == "short.pdf"
    result = shorten("a" * 80 + ".pdf", 30)
    assert len(result) == 30
    assert result.endswith(".pdf")
