"""Making scanned pages searchable: the screen, and starting and finishing the reading."""

import json
from pathlib import Path
import tempfile
import threading
from tkinter import messagebox

import text_layer
from ocr_runtime import LINES_WORKER, ocr_command, open_ocr_setup


class SearchableTool:
    """Expects the OCR process handling and the panels of ``PDFEditorApp``."""

    searchable_count = None  # Pages read by the last run, while its result is shown

    def pages_without_text(self):
        """Return the scanned pages that were not read yet."""
        return [
            index for index, page in enumerate(self.pdf_document)
            if self.page_is_scan(page) and not text_layer.has_text_layer(page)
        ]

    def open_searchable(self):
        self.searchable_count = None
        self.show_screen("searchable")

    def build_searchable_panel(self):
        style, body = self.style, self.panel_body
        self.panel_title("Make searchable", back=True)
        if self.searchable_count is not None:
            self.show_searchable_result()
            return
        pages = self.pages_without_text()
        if not pages:
            self.panel_text(
                "This PDF has no scanned pages without text, so you can already search it."
            )
            return
        count = "1 scanned page" if len(pages) == 1 else f"{len(pages)} scanned pages"
        self.panel_text(
            f"Reads the text of {count}, so you can search, select and copy it. "
            "The pages keep their look."
        )
        if ocr_command(LINES_WORKER) is None:
            self.panel_text("Reading scanned pages (OCR) is an optional extra.")
            style.secondary_button(body, "Set up OCR", open_ocr_setup).pack(fill="x")
            return
        self.language_choice(body)
        self.panel_text("The first use may download the reading model.", pady=(14, 14))
        style.primary_button(
            body, "Make searchable", lambda: self.start_reading(pages)
        ).pack(fill="x")

    def show_searchable_result(self):
        style, body = self.style, self.panel_body
        count = self.searchable_count
        if not count:
            self.panel_text("No text was found on the scanned pages. Nothing was changed.")
            return
        self.panel_text(
            ("1 page is" if count == 1 else f"{count} pages are")
            + " now searchable. Save the PDF to keep this. OCR can misread, so check "
            "important names and numbers."
        )
        style.primary_button(body, "Save", self.save_searchable).pack(fill="x", pady=(0, 10))
        style.secondary_button(body, "Search", self.open_search).pack(fill="x")

    def save_searchable(self):
        if self.save_pdf():
            self.show_screen("tools")

    def start_reading(self, pages):
        """Read a copy of the open document, so unsaved changes do not matter."""
        self.finish_text()
        folder = tempfile.TemporaryDirectory(prefix="pdf-studio-", ignore_cleanup_errors=True)
        source, output = Path(folder.name) / "pages.pdf", Path(folder.name) / "words.json"
        try:
            # Still protected when the document is.
            source.write_bytes(self.edits.snapshots[self.edits.position])
        except OSError as exc:
            folder.cleanup()
            messagebox.showerror("Make searchable", f"Could not prepare the pages.\n\n{exc}")
            return
        edits = self.edits
        arguments = (
            LINES_WORKER, source, output, self.chosen_language(),
            [",".join(map(str, pages))], edits.password,
        )

        def read():
            self.run_ocr_worker(*arguments)

        def finish(path):
            words = json.loads(Path(path).read_text(encoding="utf-8")) if path else None
            folder.cleanup()
            if words is not None and self.edits is edits:
                self.add_read_words(words)

        self.watch_ocr(
            "Make searchable", "Reading the pages", "searchable", finish,
            threading.Thread(target=read, daemon=True),
        )

    def add_read_words(self, words):
        found = {int(page): lines for page, lines in words.items() if lines}
        self.searchable_count = 0
        # Leaving the progress screen first makes the document editable again.
        self.show_screen("searchable")
        if not found:
            return
        succeeded, _result = self.apply_edit(None, self.edits.add_text_layer, found)
        self.searchable_count = len(found) if succeeded else None
        self.show_screen("searchable")
