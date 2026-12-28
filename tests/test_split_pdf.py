"""Integration tests for the Split PDF workflow, without a running GUI."""

from pathlib import Path
import sys
from types import SimpleNamespace

import fitz


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import main
from main import PDFEditorApp


def create_pdf(path, page_texts):
    with fitz.open() as document:
        for text in page_texts:
            page = document.new_page()
            page.insert_text((72, 72), text)
        document.save(path)


def split_app(source_pdf, source_path):
    app = SimpleNamespace(
        pdf_document=source_pdf,
        pdf_path=source_path,
        show_working=lambda *_args: None,
        saved=[],
    )
    app.show_saved = app.saved.append
    app.parse_page_selection = lambda selection, total_pages: PDFEditorApp.parse_page_selection(
        None, selection, total_pages
    )
    return app


def test_split_pdf_pages_writes_requested_pages_in_order(tmp_path, monkeypatch):
    source_path = tmp_path / "source.pdf"
    output_path = tmp_path / "split.pdf"
    create_pdf(source_path, ["Page one", "Page two", "Page three", "Page four"])

    monkeypatch.setattr(
        main.filedialog, "asksaveasfilename", lambda **_kwargs: str(output_path)
    )
    monkeypatch.setattr(main.messagebox, "showwarning", lambda *_args: None)
    monkeypatch.setattr(main.messagebox, "showerror", lambda *_args: None)

    with fitz.open(source_path) as source_pdf:
        app = split_app(source_pdf, source_path)
        PDFEditorApp.split_pdf_pages(app, "2, 4-3")

        # A reversed range is invalid and must leave no output behind.
        assert not output_path.exists()
        assert app.saved == []

        PDFEditorApp.split_pdf_pages(app, "2, 4, 2")

    assert output_path.is_file()
    with fitz.open(output_path) as split_pdf:
        assert split_pdf.page_count == 2
        assert [page.get_text().strip() for page in split_pdf] == ["Page two", "Page four"]
    assert app.saved == [output_path]


def test_split_pdf_rejects_replacing_source_file(tmp_path, monkeypatch):
    source_path = tmp_path / "source.pdf"
    create_pdf(source_path, ["Page one", "Page two"])
    warnings = []
    monkeypatch.setattr(
        main.filedialog, "asksaveasfilename", lambda **_kwargs: str(source_path)
    )
    monkeypatch.setattr(main.messagebox, "showwarning", lambda *args: warnings.append(args))

    with fitz.open(source_path) as source_pdf:
        app = split_app(source_pdf, source_path)
        PDFEditorApp.split_pdf_pages(app, "1")

    assert warnings == [("Invalid output", "Save the extracted pages with a different name.")]
    assert app.saved == []


def test_extracting_from_a_protected_pdf_asks_first(tmp_path, monkeypatch):
    source_path = tmp_path / "source.pdf"
    output_path = tmp_path / "split.pdf"
    with fitz.open() as document:
        document.new_page()
        document.save(
            source_path, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner"
        )
    answers = [False, True]
    monkeypatch.setattr(main.messagebox, "askokcancel", lambda *_args, **_kwargs: answers.pop(0))
    monkeypatch.setattr(
        main.filedialog, "asksaveasfilename", lambda **_kwargs: str(output_path)
    )
    with fitz.open(source_path) as source_pdf:
        assert source_pdf.authenticate("secret")
        app = split_app(source_pdf, source_path)
        PDFEditorApp.split_pdf_pages(app, "1")
        assert not output_path.exists()
        PDFEditorApp.split_pdf_pages(app, "1")
    assert output_path.is_file() and answers == []
