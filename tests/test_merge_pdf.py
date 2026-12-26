"""Tests for the Merge PDFs workflow."""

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


def merge_app():
    """Return the minimum app state needed by ``merge_pdf_files``."""
    app = SimpleNamespace(
        show_working=lambda *_args: None,
        saved=[],
    )
    app.show_saved = app.saved.append
    app.load_pdf_calls = []
    app.load_pdf = app.load_pdf_calls.append
    return app


def test_merge_pdf_files_combines_pages_in_selected_order(tmp_path, monkeypatch):
    first_pdf = tmp_path / "first.pdf"
    second_pdf = tmp_path / "second.pdf"
    output_pdf = tmp_path / "merged.pdf"
    create_pdf(first_pdf, ["First page", "Second page"])
    create_pdf(second_pdf, ["Third page"])

    app = merge_app()
    monkeypatch.setattr(
        main.filedialog, "asksaveasfilename", lambda **_kwargs: str(output_pdf)
    )
    monkeypatch.setattr(main.messagebox, "showwarning", lambda *_args: None)
    monkeypatch.setattr(main.messagebox, "showerror", lambda *_args: None)

    PDFEditorApp.merge_pdf_files(app, [first_pdf, second_pdf])

    assert output_pdf.is_file()
    with fitz.open(output_pdf) as merged_pdf:
        assert merged_pdf.page_count == 3
        assert [page.get_text().strip() for page in merged_pdf] == [
            "First page",
            "Second page",
            "Third page",
        ]
    assert app.load_pdf_calls == [output_pdf]
    assert app.saved == [output_pdf]
