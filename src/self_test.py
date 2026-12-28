"""Check of the packaged application: ``PDF Studio.exe --self-test report.json [scan.pdf]``.

It uses the parts most likely to be missing from a build and reports each result.
With a scanned PDF it also converts that with OCR, which takes a few minutes.
"""

import json
from pathlib import Path
import queue
import tempfile
import traceback

import fitz
from PIL import Image


def run(app, report_path, scan_path=None):
    results = {}

    def check(name, action):
        try:
            results[name] = action() or "ok"
        except Exception:
            results[name] = "FAILED\n" + traceback.format_exc()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        folder = Path(folder)
        source, picture, word = folder / "δοκιμή.pdf", folder / "a.png", folder / "a.docx"
        with fitz.open() as document:
            for number in (1, 2):
                document.new_page().insert_htmlbox(
                    fitz.Rect(50, 50, 500, 200), f"Καλημέρα κόσμε {number}"
                )
            document.save(source)
        Image.new("RGB", (40, 30), "teal").save(picture)

        def open_document():
            app.load_pdf(source)
            app.update()
            assert app.pdf_document.page_count == 2 and app.preview_images

        def edit_and_save():
            app.edits.add_text(0, (80, 300), "Σημείωση", 14, (1, 0, 0))
            app.edits.add_image(0, picture)
            app.edits.save(source)
            with fitz.open(source) as saved:
                assert "Σημείωση" in saved[0].get_text() and len(list(saved[0].annots())) == 2

        def convert_to_word():
            from docx import Document

            app.convert_pdf_to_word(str(word))
            text = "\n".join(paragraph.text for paragraph in Document(str(word)).paragraphs)
            assert "Καλημέρα" in text, text

        def search():
            from text_search import find_on_page

            assert find_on_page(app.pdf_document[1], "ΚΑΛΗΜΕΡΑ")

        def word_automation():
            import pythoncom  # noqa: F401
            import win32com.client  # noqa: F401

        def list_printers():
            import win32gui  # noqa: F401
            from printing import Printer, list_printers

            names, default = list_printers()
            return f"{len(names)} found" if default is None or Printer(default) else ""

        def ocr_files():
            from ocr_runtime import LINES_WORKER, WORKER, bundled_path, is_packaged, ocr_command

            if is_packaged():
                for name in (WORKER, LINES_WORKER, "ocr_lines.py", "ocr_typography.py", "ocr_homoglyphs.py",
                             "setup_ocr.ps1", "requirements-ocr.txt"):
                    assert (bundled_path("ocr") / name).is_file(), name
            return "ready" if ocr_command() else "not set up"

        def add_text_layer():
            corners = [(50, 500), (150, 500), (150, 520), (50, 520)]
            app.edits.add_text_layer({0: [[("αόρατο", corners)]]})
            assert app.edits.document[0].search_for("αόρατο")

        def fill_form():
            from pdf_edits import PdfEdits

            with fitz.open() as document:
                widget = fitz.Widget()
                widget.field_type, widget.field_name = fitz.PDF_WIDGET_TYPE_TEXT, "name"
                widget.rect = fitz.Rect(50, 50, 300, 72)
                document.new_page().add_widget(widget)
                form = PdfEdits(document.tobytes())
            form.fill_field(0, form.fields(0)[0], "Ελένη")
            assert "Ελένη" in form.document[0].get_text()

        def read_scan():
            from ocr_runtime import LINES_WORKER

            output = folder / "words.json"
            app.scan_to_word_events = queue.Queue()
            app.scan_to_word_cancel_requested.clear()
            app.run_ocr_worker(LINES_WORKER, scan_path, output, "el", ["0"], "")
            events = []
            while not app.scan_to_word_events.empty():
                events.append(app.scan_to_word_events.get())
            assert output.is_file(), events
            lines = json.loads(output.read_text(encoding="utf-8"))["0"]
            return " ".join(word for line in lines for word, _corners in line)[:300]

        def convert_scan():
            from docx import Document

            output = folder / "scan.docx"
            app.scan_to_word_events = queue.Queue()
            app.scan_to_word_cancel_requested.clear()
            app.run_scan_to_word_worker(scan_path, output, "el")
            events = []
            while not app.scan_to_word_events.empty():
                events.append(app.scan_to_word_events.get())
            assert output.is_file(), events
            words = " ".join(paragraph.text for paragraph in Document(str(output)).paragraphs)
            assert words.strip(), "The Word file has no text."
            return words[:300]

        check("drag and drop", lambda: str(app.TkdndVersion))
        for action in (open_document, edit_and_save, search, convert_to_word, word_automation,
                       list_printers, add_text_layer, fill_form, ocr_files):
            check(action.__name__.replace("_", " "), action)
        if scan_path:
            check("convert scan", convert_scan)
            check("read scan", read_scan)

    failed = any(result.startswith("FAILED") for result in results.values())
    Path(report_path).write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return 1 if failed else 0
