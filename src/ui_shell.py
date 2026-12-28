"""Window layout: header, start screen, document workspace and tool panel."""

import os
from pathlib import Path
import subprocess
import sys
import tkinter as tk
from tkinter import messagebox

import customtkinter as ctk
from tkinterdnd2 import DND_FILES

from ocr_runtime import ocr_command, open_ocr_setup
from ui_forms import FormFilling
from ui_icons import icon
from ui_keyboard import Keyboard
from ui_search import TextSearch
from ui_thumbnails import PageThumbnails
from ui_toolbar import EditToolbar, Tooltip


# Every colour is a (light, dark) pair, as CustomTkinter expects.
DESK = ("#E3E8EA", "#11181B")
BAR = ("#FFFFFF", "#1B2429")
INK = ("#17242B", "#E9EFF1")
MUTED = ("#4F626B", "#A3B4BB")
LINE = ("#C9D2D6", "#36444B")
SOFT = ("#F0F3F4", "#253036")
HOVER = ("#E1E7E9", "#303D44")
ACCENT = ("#0A6170", "#6CC7D5")
ACCENT_HOVER = ("#084F5C", "#86D3DF")
ON_ACCENT = ("#FFFFFF", "#0B2126")
TINT = ("#DCEDF0", "#1F3D44")
ERROR = ("#B42318", "#FF9B8F")

PANEL_WIDTH = 348
# Beyond this many pages, typing a range is quicker than hunting for a button.
MAX_PAGE_BUTTONS = 60
MAX_ROWS_WITHOUT_SCROLLING = 6

LANGUAGES = {"Greek": "el", "English": "en", "Chinese": "ch"}

FILE_SCREENS = {
    "merge": {
        "title": "Merge PDFs",
        "hint": "Files are joined from top to bottom.",
        "action": "Save as one PDF",
        "minimum": 2,
    },
    "images": {
        "title": "Images to PDF",
        "hint": "Each image becomes a page, from top to bottom.",
        "action": "Save as PDF",
        "minimum": 1,
    },
    "word": {
        "title": "Word to PDF",
        "hint": "Needs Microsoft Word or LibreOffice on this computer.",
        "action": "Save as PDF",
        "minimum": 1,
    },
}


def font(size=15, strong=False):
    return ctk.CTkFont(family="Segoe UI Semibold" if strong else "Segoe UI", size=size)


def shorten(text, limit):
    """Shorten a file name in the middle so its start and extension stay visible."""
    if len(text) <= limit:
        return text
    tail = limit // 3
    return f"{text[:limit - tail - 1]}\u2026{text[-tail:]}"


def format_page_ranges(page_numbers):
    """Turn {1, 3, 5, 6, 7} into "1, 3, 5-7"."""
    ranges = []
    for number in sorted(page_numbers):
        if ranges and number == ranges[-1][1] + 1:
            ranges[-1][1] = number
        else:
            ranges.append([number, number])
    return ", ".join(str(first) if first == last else f"{first}-{last}" for first, last in ranges)


def primary_button(parent, text, command, **options):
    settings = dict(
        height=50, corner_radius=6, font=font(16, True), fg_color=ACCENT,
        hover_color=ACCENT_HOVER, text_color=ON_ACCENT, text_color_disabled=MUTED,
    )
    return ctk.CTkButton(parent, text=text, command=command, **(settings | options))


def secondary_button(parent, text, command, **options):
    settings = dict(
        height=46, corner_radius=6, font=font(15, True), fg_color="transparent",
        hover_color=HOVER, text_color=INK, text_color_disabled=MUTED, border_width=1,
        border_color=MUTED,
    )
    return ctk.CTkButton(parent, text=text, command=command, **(settings | options))


def set_emphasis(button, primary):
    """Make an enabled button look like the main action or like an alternative."""
    button.configure(
        fg_color=ACCENT if primary else "transparent",
        hover_color=ACCENT_HOVER if primary else HOVER,
        text_color=ON_ACCENT if primary else INK,
        border_color=ACCENT if primary else MUTED,
    )


def plain_button(parent, text, command, **options):
    settings = dict(
        width=44, height=44, corner_radius=6, font=font(15), fg_color="transparent",
        hover_color=HOVER, text_color=INK, text_color_disabled=LINE,
    )
    return ctk.CTkButton(parent, text=text, command=command, **(settings | options))


def set_enabled(button, enabled):
    button.configure(
        state="normal" if enabled else "disabled", fg_color=ACCENT if enabled else LINE
    )


class ToolRow(ctk.CTkFrame):
    """A button with an icon, a name and a one-line explanation."""

    def __init__(self, parent, name, hint, icon_name, command, primary=False):
        self.normal = ACCENT if primary else SOFT
        self.hover = ACCENT_HOVER if primary else HOVER
        text_color = ON_ACCENT if primary else INK
        super().__init__(parent, corner_radius=8, fg_color=self.normal, cursor="hand2")
        self.command = command
        self.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            self, text="", image=icon(icon_name, 24, *text_color)
        ).grid(row=0, column=0, rowspan=2, padx=(16, 14), pady=14)
        ctk.CTkLabel(
            self, text=name, font=font(16, True), text_color=text_color, anchor="w", height=22
        ).grid(row=0, column=1, padx=(0, 12), pady=(12, 0), sticky="ew")
        ctk.CTkLabel(
            self, text=hint, font=font(14), text_color=text_color, anchor="w", height=20
        ).grid(row=1, column=1, padx=(0, 12), pady=(0, 12), sticky="ew")
        for widget in (self, *self.winfo_children()):
            widget.bind("<Enter>", lambda _event: self.configure(fg_color=self.hover))
            widget.bind("<Leave>", lambda _event: self.configure(fg_color=self.normal))
            widget.bind("<ButtonRelease-1>", lambda _event: self.command())
        self.keyboard_command = command


class WorkspaceUI(EditToolbar, FormFilling, PageThumbnails, TextSearch):
    """Interface half of the application; ``PDFEditorApp`` supplies the actions."""

    def _build_ui(self):
        self.screen = "start"
        self.file_kind = "merge"
        self.file_list = []
        self.panel_body = None
        self.panel_open = self.settings["side_panel"]  # What the user prefers while no task needs the panel.
        self.panel_visible = True
        self.rows_body = None
        self.saved_path = None
        self.ocr_language = tk.StringVar(self, value="Greek")
        self.ocr_enabled = tk.BooleanVar(self, value=False)
        self.ocr_curved = tk.BooleanVar(self, value=False)
        self.page_range = tk.StringVar(self)
        self.page_range.trace_add("write", self.on_page_range_changed)
        self.page_buttons = {}
        self.save_pages_button = None

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)
        self._build_header()
        ctk.CTkFrame(self, height=1, corner_radius=0, fg_color=LINE).grid(row=1, column=0, sticky="ew")
        self.build_toolbar(self, sys.modules[__name__])
        self._build_start_view()
        self._build_work_view()
        self.bind_editing()

        for widget in (self, self.drop_zone, self.preview_frame, self.preview_canvas):
            widget.drop_target_register(DND_FILES)
            widget.dnd_bind("<<Drop>>", self.on_file_drop)

        self.bind("<MouseWheel>", self.on_mouse_wheel)
        self.bind("<Control-plus>", lambda _event: self.zoom_in())
        self.bind("<Control-minus>", lambda _event: self.zoom_out())
        self.bind("<F3>", lambda _event: self.step_match(1))
        self.bind("<Shift-F3>", lambda _event: self.step_match(-1))
        self.bind("<F9>", lambda _event: self.toggle_thumbnails())
        self.bind("<F4>", lambda _event: self.toggle_panel())
        self.keyboard = Keyboard(self, INK)
        self.show_screen("start")

    def keyboard_areas(self):
        """Return the parts of the window that F6 moves between, in order."""
        return (
            self.header, self.toolbar, self.start_view, self.thumbs, self.preview_frame,
            self.files_view, self.panel,
        )

    # Header

    def _build_header(self):
        header = self.header = ctk.CTkFrame(self, corner_radius=0, fg_color=BAR)
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(2, weight=1)
        lead = ctk.CTkFrame(header, fg_color="transparent")
        lead.grid(row=0, column=0, padx=(12, 12), pady=8)
        self.home_button = plain_button(
            lead, "PDF Studio", self.go_start, image=icon("pdf", 24, *ACCENT),
            compound="left", font=font(16, True),
        )
        self.home_button.pack(side="left")
        # Packed in front of the name while a document is open.
        self.thumbs_button = plain_button(lead, "", self.toggle_thumbnails)

        self.file_label = ctk.CTkLabel(header, text="", font=font(15, True), text_color=INK)
        self.file_label.grid(row=0, column=1, padx=(8, 12))
        self.page_number_label = ctk.CTkLabel(
            header, text="", font=font(15), text_color=MUTED, anchor="w"
        )
        self.page_number_label.grid(row=0, column=2, sticky="w")

        self.zoom_controls = ctk.CTkFrame(header, fg_color="transparent")
        self.zoom_controls.grid(row=0, column=3)
        self.zoom_out_button = plain_button(
            self.zoom_controls, "", self.zoom_out, image=icon("zoom_out", 20, *INK)
        )
        self.zoom_out_button.grid(row=0, column=0)
        self.zoom_label = ctk.CTkLabel(
            self.zoom_controls, text="100%", width=54, font=font(15), text_color=INK
        )
        self.zoom_label.grid(row=0, column=1)
        self.zoom_in_button = plain_button(
            self.zoom_controls, "", self.zoom_in, image=icon("zoom_in", 20, *INK)
        )
        self.zoom_in_button.grid(row=0, column=2)
        self.zoom_reset_button = plain_button(self.zoom_controls, "Fit", self.reset_zoom)
        self.zoom_reset_button.grid(row=0, column=3, padx=(4, 0))
        search_button = plain_button(
            self.zoom_controls, "", self.open_search, image=icon("search", 20, *INK)
        )
        search_button.grid(row=0, column=4, padx=(4, 0))
        print_button = plain_button(
            self.zoom_controls, "", self.print_document, image=icon("print", 20, *INK)
        )
        print_button.grid(row=0, column=5, padx=(4, 0))

        theme_button = plain_button(
            header, "", self.toggle_theme, image=icon("appearance", 20, *INK)
        )
        theme_button.grid(row=0, column=4, padx=(4, 0))
        self.panel_button = plain_button(
            header, "", self.toggle_panel, image=icon("panel", 20, *INK)
        )
        self.panel_button.grid(row=0, column=5)
        ctk.CTkFrame(header, width=12, height=1, fg_color="transparent").grid(row=0, column=6)
        for button, hint in (
            (self.zoom_out_button, "Zoom out (Ctrl+-)"),
            (self.zoom_in_button, "Zoom in (Ctrl++)"),
            (self.zoom_reset_button, "Fit the whole page"),
            (search_button, "Search (Ctrl+F)"),
            (print_button, "Print (Ctrl+P)"),
            (theme_button, "Switch light or dark theme"),
            (self.panel_button, "Show or hide the side panel (F4)"),
            (self.thumbs_button, "Show or hide the page thumbnails (F9)"),
        ):
            Tooltip(button, hint)

    def toggle_theme(self):
        theme = "Light" if ctk.get_appearance_mode() == "Dark" else "Dark"
        ctk.set_appearance_mode(theme)
        self.settings.update(theme=theme)
        self.preview_canvas.configure(bg=self.themed(DESK))
        self.refresh_thumbnails(stale=True)
        self.draw_drop_zone()

    @staticmethod
    def themed(color):
        return color[1] if ctk.get_appearance_mode() == "Dark" else color[0]

    # Start screen

    def _build_start_view(self):
        self.start_view = ctk.CTkFrame(self, corner_radius=0, fg_color=DESK)
        self.start_view.grid_columnconfigure(0, weight=1)
        self.start_view.grid_rowconfigure((0, 2), weight=1)
        column = ctk.CTkFrame(self.start_view, fg_color="transparent")
        column.grid(row=1, column=0)

        self.drop_zone = ctk.CTkCanvas(column, width=760, height=350, highlightthickness=0, bd=0)
        self.drop_zone.pack()
        content = ctk.CTkFrame(self.drop_zone, fg_color=BAR, bg_color=BAR, corner_radius=0)
        content.place(relx=0.5, rely=0.5, anchor="center")
        ctk.CTkLabel(
            content, text="Drop a file here", font=font(38, True), text_color=INK, height=48
        ).pack()
        ctk.CTkLabel(
            content, text="PDF, Word or images", font=font(17), text_color=MUTED
        ).pack(pady=(8, 26))
        primary_button(
            content, "Open file", self.choose_file, width=180, height=52, font=font(17, True)
        ).pack()
        ctk.CTkLabel(content, text="Ctrl+O", font=font(15), text_color=MUTED).pack(pady=(10, 0))
        self.drop_zone.bind("<Configure>", lambda _event: self.draw_drop_zone())

        shortcuts = ctk.CTkFrame(column, fg_color="transparent")
        shortcuts.pack(fill="x", pady=(28, 0))
        ctk.CTkLabel(
            shortcuts, text="Make a PDF from", font=font(15), text_color=MUTED
        ).pack(side="left")
        for text, kind, width in (
            ("Several PDFs", "merge", 136), ("Images", "images", 100), ("Word document", "word", 156)
        ):
            secondary_button(
                shortcuts, text, lambda kind=kind: self.choose_files_for(kind),
                width=width, fg_color=BAR, border_color=LINE,
            ).pack(side="right", padx=(10, 0))

        self.recent_view = ctk.CTkFrame(column, fg_color="transparent")

    def show_recent_files(self):
        for widget in self.recent_view.winfo_children():
            widget.destroy()
        recent = self.settings["recent"]
        self.drop_zone.configure(height=236 if recent else 350)
        if not recent:
            self.recent_view.pack_forget()
            return
        self.recent_view.pack(fill="x", pady=(20, 0))
        heading = ctk.CTkFrame(self.recent_view, fg_color="transparent")
        heading.pack(fill="x", pady=(0, 4))
        ctk.CTkLabel(heading, text="Recent files", font=font(15), text_color=MUTED).pack(side="left")
        plain_button(
            heading, "Clear list", self.clear_recent_files, width=0, height=30, font=font(14),
            text_color=ACCENT,
        ).pack(side="right")
        for path in recent:
            self.add_recent_row(Path(path))

    def add_recent_row(self, path):
        row = ctk.CTkFrame(self.recent_view, corner_radius=6, fg_color=BAR, cursor="hand2")
        row.pack(fill="x", pady=(0, 4))
        ctk.CTkLabel(
            row, text=shorten(path.name, 46), font=font(14, True), text_color=INK, height=32
        ).pack(side="left", padx=(14, 12), pady=1)
        ctk.CTkLabel(
            row, text=shorten(str(path.parent), 44), font=font(13), text_color=MUTED, height=32
        ).pack(side="right", padx=(0, 14), pady=1)
        for widget in (row, *row.winfo_children()):
            widget.bind("<Enter>", lambda _event: row.configure(fg_color=HOVER))
            widget.bind("<Leave>", lambda _event: row.configure(fg_color=BAR))
            widget.bind("<ButtonRelease-1>", lambda _event: self.open_recent_file(path))
        row.keyboard_command = lambda: self.open_recent_file(path)

    def open_recent_file(self, path):
        if path.is_file():
            self.open_paths([path])
            return
        messagebox.showinfo(
            "File not found", f"{path.name} was moved, renamed or deleted. It is now off the list."
        )
        self.settings.remove_recent(path)
        self.show_recent_files()

    def clear_recent_files(self):
        self.settings.update(recent=[])
        self.show_recent_files()

    def draw_drop_zone(self):
        zone = self.drop_zone
        width, height = zone.winfo_width(), zone.winfo_height()
        zone.configure(bg=self.themed(BAR))
        zone.delete("border")
        zone.create_rectangle(
            3, 3, width - 4, height - 4, outline=self.themed(MUTED), width=2, dash=(7, 5),
            tags=("border",),
        )

    # Workspace

    def _build_work_view(self):
        self.work_view = ctk.CTkFrame(self, corner_radius=0, fg_color=DESK)
        self.work_view.grid_columnconfigure(1, weight=1)
        self.work_view.grid_rowconfigure(0, weight=1)
        self.build_thumbnails(self.work_view, sys.modules[__name__])

        self.preview_frame = ctk.CTkFrame(self.work_view, corner_radius=0, fg_color=DESK)
        self.preview_frame.grid_columnconfigure(0, weight=1)
        self.preview_frame.grid_rowconfigure(0, weight=1)
        self.preview_frame.bind("<Configure>", self.schedule_preview_rerender)
        self.preview_canvas = tk.Canvas(
            self.preview_frame, bg=self.themed(DESK), bd=0, highlightthickness=0
        )
        self.preview_canvas.grid(row=0, column=0, sticky="nsew")
        self.preview_canvas.keyboard_stop = True
        self.page_scrollbar = ctk.CTkScrollbar(
            self.preview_frame, orientation="vertical", command=self.on_page_scroll, width=16,
            button_color=LINE, button_hover_color=MUTED,
        )
        self.page_scrollbar.grid(row=0, column=1, sticky="ns")
        self.preview_canvas.configure(yscrollcommand=self.on_canvas_scroll)

        self.build_forms()
        self.build_search(self.preview_frame, sys.modules[__name__])

        self.files_view = ctk.CTkFrame(self.work_view, corner_radius=0, fg_color=DESK)

        side = ctk.CTkFrame(self.work_view, corner_radius=0, fg_color=BAR, width=PANEL_WIDTH)
        side.grid(row=0, column=2, sticky="ns")
        side.pack_propagate(False)
        ctk.CTkFrame(side, width=1, corner_radius=0, fg_color=LINE).pack(side="left", fill="y")
        self.panel = side

    # Navigation

    def show_screen(self, name):
        """Show "start", "tools", "convert", "searchable", "copy", "pages", "files",
        "progress" or "saved"."""
        self.finish_text()
        if self.extract_mode and name != "copy":
            self.exit_extract_mode()
        if name != self.screen:
            # A task opens the panel; the tool list respects the user's choice.
            self.set_panel_visible(self.panel_open or name != "tools")
        self.screen = name
        if name == "start":
            self.panel_button.grid_remove()
        else:
            self.panel_button.grid()
        has_document = self.pdf_document is not None

        if name == "start":
            self.work_view.grid_forget()
            self.show_recent_files()
            self.start_view.grid(row=3, column=0, sticky="nsew")
        else:
            self.start_view.grid_forget()
            self.work_view.grid(row=3, column=0, sticky="nsew")
            showing_files = name == "files" or not has_document
            shown, hidden = (
                (self.files_view, self.preview_frame) if showing_files
                else (self.preview_frame, self.files_view)
            )
            hidden.grid_forget()
            shown.grid(row=0, column=1, sticky="nsew")
            self.start_panel()
            getattr(self, f"build_{name}_panel")()

        for widget in (self.file_label, self.page_number_label, self.zoom_controls):
            if has_document and name not in ("start", "files"):
                widget.grid()
            else:
                widget.grid_remove()
        if self.can_edit():
            self.toolbar.grid(row=2, column=0, sticky="ew")
        else:
            self.selected_item = None
            self.preview_canvas.delete("edit")
            self.toolbar.grid_remove()
        self.refresh_thumbnails()
        if not self.can_search():
            self.close_search()

    def set_panel_visible(self, visible):
        self.panel_visible = visible
        if visible:
            self.panel.grid()
        else:
            self.panel.grid_remove()
        self.panel_button.configure(
            image=icon("panel", 20, *(ACCENT if visible else INK)),
            fg_color=TINT if visible else "transparent",
        )

    def toggle_panel(self):
        if self.screen != "start":
            self.panel_open = not self.panel_visible
            self.settings.update(side_panel=self.panel_open)
            self.set_panel_visible(self.panel_open)

    def go_start(self):
        if self.block_while_converting() or not self.resolve_unsaved_changes():
            return
        self.close_pdf()
        self.show_screen("start")

    def go_back(self):
        if self.screen in ("start", "progress"):
            return
        if self.pdf_document is None:
            self.show_screen("start")
        elif self.screen != "tools":
            self.show_screen("tools")

    def discard(self, frame):
        """Hide a frame now and destroy it once its button animations are over."""
        if frame is not None:
            frame.pack_forget()
            self.after(400, frame.destroy)

    # Panel building blocks

    def start_panel(self):
        self.discard(self.panel_body)
        self.page_buttons = {}
        self.save_pages_button = None
        self.panel_body = ctk.CTkFrame(self.panel, fg_color="transparent")
        self.panel_body.pack(side="left", fill="both", expand=True, padx=(23, 24), pady=22)

    def panel_title(self, text, back=False):
        if back:
            plain_button(
                self.panel_body, "\u2190 Back", self.go_back, width=0, height=36,
                font=font(15, True), text_color=ACCENT,
            ).pack(anchor="w", padx=(0, 0), pady=(0, 8))
        ctk.CTkLabel(
            self.panel_body, text=text, font=font(22, True), text_color=INK, anchor="w"
        ).pack(fill="x", pady=(0, 14))

    def panel_text(self, text, color=MUTED, parent=None, pady=(0, 16)):
        label = ctk.CTkLabel(
            parent or self.panel_body, text=text, font=font(15), text_color=color,
            anchor="w", justify="left", wraplength=PANEL_WIDTH - 52,
        )
        label.pack(fill="x", pady=pady)
        return label

    # Panels

    def build_tools_panel(self):
        self.panel_title("What do you need?")
        for name, hint, icon_name, command in (
            ("Convert to Word", "Editable, scans included", "word", self.open_convert),
            ("Copy text", "Select it on the page", "copy", self.open_copy),
            ("Make searchable", "Read the text of scans", "scan", self.open_searchable),
            ("Extract pages", "Save some as a new PDF", "organize", self.open_pages),
            ("Merge", "Join with other PDFs", "merge", self.open_merge),
        ):
            ToolRow(
                self.panel_body, name, hint, icon_name, command, primary=name == "Convert to Word"
            ).pack(fill="x", pady=(0, 8))

    def open_convert(self):
        self.ocr_available = ocr_command() is not None
        self.has_scans = self.document_has_scans()
        self.ocr_enabled.set(self.ocr_available and self.has_scans)
        self.show_screen("convert")

    def build_convert_panel(self):
        self.panel_title("Convert to Word", back=True)
        body = self.panel_body
        check = dict(
            font=font(15), text_color=INK, fg_color=ACCENT, hover_color=ACCENT_HOVER,
            checkmark_color=ON_ACCENT, border_color=MUTED, border_width=2, corner_radius=4,
            checkbox_width=22, checkbox_height=22,
        )
        if self.ocr_available:
            ctk.CTkCheckBox(
                body, text="Read text from scanned pages", variable=self.ocr_enabled,
                command=self.update_ocr_options, **check,
            ).pack(anchor="w", pady=(0, 16))
        else:
            self.panel_text(
                "This PDF has scanned pages. Without OCR they become pictures in the Word file."
                if self.has_scans else "Reading scanned pages (OCR) is an optional extra."
            )
            secondary_button(body, "Set up OCR", open_ocr_setup).pack(fill="x", pady=(0, 10))

        self.ocr_options = ctk.CTkFrame(body, fg_color="transparent")
        self.language_choice(self.ocr_options)
        ctk.CTkCheckBox(
            self.ocr_options, text="Photographed or curved (slower)",
            variable=self.ocr_curved, **check,
        ).pack(anchor="w", pady=(14, 14))
        self.panel_text(
            "The first use may download the reading model.", parent=self.ocr_options
        )

        self.convert_button = primary_button(body, "Convert to Word", self.convert_document)
        self.convert_button.pack(fill="x")
        self.update_ocr_options()

    def language_choice(self, parent):
        ctk.CTkLabel(
            parent, text="Language", font=font(15, True), text_color=INK, anchor="w"
        ).pack(fill="x", pady=(0, 6))
        for language in LANGUAGES:
            ctk.CTkRadioButton(
                parent, text=language, value=language, variable=self.ocr_language,
                font=font(15), text_color=INK, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                border_color=MUTED, height=36,
            ).pack(anchor="w")

    def chosen_language(self):
        return LANGUAGES[self.ocr_language.get()]

    def update_ocr_options(self):
        if self.ocr_enabled.get():
            self.ocr_options.pack(fill="x", before=self.convert_button)
        else:
            self.ocr_options.pack_forget()

    def show_working(self, title, detail="This may take a moment.", cancel=None):
        """Show the progress panel. Without *cancel* the task blocks the window."""
        self.progress_content = (title, detail, cancel)
        self.show_screen("progress")
        self.update()

    def build_progress_panel(self):
        title, detail, cancel = self.progress_content
        self.panel_title(title)
        self.scan_progress = ctk.CTkProgressBar(
            self.panel_body, mode="indeterminate", height=10, corner_radius=5,
            progress_color=ACCENT, fg_color=LINE,
        )
        self.scan_progress.pack(fill="x", pady=(4, 12))
        self.scan_progress.start()
        self.progress_label = self.panel_text(detail, color=INK, pady=(0, 12))
        if cancel is not None:
            self.panel_text("You can keep reading while this runs.")
            self.cancel_scan_button = secondary_button(self.panel_body, "Cancel", cancel)
            self.cancel_scan_button.pack(fill="x")

    def show_saved(self, path):
        self.saved_path = Path(path)
        self.show_screen("saved")

    def build_saved_panel(self):
        badge = ctk.CTkFrame(
            self.panel_body, width=44, height=44, corner_radius=22, fg_color=ACCENT
        )
        badge.pack(anchor="w", pady=(0, 14))
        ctk.CTkLabel(
            badge, text="", image=icon("check", 26, *ON_ACCENT), width=26, height=26
        ).place(relx=0.5, rely=0.5, anchor="center")
        ctk.CTkLabel(
            self.panel_body, text="Saved", font=font(22, True), text_color=INK, anchor="w"
        ).pack(fill="x")
        self.panel_text(shorten(self.saved_path.name, 64), color=INK, pady=(4, 18))
        primary_button(self.panel_body, "Open file", self.open_saved_file).pack(fill="x", pady=(0, 10))
        secondary_button(self.panel_body, "Show in folder", self.show_saved_in_folder).pack(fill="x")
        plain_button(
            self.panel_body, "Do something else", self.go_back, font=font(15, True), text_color=ACCENT
        ).pack(fill="x", pady=(10, 0))

    def open_saved_file(self):
        try:
            os.startfile(self.saved_path)
        except OSError as exc:
            messagebox.showerror("Could not open the file", str(exc))

    def show_saved_in_folder(self):
        # Explorer needs the path quoted straight after the comma.
        subprocess.Popen(f'explorer /select,"{self.saved_path.resolve()}"')

    def open_copy(self):
        self.enter_extract_mode()
        self.show_screen("copy")

    def build_copy_panel(self):
        self.panel_title("Copy text", back=True)
        self.copy_hint = self.panel_text("Drag across the text you want on the page.")
        self.copied_text = ctk.CTkTextbox(
            self.panel_body, height=220, wrap="word", corner_radius=8, font=font(15),
            fg_color=SOFT, text_color=INK, scrollbar_button_color=LINE,
        )
        self.copied_text.pack(fill="x", pady=(0, 16))
        self.copied_text.bind("<Tab>", lambda event: self.keyboard.on_tab(event, 1))
        self.copy_button = primary_button(self.panel_body, "Copy", self.copy_extracted_text)
        self.copy_button.pack(fill="x", pady=(0, 10))
        self.save_text_button = secondary_button(
            self.panel_body, "Save as TXT", self.save_extracted_text
        )
        self.save_text_button.pack(fill="x")
        self.set_extracted_text("")

    def set_extracted_text(self, text):
        self.copied_text.delete("1.0", "end")
        self.copied_text.insert("1.0", text)
        self.copy_button.configure(text="Copy")
        set_enabled(self.copy_button, bool(text))
        self.save_text_button.configure(
            state="normal" if text else "disabled", border_color=MUTED if text else LINE
        )

    def open_pages(self):
        self.show_screen("pages")

    def build_pages_panel(self):
        total = self.pdf_document.page_count
        self.panel_title("Extract pages", back=True)
        self.panel_text(f"Pick from {total} page{'s' if total != 1 else ''} to save as a new PDF.")

        # The button and field are packed first so the page grid takes what is left.
        self.save_pages_button = primary_button(
            self.panel_body, "Pick a page", lambda: self.split_pdf_pages(self.page_range.get())
        )
        self.save_pages_button.pack(side="bottom", fill="x", pady=(14, 0))
        entry = ctk.CTkEntry(
            self.panel_body, textvariable=self.page_range, height=44, corner_radius=6,
            font=font(15), fg_color=BAR, text_color=INK, border_color=MUTED, border_width=1,
        )
        entry.pack(side="bottom", fill="x")
        entry.bind("<Return>", lambda _event: self.split_pdf_pages(self.page_range.get()))
        ctk.CTkLabel(
            self.panel_body, text="Or type them, like 1, 3, 5-8" if total <= MAX_PAGE_BUTTONS
            else "Type them, like 1, 3, 5-8",
            font=font(15, True), text_color=INK, anchor="w",
        ).pack(side="bottom", fill="x", pady=(14, 6))

        if total <= MAX_PAGE_BUTTONS:
            holder = (
                ctk.CTkFrame(self.panel_body, fg_color="transparent") if total <= 16
                else ctk.CTkScrollableFrame(
                    self.panel_body, fg_color="transparent", corner_radius=0,
                    scrollbar_button_color=LINE, scrollbar_button_hover_color=MUTED,
                )
            )
            holder.pack(fill="both", expand=True)
            holder.keyboard_group = True  # Tab stops here once; the arrow keys move inside.
            holder.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="page")
            for number in range(1, total + 1):
                button = ctk.CTkButton(
                    holder, text=str(number), width=10, height=54, corner_radius=4,
                    font=font(16, True), border_width=1,
                    command=lambda number=number: self.toggle_page(number),
                )
                button.grid(row=(number - 1) // 4, column=(number - 1) % 4, padx=4, pady=4, sticky="ew")
                self.page_buttons[number] = button
        # Pages selected in the thumbnails are the likely choice.
        self.page_range.set(format_page_ranges({page + 1 for page in self.thumb_picks}))

    def picked_pages(self):
        try:
            indices = self.parse_page_selection(self.page_range.get(), self.pdf_document.page_count)
        except ValueError:
            return set()
        return {index + 1 for index in indices}

    def toggle_page(self, number):
        self.page_range.set(format_page_ranges(self.picked_pages() ^ {number}))

    def on_page_range_changed(self, *_args):
        if self.save_pages_button is None or self.pdf_document is None:
            return
        picked = self.picked_pages()
        for number, button in self.page_buttons.items():
            chosen = number in picked
            button.configure(
                fg_color=ACCENT if chosen else BAR, text_color=ON_ACCENT if chosen else INK,
                hover_color=ACCENT_HOVER if chosen else HOVER,
                border_color=ACCENT if chosen else MUTED,
            )
        count = len(picked)
        self.save_pages_button.configure(
            text=f"Save {count} page{'s' if count != 1 else ''}" if count else "Pick a page"
        )
        set_enabled(self.save_pages_button, count > 0)

    # File lists: merge, images and Word

    def open_merge(self):
        if not self.resolve_unsaved_changes("Otherwise the merged PDF will not include them."):
            return
        self.show_files("merge", [self.pdf_path])

    def show_files(self, kind, paths):
        self.file_kind = kind
        self.file_list = [Path(path) for path in paths]
        self.show_screen("files")

    def build_files_panel(self):
        settings = FILE_SCREENS[self.file_kind]
        self.panel_title(settings["title"], back=True)
        self.panel_text(settings["hint"])
        self.save_files_button = primary_button(
            self.panel_body, settings["action"], self.save_file_list
        )
        self.save_files_button.pack(fill="x", pady=(0, 10))
        self.add_files_button = None
        if self.file_kind != "word":
            self.add_files_button = secondary_button(
                self.panel_body, "Add files", lambda: self.choose_files_for(self.file_kind, add=True)
            )
            self.add_files_button.pack(fill="x")
        self.build_file_rows()

    def build_file_rows(self):
        self.discard(self.rows_body)
        self.rows_body = ctk.CTkFrame(self.files_view, fg_color="transparent")
        self.rows_body.pack(fill="both", expand=True, padx=20, pady=24)
        if len(self.file_list) <= MAX_ROWS_WITHOUT_SCROLLING:
            rows = ctk.CTkFrame(self.rows_body, fg_color="transparent")
            rows.pack()
        else:
            rows = ctk.CTkScrollableFrame(
                self.rows_body, fg_color="transparent", corner_radius=0, width=580,
                scrollbar_button_color=LINE, scrollbar_button_hover_color=MUTED,
            )
            rows.pack(fill="y", expand=True)
        for index, path in enumerate(self.file_list):
            row = ctk.CTkFrame(rows, corner_radius=8, fg_color=BAR, border_width=1, border_color=LINE)
            row.pack(fill="x", pady=(0, 8), padx=(0, 8))
            row.grid_columnconfigure(1, weight=1, minsize=420)
            ctk.CTkLabel(
                row, text=str(index + 1), width=24, font=font(15), text_color=MUTED
            ).grid(row=0, column=0, padx=(14, 10), pady=10)
            ctk.CTkLabel(
                row, text=shorten(path.name, 56), font=font(15, True), text_color=INK, anchor="w"
            ).grid(row=0, column=1, sticky="ew")
            if self.file_kind != "word":
                plain_button(
                    row, "\u2191", lambda index=index: self.move_file_up(index), font=font(18),
                    state="normal" if index else "disabled",
                ).grid(row=0, column=2, pady=8)
                plain_button(
                    row, "\u00d7", lambda index=index: self.remove_file(index), font=font(20)
                ).grid(row=0, column=3, padx=(0, 10))
        enough = len(self.file_list) >= FILE_SCREENS[self.file_kind]["minimum"]
        set_enabled(self.save_files_button, enough)
        if self.add_files_button is not None:
            # Until there are enough files, adding them is the next step.
            set_emphasis(self.add_files_button, primary=not enough)

    def move_file_up(self, index):
        files = self.file_list
        files[index - 1], files[index] = files[index], files[index - 1]
        self.build_file_rows()

    def remove_file(self, index):
        del self.file_list[index]
        self.build_file_rows()

    def save_file_list(self):
        if self.file_kind == "merge":
            self.merge_pdf_files(self.file_list)
        elif self.file_kind == "images":
            self.convert_images_to_pdf(self.file_list)
        else:
            self.convert_word_file_to_pdf(self.file_list[0])
