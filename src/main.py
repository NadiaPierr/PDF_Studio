import ctypes
from io import BytesIO
import json
from pathlib import Path
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk
import fitz
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt
from pdf2docx import Converter
from PIL import Image, ImageDraw, ImageOps, ImageTk
from tkinterdnd2 import TkinterDnD
from pdf_edits import PdfEdits
from ocr_runtime import (
    WORKER, bundled_path, ocr_command, ocr_environment, without_private_libraries,
)
from settings import Settings
from ui_forms import FIELD_COLOR
from ui_password import ask_password
from ui_print import PrintTool
from ui_search import tint
from ui_searchable import SearchableTool
from ui_signature import SignatureTool
from ui_toolbar import MARKUP_NAMES, text_line_rects
from word_to_pdf import convert_word_to_pdf
from ui_shell import DESK, LANGUAGES, WorkspaceUI
from version import __version__


SELECTION_COLOR = (168, 205, 255)
PDF_SUFFIXES = {".pdf"}
WORD_SUFFIXES = {".doc", ".docx"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}
FILE_PATTERNS = {
    "merge": ("PDF files", "*.pdf"),
    "word": ("Word documents", "*.doc *.docx"),
    "images": ("Image files", "*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp"),
}


def page_pixel_size(page, scale):
    """Return the size ``render_page_image`` will give a page, without rendering it."""
    box = (page.rect * fitz.Matrix(scale, scale)).irect
    return max(box.width, 1), max(box.height, 1)


def pages_near_view(layouts, top, bottom, reach):
    """Return the pages within *reach* of the view, the nearest ones first."""
    found = []
    for layout in layouts:
        distance = max(top - layout["y"] - layout["height"], layout["y"] - bottom, 0)
        if distance <= reach:
            found.append((distance, layout["page_index"]))
    return [page_index for _distance, page_index in sorted(found)]


def on_screen(x, y, width):
    """Return whether a window's title bar would be reachable on the current screens."""
    try:
        metric = ctypes.windll.user32.GetSystemMetrics
        left, top, total_width, total_height = (metric(number) for number in (76, 77, 78, 79))
    except AttributeError:
        return False
    return (
        x + width > left + 120 and x < left + total_width - 120
        and top - 10 <= y < top + total_height - 80
    )


def confirm_unprotected(result):
    """Warn that a file made from a protected PDF opens without a password."""
    return messagebox.askokcancel(
        "Protection will be lost",
        f"The original PDF is protected with a password. {result} will not be, so anyone "
        "who has it can open it.\n\nContinue?",
        icon="warning",
    )


class PDFEditorApp(SearchableTool, SignatureTool, PrintTool, WorkspaceUI, ctk.CTk, TkinterDnD.DnDWrapper):
    def __init__(self, settings=None):
        super().__init__()
        self.TkdndVersion = TkinterDnD._require(self)

        self.title(f"PDF Studio {__version__}")
        self.set_window_icon(self)
        self.settings = settings or Settings()
        self.minsize(980, 640)
        self.restore_window()
        self.configure(fg_color=DESK)

        self.edits = None
        self.pdf_document = None
        self.pdf_path = None
        self.current_page_index = 0
        self.pinned_page = None
        self.preview_image = None
        self.preview_base_image = None
        self.preview_images = {}  # Rendered pages by index; the rest are blank sheets.
        self.preview_job = None
        self.page_layouts = []
        self.preview_scale = 1.0
        self.zoom = 1.0
        self.resize_job = None
        self.extract_mode = False
        self.selection_start = None
        self.selection_end = None
        self.selection_page_index = None
        self.selection_anchor_word_index = None
        self.selected_word_indices = []
        self.selection_picture = None
        self.drawn_selection = None  # (page index, word indices)
        self.word_cache = {}
        self.word_matrices = {}
        self.scan_to_word_events = None
        self.scan_to_word_process = None
        self.scan_to_word_process_lock = threading.Lock()
        self.scan_to_word_cancel_requested = threading.Event()
        self.scan_to_word_poll_job = None

        ctk.set_appearance_mode(self.settings["theme"])
        ctk.set_default_color_theme("blue")

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self.close_window)

    def open_maximized(self):
        try:
            self.state("zoomed")
        except Exception:
            self.attributes("-fullscreen", True)

    @staticmethod
    def set_window_icon(window):
        try:
            window.iconbitmap(str(bundled_path("app_icon.ico")))
        except tk.TclError:
            pass

    def restore_window(self):
        """Open where the window was last, if that place is still on a screen."""
        self.geometry("1240x780")
        if self.settings["window"]:
            width, height, x, y = self.settings["window"]
            place = f"{max(width, 980)}x{max(height, 640)}"
            if on_screen(x, y, width):
                place += f"+{x}+{y}"
            self.geometry(place)
        if self.settings["maximized"]:
            self.after(0, self.open_maximized)

    def remember_window(self):
        state = self.state()
        if state == "zoomed":
            self.settings.update(maximized=True)
        elif state == "normal":
            place = [int(part) for part in re.findall(r"-?\d+", self.geometry())]
            if len(place) == 4:
                self.settings.update(maximized=False, window=place)

    def close_window(self):
        if self.resolve_unsaved_changes():
            self.destroy()

    # Opening files

    def is_converting(self):
        return self.scan_to_word_poll_job is not None

    def block_while_converting(self):
        """Tell the user why another file cannot be opened yet."""
        if not self.is_converting():
            return False
        messagebox.showinfo(
            "Conversion running", "Wait for the conversion to finish, or cancel it first."
        )
        return True

    def on_file_drop(self, event):
        self.open_paths([Path(path) for path in self.tk.splitlist(event.data)])

    def choose_file(self):
        if self.block_while_converting():
            return
        patterns = " ".join(pattern for _name, pattern in FILE_PATTERNS.values())
        file_paths = filedialog.askopenfilenames(
            title="Open file",
            filetypes=[("PDF, Word or images", patterns), *FILE_PATTERNS.values()],
        )
        self.open_paths([Path(path) for path in file_paths])

    def choose_files_for(self, kind, add=False):
        options = {"title": "Select files", "filetypes": [FILE_PATTERNS[kind]]}
        if kind == "word":
            file_path = filedialog.askopenfilename(**options)
            file_paths = [file_path] if file_path else []
        else:
            file_paths = filedialog.askopenfilenames(**options)
        if file_paths:
            self.show_files(kind, [*(self.file_list if add else []), *file_paths])

    def open_paths(self, paths):
        """Send opened or dropped files to the screen that handles their type."""
        if not paths or self.block_while_converting():
            return

        suffixes = {path.suffix.lower() for path in paths}
        if suffixes <= PDF_SUFFIXES:
            kind = "merge"
        elif suffixes <= IMAGE_SUFFIXES:
            kind = "images"
        elif suffixes <= WORD_SUFFIXES and len(paths) == 1:
            kind = "word"
        else:
            messagebox.showwarning(
                "Unsupported files", "Open PDFs, images or one Word document, without mixing them."
            )
            return

        if self.screen == "files" and self.file_kind == kind and kind != "word":
            self.show_files(kind, [*self.file_list, *paths])
        elif not self.resolve_unsaved_changes():
            return
        elif kind == "merge" and len(paths) == 1:
            self.load_pdf(paths[0])
        else:
            self.show_files(kind, paths)

    def convert_word_file_to_pdf(self, source):
        output_path = filedialog.asksaveasfilename(
            title="Save PDF",
            defaultextension=".pdf",
            initialfile=f"{source.stem}.pdf",
            filetypes=[("PDF files", "*.pdf")],
        )
        if not output_path:
            return
        self.show_working("Converting to PDF")
        try:
            result = convert_word_to_pdf(source, output_path)
        except Exception as exc:
            messagebox.showerror("Conversion error", str(exc))
            self.show_screen("files")
            return
        self.load_pdf(result)
        self.show_saved(result)

    def load_pdf(self, file_path):
        try:
            data = Path(file_path).read_bytes()
            with fitz.open(stream=data, filetype="pdf") as document:
                password = self.find_password(document, Path(file_path))
            if password is None:
                return
            edits = PdfEdits(data, password)
        except Exception as exc:
            messagebox.showerror("Error", f"Could not open the PDF file.\n\n{exc}")
            return

        if edits.document.page_count == 0:
            edits.document.close()
            messagebox.showwarning("Empty PDF", "This PDF does not contain any pages.")
            return

        self.close_pdf()
        self.edits = edits
        self.pdf_document = edits.document
        self.pdf_path = Path(file_path)
        self.set_tool("select")
        self.show_screen("tools")
        # The page is fitted to the preview, so its final size must be known.
        self.update_idletasks()
        self.render_current_page()
        self.settings.add_recent(self.pdf_path)

    def find_password(self, document, path):
        """Return the password that opens a document, "" if none, or None if cancelled."""
        if not document.needs_pass:
            return ""
        if self.edits is not None and path == self.pdf_path:
            if document.authenticate(self.edits.password):
                return self.edits.password
        wrong = False
        while True:
            password = ask_password(self, path.name, wrong)
            if password is None or document.authenticate(password):
                return password
            wrong = True

    def close_pdf(self):
        self.finish_text(keep=False)
        self.selected_item = None
        self.edits = None
        if self.pdf_document is not None:
            self.pdf_document.close()
        self.pdf_document = None
        self.pdf_path = None
        self.current_page_index = 0
        self.pinned_page = None
        self.zoom = 1.0
        self.preview_base_image = None
        self.preview_images = {}
        self.page_layouts = []
        self.preview_canvas.delete("all")
        self.clear_thumbnails()
        self.forget_search()
        self.drawn_selection = None
        self.clear_text_selection_state()
        self.forget_words()

    # PDF to Word

    def document_has_scans(self):
        return any(self.page_is_scan(page) for page in self.pdf_document)

    @staticmethod
    def page_is_scan(page):
        """A scan is a page-sized picture with no text, or only an OCR text layer."""
        page_area = max(page.rect.get_area(), 1.0)
        has_page_image = any(
            (fitz.Rect(image["bbox"]) & page.rect).get_area() / page_area >= 0.5
            for image in page.get_image_info()
        )
        if not has_page_image:
            return False
        # Notes added in the application lie on the scan but do not make it readable.
        notes = "".join(
            note.info["content"] for note in page.annots(types=[fitz.PDF_ANNOT_FREE_TEXT])
        )
        characters = sum(map(str.isalnum, page.get_text("text"))) - sum(map(str.isalnum, notes))
        has_ocr_layer = any("glyphless" in str(font[3]).lower() for font in page.get_fonts())
        return characters < 40 or has_ocr_layer

    def convert_document(self):
        # The converters read the file on disk.
        if not self.resolve_unsaved_changes("Otherwise the Word file will not include them."):
            return
        if self.pdf_document.needs_pass and not confirm_unprotected("The Word file"):
            return
        output_path = filedialog.asksaveasfilename(
            title="Save Word file",
            defaultextension=".docx",
            initialfile=f"{self.pdf_path.stem}.docx",
            filetypes=[("Word document", "*.docx")],
        )
        if not output_path:
            return
        if self.ocr_enabled.get():
            self.start_scan_to_word(
                Path(output_path), self.chosen_language(), self.ocr_curved.get()
            )
        else:
            self.convert_pdf_to_word(output_path)

    def convert_pdf_to_word(self, output_path):
        self.show_working(
            "Converting to Word", "The window may not respond until this is done."
        )

        converter = None
        try:
            converter = Converter(str(self.pdf_path), password=self.edits.password)
            converter.convert(
                output_path,
                start=0,
                end=None,
                **self.high_accuracy_conversion_settings(),
            )
            self.optimize_word_tables_for_cell_fit(output_path)
            self.optimize_word_symbols(output_path)
        except Exception as exc:
            messagebox.showerror("Conversion error", f"Could not convert the PDF file.\n\n{exc}")
            self.show_screen("convert")
            return
        finally:
            if converter is not None:
                converter.close()

        self.show_saved(output_path)

    def start_scan_to_word(self, output_path, language, curved_pages=False):
        def finish(path):
            if path:
                self.show_saved(path)

        self.watch_ocr(
            "Convert to Word", "Converting to Word", "convert", finish,
            threading.Thread(
                target=self.run_scan_to_word_worker,
                args=(self.pdf_path, output_path, language, curved_pages, self.edits.password),
                daemon=True,
            ),
        )

    def watch_ocr(self, name, title, screen, finish, worker):
        """Run an OCR thread and show its progress.

        *finish* gets the path of the result, or None after an error or Cancel, when
        *screen* is shown again.
        """
        self.ocr_task = name, screen, finish
        self.scan_to_word_events = queue.Queue()
        self.scan_to_word_cancel_requested.clear()
        worker.start()
        self.scan_to_word_poll_job = self.after(100, self.process_scan_to_word_events)
        self.show_working(title, "Getting ready...", cancel=self.cancel_scan_to_word)

    def run_scan_to_word_worker(
        self, pdf_path, output_path, language, curved_pages=False, password=""
    ):
        flags = ["--unwarp"] if curved_pages else []
        self.run_ocr_worker(WORKER, pdf_path, output_path, language, flags, password)

    def run_ocr_worker(self, script, pdf_path, output_path, language, extra, password):
        """Run an OCR script to its end, passing its progress on as events."""
        error_path = None
        status_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as error_file:
                error_path = Path(error_file.name)
            with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as status_file:
                status_path = Path(status_file.name)

            command = ocr_command(script)
            if command is None:
                raise RuntimeError("Reading scanned pages is not set up on this computer.")
            with without_private_libraries():
                process = subprocess.Popen(
                    [
                        *command,
                        str(pdf_path),
                        str(output_path),
                        language,
                        str(error_path),
                        str(status_path),
                        *extra,
                    ],
                    # Not an argument: command lines are visible to other programs.
                    env=ocr_environment(PDF_STUDIO_PASSWORD=password),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=(
                        getattr(subprocess, "CREATE_NO_WINDOW", 0)
                        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                    ),
                )
            with self.scan_to_word_process_lock:
                self.scan_to_word_process = process
            status_offset = 0
            last_activity = time.monotonic()
            while process.poll() is None:
                try:
                    with status_path.open("r", encoding="utf-8") as status_file:
                        status_file.seek(status_offset)
                        status_lines = status_file.readlines()
                        status_offset = status_file.tell()
                except (OSError, UnicodeDecodeError):
                    status_lines = []

                for status_line in status_lines:
                    try:
                        event = json.loads(status_line)
                    except json.JSONDecodeError:
                        continue
                    if event.get("type") == "progress" and event.get("message"):
                        self.scan_to_word_events.put(("progress", event["message"]))
                        last_activity = time.monotonic()

                if self.scan_to_word_cancel_requested.is_set():
                    self.terminate_scan_to_word_process(process)
                    raise RuntimeError("The scanned PDF conversion was cancelled.")

                if time.monotonic() - last_activity > 15 * 60:
                    self.terminate_scan_to_word_process(process)
                    raise RuntimeError(
                        "The OCR worker stopped reporting progress for 15 minutes and was stopped. "
                        "Check that the OCR models and GPU are available, then try again."
                    )
                time.sleep(0.25)

            if self.scan_to_word_cancel_requested.is_set():
                raise RuntimeError("The scanned PDF conversion was cancelled.")
            if process.returncode != 0:
                error = self.read_scan_worker_error(error_path)
                raise RuntimeError(error or "The OCR worker stopped unexpectedly.")
            if not output_path.is_file() or output_path.stat().st_size == 0:
                raise RuntimeError("The OCR worker finished without a result.")
            self.scan_to_word_events.put(("complete", output_path))
        except Exception as exc:
            self.scan_to_word_events.put(("error", str(exc)))
        finally:
            with self.scan_to_word_process_lock:
                self.scan_to_word_process = None
            if error_path is not None:
                try:
                    error_path.unlink(missing_ok=True)
                except OSError:
                    pass
            if status_path is not None:
                try:
                    status_path.unlink(missing_ok=True)
                except OSError:
                    pass

    @staticmethod
    def read_scan_worker_error(error_path):
        try:
            error_data = json.loads(error_path.read_text(encoding="utf-8"))
            return error_data.get("message", "")
        except (OSError, json.JSONDecodeError):
            return ""

    @staticmethod
    def terminate_scan_to_word_process(process):
        if process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=False,
            )

    def cancel_scan_to_word(self):
        # The worker thread also checks this flag, in case the process is still starting.
        self.scan_to_word_cancel_requested.set()
        self.cancel_scan_button.configure(state="disabled", text="Cancelling...")
        self.update_idletasks()
        with self.scan_to_word_process_lock:
            process = self.scan_to_word_process
        if process is not None:
            self.terminate_scan_to_word_process(process)

    def process_scan_to_word_events(self):
        try:
            event_type, payload = self.scan_to_word_events.get_nowait()
        except queue.Empty:
            self.scan_to_word_poll_job = self.after(150, self.process_scan_to_word_events)
            return

        if event_type == "progress":
            self.progress_label.configure(text=self.friendly_progress(payload))
            self.update_scan_progress(payload)
            self.scan_to_word_poll_job = self.after(150, self.process_scan_to_word_events)
            return

        self.scan_to_word_poll_job = None
        name, screen, finish = self.ocr_task
        if event_type == "complete":
            finish(payload)
            return

        finish(None)
        if not self.scan_to_word_cancel_requested.is_set():
            messagebox.showerror(name, payload)
        self.show_screen(screen)

    @staticmethod
    def friendly_progress(status):
        match = re.search(r"page (\d+) of (\d+)", status)
        return f"Reading page {match[1]} of {match[2]}" if match else status

    def update_scan_progress(self, status):
        if status.startswith("Downloading "):
            try:
                percentage = float(status.rsplit(":", 1)[1].strip().removesuffix("%..."))
            except (ValueError, IndexError):
                return
            self.scan_progress.stop()
            self.scan_progress.configure(mode="determinate")
            self.scan_progress.set(max(0, min(percentage / 100, 1)))
        elif (
            status.startswith("Analyzing scanned page ")
            or status.startswith("Analyzing hybrid page ")
            or status.startswith("Extracting digital text from page ")
            or status.startswith("Analyzing page ")
        ):
            try:
                if status.startswith("Analyzing scanned page "):
                    page_status = status.removeprefix("Analyzing scanned page ")
                elif status.startswith("Analyzing hybrid page "):
                    page_status = status.removeprefix("Analyzing hybrid page ")
                elif status.startswith("Extracting digital text from page "):
                    page_status = status.removeprefix("Extracting digital text from page ")
                else:
                    page_status = status.removeprefix("Analyzing page ")
                current, total_with_detail = page_status.removesuffix("...").split(" of ")
                total = total_with_detail.split(" ", 1)[0]
                progress = (int(current) - 1) / max(int(total), 1)
            except (ValueError, AttributeError):
                return
            self.scan_progress.stop()
            self.scan_progress.configure(mode="determinate")
            self.scan_progress.set(max(0.05, progress))
        elif status == "Creating Word document...":
            self.scan_progress.stop()
            self.scan_progress.configure(mode="determinate")
            self.scan_progress.set(0.95)

    # Creating PDFs

    def merge_pdf_files(self, selected_paths):
        if len(selected_paths) < 2:
            messagebox.showwarning("Select more PDFs", "Select at least two PDF files to merge.")
            return

        initial_directory = selected_paths[0].parent
        output_path = filedialog.asksaveasfilename(
            title="Save merged PDF",
            defaultextension=".pdf",
            initialdir=initial_directory,
            initialfile="merged.pdf",
            filetypes=[("PDF files", "*.pdf"), ("All files", "*.*")],
        )

        if not output_path:
            return

        output_path = Path(output_path)
        if output_path.resolve() in {path.resolve() for path in selected_paths}:
            messagebox.showwarning(
                "Invalid output",
                "Save the merged PDF with a different name from the selected files.",
            )
            return

        self.show_working("Merging PDFs")

        merged_document = fitz.open()
        protected = False
        try:
            for selected_path in selected_paths:
                with fitz.open(str(selected_path)) as source_document:
                    if source_document.needs_pass:
                        if self.find_password(source_document, selected_path) is None:
                            self.show_screen("files")
                            return
                        protected = True
                    if source_document.page_count == 0:
                        continue

                    merged_document.insert_pdf(source_document)

            if merged_document.page_count == 0:
                messagebox.showwarning("Empty merge", "No pages were found in the selected PDFs.")
                self.show_screen("files")
                return

            if protected and not confirm_unprotected("The merged PDF"):
                self.show_screen("files")
                return

            merged_document.save(str(output_path), garbage=4, deflate=True)
        except Exception as exc:
            messagebox.showerror("Merge error", f"Could not merge the PDF files.\n\n{exc}")
            self.show_screen("files")
            return
        finally:
            merged_document.close()

        self.load_pdf(output_path)
        self.show_saved(output_path)

    def convert_images_to_pdf(self, selected_paths):
        output_path = filedialog.asksaveasfilename(
            title="Save PDF",
            defaultextension=".pdf",
            initialfile="images.pdf",
            filetypes=[("PDF files", "*.pdf"), ("All files", "*.*")],
        )

        if not output_path:
            return

        output_path = Path(output_path)
        self.show_working("Creating PDF")

        pdf_document = fitz.open()
        try:
            for image_path in selected_paths:
                image_bytes, width, height = self.prepare_image_for_pdf(image_path)
                page = pdf_document.new_page(width=width, height=height)
                page.insert_image(page.rect, stream=image_bytes)

            pdf_document.save(str(output_path), garbage=4, deflate=True)
        except Exception as exc:
            messagebox.showerror("Image conversion error", f"Could not create the PDF file.\n\n{exc}")
            self.show_screen("files")
            return
        finally:
            pdf_document.close()

        self.load_pdf(output_path)
        self.show_saved(output_path)

    def prepare_image_for_pdf(self, image_path):
        with Image.open(image_path) as image:
            image = ImageOps.exif_transpose(image)

            if image.width <= 0 or image.height <= 0:
                raise ValueError(f"Invalid image size: {image_path.name}")

            if image.mode in ("RGBA", "LA") or "transparency" in image.info:
                alpha = image.convert("RGBA").getchannel("A")
                background = Image.new("RGB", image.size, "white")
                background.paste(image.convert("RGBA"), mask=alpha)
                image = background
            elif image.mode != "RGB":
                image = image.convert("RGB")

            image_buffer = BytesIO()
            image.save(image_buffer, format="PNG")
            return image_buffer.getvalue(), image.width, image.height

    # Extracting pages

    def split_pdf_pages(self, page_selection):
        try:
            page_indices = self.parse_page_selection(page_selection, self.pdf_document.page_count)
        except ValueError as exc:
            messagebox.showwarning("Invalid pages", str(exc))
            return

        if self.pdf_document.needs_pass and not confirm_unprotected("The new PDF"):
            return

        initial_file = f"{self.pdf_path.stem}_pages.pdf"
        output_path = filedialog.asksaveasfilename(
            title="Save extracted pages",
            defaultextension=".pdf",
            initialfile=initial_file,
            filetypes=[("PDF files", "*.pdf"), ("All files", "*.*")],
        )

        if not output_path:
            return

        output_path = Path(output_path)
        if output_path.resolve() == self.pdf_path.resolve():
            messagebox.showwarning("Invalid output", "Save the extracted pages with a different name.")
            return

        self.show_working("Saving pages")

        split_document = fitz.open()
        try:
            for page_index in page_indices:
                split_document.insert_pdf(
                    self.pdf_document,
                    from_page=page_index,
                    to_page=page_index,
                )

            split_document.save(str(output_path), garbage=4, deflate=True)
        except Exception as exc:
            messagebox.showerror("Extract error", f"Could not save the pages.\n\n{exc}")
            self.show_screen("pages")
            return
        finally:
            split_document.close()

        self.show_saved(output_path)

    def parse_page_selection(self, page_selection, total_pages):
        page_selection = page_selection.strip()
        if not page_selection:
            raise ValueError("Enter at least one page or page range.")

        selected_pages = []
        seen_pages = set()

        for part in page_selection.split(","):
            part = part.strip()
            if not part:
                continue

            if "-" in part:
                range_parts = [value.strip() for value in part.split("-", 1)]
                if len(range_parts) != 2 or not all(value.isdigit() for value in range_parts):
                    raise ValueError("Use page numbers like 1, 3, 5-8.")

                start_page, end_page = (int(value) for value in range_parts)
                if start_page > end_page:
                    raise ValueError("Page ranges must go from smaller to larger page numbers.")

                page_numbers = range(start_page, end_page + 1)
            else:
                if not part.isdigit():
                    raise ValueError("Use page numbers like 1, 3, 5-8.")

                page_numbers = [int(part)]

            for page_number in page_numbers:
                if page_number < 1 or page_number > total_pages:
                    raise ValueError(f"Pages must be between 1 and {total_pages}.")

                page_index = page_number - 1
                if page_index not in seen_pages:
                    selected_pages.append(page_index)
                    seen_pages.add(page_index)

        if not selected_pages:
            raise ValueError("Enter at least one valid page.")

        return selected_pages

    # Copying text

    def enter_extract_mode(self):
        self.set_tool(None)
        self.extract_mode = True

    def exit_extract_mode(self):
        self.extract_mode = False
        self.set_tool("select")

    def selects_text(self):
        """Copying, the markup tools and dragging over text all select words."""
        return self.extract_mode or self.tool in MARKUP_NAMES or (
            self.drag is not None and self.drag["mode"] == "words"
        )

    def start_text_selection(self, event):
        if not self.selects_text() or self.pdf_document is None:
            return

        position = self.get_preview_image_position(event)
        if position is None:
            return

        self.clear_text_selection_state()
        self.selection_start = position
        self.selection_end = position
        self.selection_page_index = position[0]
        self.selection_anchor_word_index = self.find_word_index_at_position(position)
        self.selected_word_indices = []
        if self.selection_anchor_word_index is not None:
            self.selected_word_indices = [self.selection_anchor_word_index]

        self.draw_text_selection_overlay()

    def update_text_selection(self, event):
        if not self.selects_text() or self.selection_start is None:
            return

        position = self.get_preview_image_position(event, clamp=True)
        if position is None:
            return

        self.selection_end = position
        self.update_selected_words(position)
        self.draw_text_selection_overlay()

    def finish_text_selection(self, event):
        if not self.selects_text() or self.selection_start is None:
            return

        position = self.get_preview_image_position(event, clamp=True)
        if position is not None:
            self.selection_end = position
            self.update_selected_words(position)
            self.draw_text_selection_overlay()

        self.selection_picture = None
        if self.tool == "select":
            # The words stay selected, ready to be copied or marked.
            self.selection_start = None
            if not self.selected_word_indices:
                self.clear_text_selection_state()
            return

        if not self.selected_word_indices:
            if not self.get_current_page_words(self.selection_page_index):
                if self.extract_mode:
                    self.copy_hint.configure(
                        text="This page has no text to select. If it is a scan, use Convert to Word."
                    )
                else:
                    messagebox.showinfo(
                        "No text to mark", "This page has no text. Use the pen or a shape instead."
                    )
            self.clear_text_selection_state()
            return

        if not self.extract_mode:
            self.mark_selected_words()
            return

        try:
            extracted_text = self.extract_text_from_selected_words()
        except Exception as exc:
            messagebox.showerror("Extract error", f"Could not extract text.\n\n{exc}")
            return

        self.set_extracted_text(extracted_text)
        self.clear_text_selection_state(clear_overlay=False)

    def get_preview_image_position(self, event, clamp=False):
        if not self.page_layouts:
            return None

        canvas_x = self.preview_canvas.canvasx(event.x)
        canvas_y = self.preview_canvas.canvasy(event.y)
        layout = self.page_layout_at(canvas_x, canvas_y)

        if layout is None and clamp and self.selection_page_index is not None:
            layout = self.layout_for_page(self.selection_page_index)

        if layout is None:
            return None

        x = canvas_x - layout["x"]
        y = canvas_y - layout["y"]
        image_width = layout["width"]
        image_height = layout["height"]

        if clamp:
            x = max(0, min(x, image_width - 1))
            y = max(0, min(y, image_height - 1))
            return (layout["page_index"], x, y)

        if x < 0 or y < 0 or x >= image_width or y >= image_height:
            return None

        return (layout["page_index"], x, y)

    def normalized_selection_rect(self):
        if self.selection_start is None or self.selection_end is None:
            return None

        page0, x0, y0 = self.selection_start
        page1, x1, y1 = self.selection_end
        if page0 != page1:
            return None

        left, right = sorted((x0, x1))
        top, bottom = sorted((y0, y1))

        if right - left < 4 or bottom - top < 4:
            return None

        return (left, top, right, bottom)

    def update_selected_words(self, position):
        if self.selection_page_index is None or position[0] != self.selection_page_index:
            return

        words = self.get_current_page_words(self.selection_page_index)
        if not words:
            self.selected_word_indices = []
            return

        current_word_index = self.find_word_index_at_position(position)
        if self.selection_anchor_word_index is not None and current_word_index is not None:
            start = min(self.selection_anchor_word_index, current_word_index)
            end = max(self.selection_anchor_word_index, current_word_index)
            self.selected_word_indices = list(range(start, end + 1))
            return

        selection_rect = self.normalized_selection_rect()
        if selection_rect is None:
            self.selected_word_indices = []
            return

        selected_indices = []
        for index, word in enumerate(words):
            word_rect = self.image_rect_for_word(word, self.selection_page_index)
            if self.selection_overlaps_word(fitz.Rect(selection_rect), word_rect):
                selected_indices.append(index)

        self.selected_word_indices = selected_indices

    def draw_text_selection_overlay(self):
        """Tint the selected words in the page picture, so the text stays readable."""
        page_index = self.selection_page_index
        if page_index is None or not self.page_layouts:
            return
        drawn = (page_index, tuple(self.selected_word_indices))
        if drawn == self.drawn_selection:
            return
        if self.selection_picture is None:
            # Kept while dragging, so each step only repeats the tinting.
            self.selection_picture = self.page_picture(page_index)
        picture = self.selection_picture.copy()
        self.tint_selection(picture, page_index)
        self.put_page_picture(page_index, picture)
        self.drawn_selection = drawn

    def tint_selection(self, picture, page_index):
        if page_index != self.selection_page_index or not self.selected_word_indices:
            return
        words = self.get_current_page_words(page_index)
        chosen = [words[index] for index in self.selected_word_indices if index < len(words)]
        matrix = self.word_matrix(page_index)
        tint(
            picture, [(rect * matrix).normalize() for rect in text_line_rects(chosen)],
            1, SELECTION_COLOR,
        )

    def find_word_index_at_position(self, position):
        page_index = position[0]
        words = self.get_current_page_words(page_index)
        if not words:
            return None

        point = fitz.Point(position[1], position[2])
        matching_indices = []

        for index, word in enumerate(words):
            word_rect = self.image_rect_for_word(word, page_index)
            padded_rect = self.padded_word_rect(word_rect)
            if padded_rect.contains(point):
                matching_indices.append((index, self.distance_to_rect_center(point, word_rect)))

        if matching_indices:
            matching_indices.sort(key=lambda match: match[1])
            return matching_indices[0][0]

        nearest_word = self.find_nearest_word_on_same_line(point, words, page_index)
        if nearest_word is not None:
            return nearest_word

        return None

    def find_nearest_word_on_same_line(self, point, words, page_index):
        candidates = []

        for index, word in enumerate(words):
            word_rect = self.image_rect_for_word(word, page_index)
            line_padding = max(word_rect.height * 0.65, 6)
            line_rect = fitz.Rect(
                word_rect.x0,
                word_rect.y0 - line_padding,
                word_rect.x1,
                word_rect.y1 + line_padding,
            )

            if line_rect.y0 <= point.y <= line_rect.y1:
                horizontal_distance = self.horizontal_distance_to_rect(point, word_rect)
                if horizontal_distance <= max(word_rect.width * 0.55, 18):
                    candidates.append((index, horizontal_distance))

        if not candidates:
            return None

        candidates.sort(key=lambda candidate: candidate[1])
        return candidates[0][0]

    def padded_word_rect(self, word_rect, x_padding=None, y_padding=None):
        if x_padding is None:
            x_padding = max(word_rect.width * 0.12, 2)
        if y_padding is None:
            y_padding = max(word_rect.height * 0.35, 3)

        return fitz.Rect(
            word_rect.x0 - x_padding,
            word_rect.y0 - y_padding,
            word_rect.x1 + x_padding,
            word_rect.y1 + y_padding,
        )

    def distance_to_rect_center(self, point, rect):
        center_x = (rect.x0 + rect.x1) / 2
        center_y = (rect.y0 + rect.y1) / 2
        return abs(point.x - center_x) + abs(point.y - center_y)

    def horizontal_distance_to_rect(self, point, rect):
        if rect.x0 <= point.x <= rect.x1:
            return 0

        return min(abs(point.x - rect.x0), abs(point.x - rect.x1))

    def selection_overlaps_word(self, selection_rect, word_rect):
        padded_rect = self.padded_word_rect(word_rect, x_padding=1.5, y_padding=2.5)
        intersection = selection_rect & padded_rect
        if intersection.is_empty:
            return False

        vertical_overlap = intersection.height / max(padded_rect.height, 1)
        horizontal_overlap = intersection.width / max(padded_rect.width, 1)
        return vertical_overlap >= 0.35 and horizontal_overlap >= 0.08

    def get_current_page_words(self, page_index=None):
        if self.pdf_document is None:
            return []

        if page_index is None:
            page_index = self.current_page_index

        if page_index not in self.word_cache:
            words = self.pdf_document.load_page(page_index).get_text("words")
            self.word_cache[page_index] = sorted(
                words, key=lambda word: (word[5], word[6], word[7])
            )
        return self.word_cache[page_index]

    def forget_words(self, page_index=None):
        """Drop what is remembered about a page that changed, or about all of them."""
        if page_index is None:
            self.word_cache = {}
            self.word_matrices = {}
        else:
            self.word_cache.pop(page_index, None)
            self.word_matrices.pop(page_index, None)

    def word_matrix(self, page_index):
        """Return the matrix from word positions to pixels of the page picture."""
        if page_index not in self.word_matrices:
            layout = self.page_layouts[page_index]
            page = self.pdf_document.load_page(page_index)
            # Word positions ignore the page rotation, but the preview shows it.
            self.word_matrices[page_index] = page.rotation_matrix * fitz.Matrix(
                layout["width"] / page.rect.width, layout["height"] / page.rect.height
            )
        return self.word_matrices[page_index]

    def image_rect_for_word(self, word, page_index=None):
        if page_index is None:
            page_index = self.current_page_index
        if page_index >= len(self.page_layouts):
            return fitz.Rect()
        return (fitz.Rect(word[:4]) * self.word_matrix(page_index)).normalize()

    def extract_text_from_selected_words(self):
        if self.selection_page_index is None:
            return ""

        words = self.get_current_page_words(self.selection_page_index)
        selected_words = [words[index] for index in self.selected_word_indices]
        selected_words.sort(key=lambda word: (word[5], word[6], word[7]))

        lines = []
        current_line_key = None
        current_line_words = []

        for word in selected_words:
            line_key = (word[5], word[6])
            if current_line_key is not None and line_key != current_line_key:
                lines.append(" ".join(current_line_words))
                current_line_words = []

            current_line_key = line_key
            current_line_words.append(word[4])

        if current_line_words:
            lines.append(" ".join(current_line_words))

        return "\n".join(lines).strip()

    def extract_text_from_selection(self, selection_rect):
        page = self.pdf_document.load_page(self.current_page_index)
        image_width, image_height = self.preview_base_image.size
        scale_x = image_width / page.rect.width
        scale_y = image_height / page.rect.height
        left, top, right, bottom = selection_rect
        page_rect = fitz.Rect(
            left / scale_x,
            top / scale_y,
            right / scale_x,
            bottom / scale_y,
        )

        text = page.get_textbox(page_rect).strip()
        if text:
            return text

        return self.extract_words_from_rect(page, page_rect)

    def extract_words_from_rect(self, page, page_rect):
        words = page.get_text("words")
        selected_words = [
            word
            for word in words
            if fitz.Rect(word[:4]).intersects(page_rect)
        ]
        selected_words.sort(key=lambda word: (word[5], word[6], word[7]))

        lines = []
        current_line_key = None
        current_line_words = []

        for word in selected_words:
            line_key = (word[5], word[6])
            if current_line_key is not None and line_key != current_line_key:
                lines.append(" ".join(current_line_words))
                current_line_words = []

            current_line_key = line_key
            current_line_words.append(word[4])

        if current_line_words:
            lines.append(" ".join(current_line_words))

        return "\n".join(lines).strip()

    def clear_text_selection_state(self, clear_overlay=True):
        self.selection_start = None
        self.selection_end = None
        self.selection_page_index = None
        self.selection_anchor_word_index = None
        self.selected_word_indices = []

        self.selection_picture = None
        if clear_overlay and self.drawn_selection is not None:
            page_index = self.drawn_selection[0]
            self.drawn_selection = None
            self.preview_images.pop(page_index, None)
            self.draw_visible_pages()

    def select_words(self, page_index, indices):
        self.clear_text_selection_state()
        self.selection_page_index = page_index
        self.selected_word_indices = indices
        self.draw_text_selection_overlay()
        self.selection_picture = None

    def copy_selected_words(self):
        """Put the text selected on the page on the clipboard."""
        if self.selected_word_indices:
            self.clipboard_clear()
            self.clipboard_append(self.extract_text_from_selected_words())

    def copy_extracted_text(self):
        self.clipboard_clear()
        self.clipboard_append(self.copied_text.get("1.0", "end-1c"))
        self.copy_button.configure(text="Copied")

    def save_extracted_text(self):
        text = self.copied_text.get("1.0", "end-1c")
        if not text:
            messagebox.showinfo("No text yet", "Drag across text on the page first.")
            return
        output_path = filedialog.asksaveasfilename(
            title="Save extracted text",
            defaultextension=".txt",
            initialfile=f"{self.pdf_path.stem}.txt",
            filetypes=[("Text file", "*.txt"), ("All files", "*.*")],
        )
        if not output_path:
            return

        try:
            Path(output_path).write_text(text, encoding="utf-8")
        except OSError as exc:
            messagebox.showerror("Could not save the text", str(exc))
            return
        self.show_saved(output_path)

    def high_accuracy_conversion_settings(self):
        return {
            "ignore_page_error": True,
            "multi_processing": False,
            "parse_lattice_table": True,
            "parse_stream_table": True,
            "extract_stream_table": False,
            "min_section_height": 20.0,
            "connected_border_tolerance": 1.2,
            "min_border_clearance": 1.0,
            "max_border_width": 8.0,
            "shape_min_dimension": 1.0,
            "min_svg_gap_dx": 8.0,
            "min_svg_gap_dy": 1.5,
            "min_svg_w": 1.0,
            "min_svg_h": 1.0,
            "list_not_table": True,
            "line_overlap_threshold": 0.9,
            "line_break_width_ratio": 0.5,
            "line_break_free_space_ratio": 0.1,
            "line_separate_threshold": 5.0,
            "new_paragraph_free_space_ratio": 0.82,
            "max_line_spacing_ratio": 1.35,
            "lines_left_aligned_threshold": 1.2,
            "lines_right_aligned_threshold": 1.2,
            "lines_center_aligned_threshold": 2.0,
            "float_image_ignorable_gap": 1.0,
            "clip_image_res_ratio": 6.0,
            "delete_end_line_hyphen": True,
        }

    def optimize_word_tables_for_cell_fit(self, docx_path):
        document = Document(docx_path)

        for table in self.iter_all_tables(document):
            table.autofit = False
            table.allow_autofit = False
            self.set_table_layout(table, "fixed")
            self.set_table_cell_spacing(table, 0)

            for row in table.rows:
                for cell in row.cells:
                    self.set_cell_margins(cell, top=24, start=36, bottom=24, end=36)

                    for paragraph in cell.paragraphs:
                        paragraph.paragraph_format.space_before = Pt(0)
                        paragraph.paragraph_format.space_after = Pt(0)

        self.remove_trailing_empty_paragraphs(document)
        document.save(docx_path)

    def iter_all_tables(self, parent):
        for table in parent.tables:
            yield table

            for row in table.rows:
                for cell in row.cells:
                    yield from self.iter_all_tables(cell)

    def set_table_layout(self, table, layout_type):
        table_properties = table._tbl.tblPr
        table_layout = table_properties.first_child_found_in("w:tblLayout")

        if table_layout is None:
            table_layout = OxmlElement("w:tblLayout")
            table_properties.append(table_layout)

        table_layout.set(qn("w:type"), layout_type)

    def set_table_cell_spacing(self, table, spacing):
        table_properties = table._tbl.tblPr
        cell_spacing = table_properties.first_child_found_in("w:tblCellSpacing")

        if cell_spacing is None:
            cell_spacing = OxmlElement("w:tblCellSpacing")
            table_properties.append(cell_spacing)

        cell_spacing.set(qn("w:w"), str(spacing))
        cell_spacing.set(qn("w:type"), "dxa")

    def set_cell_margins(self, cell, top=0, start=0, bottom=0, end=0):
        table_cell_properties = cell._tc.get_or_add_tcPr()
        table_cell_margins = table_cell_properties.first_child_found_in("w:tcMar")

        if table_cell_margins is None:
            table_cell_margins = OxmlElement("w:tcMar")
            table_cell_properties.append(table_cell_margins)

        for margin_name, margin_value in {
            "top": top,
            "start": start,
            "bottom": bottom,
            "end": end,
        }.items():
            margin_element = table_cell_margins.find(qn(f"w:{margin_name}"))
            if margin_element is None:
                margin_element = OxmlElement(f"w:{margin_name}")
                table_cell_margins.append(margin_element)

            margin_element.set(qn("w:w"), str(margin_value))
            margin_element.set(qn("w:type"), "dxa")

    def remove_trailing_empty_paragraphs(self, document):
        body = document._body._element

        if not len(body):
            return

        last_element = body[-1]
        if last_element.tag == qn("w:p") and self.is_empty_paragraph_element(last_element):
            section_properties = self.get_paragraph_section_properties(last_element)
            if section_properties is not None:
                section_properties.getparent().remove(section_properties)
                body.remove(last_element)
                body.append(section_properties)

        while len(body):
            last_index = len(body) - 1
            if body[last_index].tag == qn("w:sectPr"):
                last_index -= 1

            if last_index < 0:
                break

            candidate = body[last_index]
            if candidate.tag != qn("w:p") or not self.is_empty_paragraph_element(candidate):
                break

            if self.get_paragraph_section_properties(candidate) is not None:
                break

            body.remove(candidate)

    def get_paragraph_section_properties(self, paragraph_element):
        paragraph_properties = paragraph_element.find(qn("w:pPr"))
        if paragraph_properties is None:
            return None

        return paragraph_properties.find(qn("w:sectPr"))

    def is_empty_paragraph_element(self, paragraph_element):
        text = "".join(node.text or "" for node in paragraph_element.iter(qn("w:t")))
        drawings = list(paragraph_element.iter(qn("w:drawing")))
        pictures = list(paragraph_element.iter(qn("w:pict")))

        return not text.strip() and not drawings and not pictures

    def optimize_word_symbols(self, docx_path):
        document = Document(docx_path)

        for paragraph in self.iter_all_paragraphs(document):
            paragraph_has_math = False

            for run in paragraph.runs:
                if not run.text or not self.contains_symbol(run.text):
                    continue

                font_name = self.symbol_font_for_text(run.text)
                if font_name == "Cambria Math":
                    paragraph_has_math = True

                run.font.name = font_name
                run_element = run._element
                run_properties = run_element.get_or_add_rPr()
                run_fonts = run_properties.rFonts

                if run_fonts is None:
                    run_fonts = OxmlElement("w:rFonts")
                    run_properties.append(run_fonts)

                run_fonts.set(qn("w:ascii"), font_name)
                run_fonts.set(qn("w:hAnsi"), font_name)
                run_fonts.set(qn("w:eastAsia"), font_name)
                run_fonts.set(qn("w:cs"), font_name)

            if paragraph_has_math:
                paragraph.paragraph_format.line_spacing = 1.25
                paragraph.paragraph_format.space_before = Pt(1)
                paragraph.paragraph_format.space_after = Pt(1)

        document.save(docx_path)

    def iter_all_paragraphs(self, parent):
        for paragraph in parent.paragraphs:
            yield paragraph

        for table in parent.tables:
            for row in table.rows:
                for cell in row.cells:
                    yield from self.iter_all_paragraphs(cell)

    def contains_symbol(self, text):
        return any(self.is_symbol_character(character) for character in text)

    def is_symbol_character(self, character):
        codepoint = ord(character)
        return (
            0x0370 <= codepoint <= 0x03FF
            or 0x2000 <= codepoint <= 0x206F
            or 0x2070 <= codepoint <= 0x209F
            or 0x20A0 <= codepoint <= 0x20CF
            or 0x2100 <= codepoint <= 0x214F
            or 0x2190 <= codepoint <= 0x21FF
            or 0x2200 <= codepoint <= 0x22FF
            or 0x2300 <= codepoint <= 0x23FF
            or 0x2460 <= codepoint <= 0x24FF
            or 0x2500 <= codepoint <= 0x25FF
            or 0x2600 <= codepoint <= 0x27BF
        )

    def symbol_font_for_text(self, text):
        if any(self.is_math_symbol(character) for character in text):
            return "Cambria Math"

        return "Segoe UI Symbol"

    def is_math_symbol(self, character):
        codepoint = ord(character)
        math_symbols = "\u00b1\u00d7\u00f7\u2264\u2265\u2260\u2248\u221a\u221e"
        math_symbols += "\u2211\u220f\u222b\u2202\u2206\u2207\u03c0"
        return (
            0x2070 <= codepoint <= 0x209F
            or 0x2100 <= codepoint <= 0x214F
            or 0x2200 <= codepoint <= 0x22FF
            or character in math_symbols
        )

    def render_current_page(self):
        self.finish_text()
        if self.pdf_document is None:
            return

        total_pages = self.pdf_document.page_count
        self.current_page_index = max(0, min(self.current_page_index, total_pages - 1))
        current_scroll = self.preview_canvas.yview()[0] if self.page_layouts else 0

        try:
            # Selected words stay selected; only positions in pixels become invalid.
            self.selection_start = None
            self.selection_end = None
            self.selection_picture = None
            self.render_document_pages()
            self.preview_canvas.yview_moveto(current_scroll)
            self.draw_visible_pages()
        except Exception as exc:
            self.preview_image = None
            self.preview_base_image = None
            self.preview_images = {}
            self.page_layouts = []
            self.preview_canvas.delete("all")
            self.preview_canvas.create_text(
                380,
                260,
                text=f"Could not load the PDF preview.\n{exc}",
                fill="#d92d20",
                font=("Arial", 14, "bold"),
                justify="center",
            )

        self.draw_current_match()
        self.draw_selected_item()
        self.update_current_page_from_scroll()
        self.update_zoom_controls()

    def refresh_page(self, page_index):
        """Redraw one page after an edit, without rendering the whole document."""
        layout = self.layout_for_page(page_index)
        size = page_pixel_size(self.pdf_document.load_page(page_index), self.preview_scale)
        if layout is None or size != (layout["width"], layout["height"]):
            self.render_current_page()
            return
        self.preview_images.pop(page_index, None)
        self.draw_visible_pages()

    # Only the pages near the view are rendered; scrolling fills in the others.

    def view_range(self):
        top = self.preview_canvas.canvasy(0)
        return top, top + self.preview_canvas.winfo_height()

    def draw_page(self, page_index):
        layout = self.page_layouts[page_index]
        try:
            picture = self.page_picture(page_index)
            self.tint_selection(picture, page_index)
        except Exception as exc:
            # One damaged page must not hide the rest of the document.
            self.preview_images[page_index] = None
            self.preview_canvas.create_text(
                layout["x"] + layout["width"] / 2, layout["y"] + layout["height"] / 2,
                text=f"Could not show this page.\n{exc}", fill="#d92d20", justify="center",
                width=max(layout["width"] - 20, 40),
            )
            return
        self.put_page_picture(page_index, picture)

    def page_picture(self, page_index):
        """Render a page with its form fields and search matches made visible."""
        page = self.pdf_document.load_page(page_index)
        picture = self.render_page_image(page, self.preview_scale)
        fields = [field["rect"] for field in self.form_fields(page_index)]
        tint(picture, fields, self.preview_scale, FIELD_COLOR)
        self.tint_matches(picture, page_index)
        return picture

    def put_page_picture(self, page_index, picture):
        photo_image = ImageTk.PhotoImage(picture)
        self.preview_canvas.itemconfigure(
            self.page_layouts[page_index]["image_item"], image=photo_image
        )
        self.preview_images[page_index] = photo_image

    def draw_visible_pages(self):
        """Render what is on screen now and leave the pages around it for later."""
        for page_index in pages_near_view(self.page_layouts, *self.view_range(), 0):
            if page_index not in self.preview_images:
                self.draw_page(page_index)
        self.queue_page_drawing()

    def queue_page_drawing(self):
        if self.preview_job is None and self.page_layouts:
            self.preview_job = self.after(5, self.draw_next_page)

    def draw_next_page(self):
        """Render one missing page at a time, so scrolling stays responsive."""
        self.preview_job = None
        if self.pdf_document is None or len(self.page_layouts) != self.pdf_document.page_count:
            return
        top, bottom = self.view_range()
        height = bottom - top
        for page_index in pages_near_view(self.page_layouts, top, bottom, height):
            if page_index not in self.preview_images:
                self.draw_page(page_index)
                self.queue_page_drawing()
                return
        # Everything near is ready: free the pictures of pages that are far away.
        keep = set(pages_near_view(self.page_layouts, top, bottom, 3 * height))
        for page_index in [index for index in self.preview_images if index not in keep]:
            if self.preview_images[page_index] is not None:
                self.preview_canvas.itemconfigure(
                    self.page_layouts[page_index]["image_item"], image=""
                )
                del self.preview_images[page_index]

    def render_document_pages(self):
        self.preview_canvas.delete("all")
        self.preview_images = {}
        self.page_layouts = []
        self.word_matrices = {}

        if self.pdf_document is None:
            return

        canvas_width = self.preview_canvas.winfo_width()
        if canvas_width <= 100:
            canvas_width = self.preview_frame.winfo_width()
        if canvas_width <= 100:
            canvas_width = 760

        # 100% shows a whole page with a margin around it.
        margin = 24
        canvas_height = self.preview_canvas.winfo_height()
        page_rects = [page.rect for page in self.pdf_document]
        max_page_width = max(rect.width for rect in page_rects)
        max_page_height = max(rect.height for rect in page_rects)
        self.preview_scale = min(
            max(canvas_width - 2 * margin, 240) / max_page_width,
            max(canvas_height - 2 * margin, 320) / max_page_height,
            2.0,
        ) * self.zoom

        y = margin
        max_rendered_width = 0
        page_gap = 14

        for page_index in range(self.pdf_document.page_count):
            page = self.pdf_document.load_page(page_index)
            width, height = page_pixel_size(page, self.preview_scale)
            x = max((canvas_width - width) // 2, 0)
            self.preview_canvas.create_rectangle(
                x, y, x + width - 1, y + height - 1, fill="white", outline="#c2cad6", width=1
            )
            image_item = self.preview_canvas.create_image(x, y, anchor="nw")
            self.page_layouts.append(
                {
                    "page_index": page_index,
                    "image_item": image_item,
                    "x": x,
                    "y": y,
                    "width": width,
                    "height": height,
                }
            )
            max_rendered_width = max(max_rendered_width, x + width)
            y += height + page_gap

        scroll_height = max(y - page_gap + margin, self.preview_canvas.winfo_height())
        self.preview_canvas.configure(scrollregion=(0, 0, max_rendered_width, scroll_height))

    def render_page_image(self, page, scale):
        pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        page_image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
        draw = ImageDraw.Draw(page_image)
        draw.rectangle(
            (0, 0, page_image.width - 1, page_image.height - 1),
            outline="#c2cad6",
            width=1,
        )
        return page_image

    def page_layout_at(self, canvas_x, canvas_y):
        for layout in self.page_layouts:
            if (
                layout["x"] <= canvas_x <= layout["x"] + layout["width"]
                and layout["y"] <= canvas_y <= layout["y"] + layout["height"]
            ):
                return layout

        return None

    def layout_for_page(self, page_index):
        for layout in self.page_layouts:
            if layout["page_index"] == page_index:
                return layout

        return None

    def render_browser_style_page(self, page):
        frame_width = self.preview_frame.winfo_width()
        frame_height = self.preview_frame.winfo_height()
        if frame_width <= 100:
            frame_width = 760
        if frame_height <= 100:
            frame_height = 920

        viewport_padding = 0
        shadow_size = 0
        available_width = max(frame_width - viewport_padding * 2 - shadow_size, 240)
        available_height = max(frame_height - viewport_padding * 2 - shadow_size, 320)
        scale = min(
            available_width / page.rect.width,
            available_height / page.rect.height,
            2.0,
        ) * self.zoom

        pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        page_image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)

        viewport_width = page_image.width
        viewport_height = page_image.height
        viewport = Image.new("RGB", (viewport_width, viewport_height), "white")

        page_x = 0
        page_y = 0
        draw = ImageDraw.Draw(viewport)
        viewport.paste(page_image, (page_x, page_y))
        draw.rectangle(
            (page_x, page_y, page_x + page_image.width - 1, page_y + page_image.height - 1),
            outline="#c2cad6",
            width=1,
        )
        return viewport

    def schedule_preview_rerender(self, _event=None):
        if self.pdf_document is None:
            return

        if self.resize_job is not None:
            self.after_cancel(self.resize_job)

        self.resize_job = self.after(180, self.rerender_after_resize)

    def rerender_after_resize(self):
        self.resize_job = None
        self.render_current_page()

    def on_canvas_scroll(self, first, last):
        self.page_scrollbar.set(first, last)
        self.queue_page_drawing()
        self.update_current_page_from_scroll()

    def on_page_scroll(self, *args):
        if self.pdf_document is None or not self.page_layouts:
            return

        self.pinned_page = None
        self.preview_canvas.yview(*args)
        self.update_current_page_from_scroll()

    def on_mouse_wheel(self, event):
        if self.pdf_document is None or not str(event.widget).startswith(str(self.preview_frame)):
            return

        if event.state & 0x0004:
            if event.delta > 0:
                self.zoom_in()
            else:
                self.zoom_out()
            return

        scroll_steps = -6 if event.delta > 0 else 6
        if event.state & 0x0001:  # Shift: sideways, for pages wider than the window.
            self.preview_canvas.xview_scroll(scroll_steps, "units")
            return "break"

        self.pinned_page = None
        self.preview_canvas.yview_scroll(scroll_steps, "units")
        self.update_current_page_from_scroll()
        return "break"

    def show_page(self, page_index):
        """Go to a page and keep it current, even if others are more central."""
        if not self.page_layouts:
            return
        self.pinned_page = max(0, min(page_index, len(self.page_layouts) - 1))
        self.go_to_page(self.pinned_page)

    def go_to_page(self, page_index):
        if self.pdf_document is None or not self.page_layouts:
            return

        total_pages = self.pdf_document.page_count
        page_index = max(0, min(page_index, total_pages - 1))
        layout = self.layout_for_page(page_index)
        if layout is None:
            return

        self.current_page_index = page_index
        total_height = float(self.preview_canvas.cget("scrollregion").split()[3])
        self.preview_canvas.yview_moveto((layout["y"] - 12) / total_height)
        self.update_current_page_from_scroll()

    def update_current_page_from_scroll(self):
        if self.pdf_document is None or not self.page_layouts:
            return

        viewport_top = self.preview_canvas.canvasy(0)
        viewport_middle = viewport_top + max(self.preview_canvas.winfo_height(), 1) / 2
        current_layout = min(
            self.page_layouts,
            key=lambda layout: abs((layout["y"] + layout["height"] / 2) - viewport_middle),
        )
        if self.pinned_page is not None and self.pinned_page < len(self.page_layouts):
            pinned = self.page_layouts[self.pinned_page]
            viewport_bottom = viewport_top + self.preview_canvas.winfo_height()
            if pinned["y"] < viewport_bottom and pinned["y"] + pinned["height"] > viewport_top:
                current_layout = pinned
        self.current_page_index = current_layout["page_index"]
        self.mark_current_thumbnail()
        self.show_page_number()

    def show_page_number(self):
        if self.pdf_document is None:
            return
        text = f"Page {self.current_page_index + 1} of {self.pdf_document.page_count}"
        if self.thumb_picks:
            text += f", {len(self.thumb_picks)} selected"
        self.page_number_label.configure(text=text)

    def zoom_in(self):
        self.set_zoom(self.zoom + 0.1)

    def zoom_out(self):
        self.set_zoom(self.zoom - 0.1)

    def reset_zoom(self):
        self.set_zoom(1.0)

    def set_zoom(self, zoom):
        if self.pdf_document is None:
            return

        self.zoom = max(0.5, min(2.5, zoom))
        self.render_current_page()

    def update_zoom_controls(self):
        self.zoom_label.configure(text=f"{round(self.zoom * 100)}%")

        self.zoom_out_button.configure(state="normal" if self.zoom > 0.5 else "disabled")
        self.zoom_in_button.configure(state="normal" if self.zoom < 2.5 else "disabled")
        self.zoom_reset_button.configure(state="normal")

    def destroy(self):
        self.remember_window()
        self.keyboard.hide()
        # Do not leave a GPU-backed OCR process running after the UI closes.
        self.scan_to_word_cancel_requested.set()
        with self.scan_to_word_process_lock:
            process = self.scan_to_word_process
        if process is not None:
            self.terminate_scan_to_word_process(process)
        if self.scan_to_word_poll_job is not None:
            try:
                self.after_cancel(self.scan_to_word_poll_job)
            except tk.TclError:
                pass
            self.scan_to_word_poll_job = None

        if self.resize_job is not None:
            self.after_cancel(self.resize_job)
            self.resize_job = None

        for job in (self.preview_job, self.thumb_job, self.search_job):
            if job is not None:
                self.after_cancel(job)
        self.preview_job = self.thumb_job = self.search_job = None

        if self.pdf_document is not None:
            self.pdf_document.close()
            self.pdf_document = None  # Closing still sends scroll events.

        super().destroy()


def main(arguments):
    try:
        # Groups the windows under the application's own icon on the taskbar.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PDFStudio.Desktop")
    except (AttributeError, OSError):
        pass
    if arguments[:1] == ["--self-test"]:
        import self_test

        app = PDFEditorApp(Settings(tempfile.mkdtemp() + "/settings.json"))
        app.update()
        status = self_test.run(app, *arguments[1:3])
        app.destroy()
        return status

    app = PDFEditorApp()
    # Files opened from Explorer arrive as arguments.
    paths = [Path(argument) for argument in arguments]
    if paths:
        app.after(200, lambda: app.open_paths(paths))
    app.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
