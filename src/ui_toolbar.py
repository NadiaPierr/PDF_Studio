"""Editing toolbar and the mouse and keyboard handling behind its tools."""

import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox
from types import SimpleNamespace

import customtkinter as ctk
import fitz

from pdf_edits import MARKUP_KINDS, RESIZABLE_KINDS, MOVABLE_KINDS
from ui_icons import icon


# (tool, icon, tooltip) for the tools that stay chosen while they are used.
POINTER_TOOLS = (
    ("select", "select", "Select text or items"),
    ("text", "text", "Add text"),
)
MARKUP_TOOLS = (
    ("highlight", "highlight", "Highlight text"),
    ("underline", "underline", "Underline text"),
    ("strikeout", "strikeout", "Strike out text"),
)
DRAWING_TOOLS = (
    ("pen", "pen", "Draw freely"),
    ("line", "line", "Line"),
    ("arrow", "arrow", "Arrow"),
    ("rectangle", "rectangle", "Rectangle"),
    ("ellipse", "ellipse", "Ellipse"),
)
MARKUP_NAMES = {name for name, _icon, _hint in MARKUP_TOOLS}
SHAPE_NAMES = {"line", "arrow", "rectangle", "ellipse"}

COLORS = {
    "Black": (0.0, 0.0, 0.0),
    "Red": (0.85, 0.12, 0.12),
    "Blue": (0.1, 0.35, 0.8),
    "Green": (0.1, 0.55, 0.25),
    "Yellow": (1.0, 0.85, 0.2),
}
SIZES = {
    "text": {"Small": 11, "Medium": 16, "Large": 24},
    "draw": {"Small": 1, "Medium": 2.5, "Large": 5},
}

# Shortcuts use key codes, so they also work while the Greek layout is active.
KEY_A, KEY_C, KEY_F, KEY_O = 65, 67, 70, 79
KEY_P, KEY_S, KEY_Y, KEY_Z = 80, 83, 89, 90
SHIFT, ALT = 0x0001, 0x20000

HANDLE = 5
DRAG_THRESHOLD = 4


def hex_color(color):
    return "#" + "".join(f"{round(part * 255):02x}" for part in color)


def faded(color, background):
    """Mix a colour into the background, for a control that is not available."""
    base = [int(background[at:at + 2], 16) / 255 for at in (1, 3, 5)]
    return hex_color([0.25 * part + 0.75 * other for part, other in zip(color, base)])


def color_name(color):
    """Return the palette name of a colour, or None when it is not in the palette."""
    for name, value in COLORS.items():
        if color and len(color) == 3 and all(abs(a - b) < 0.02 for a, b in zip(color, value)):
            return name
    return None


def text_line_rects(words):
    """Join the boxes of words on the same line into one box per line."""
    lines = {}
    for word in words:
        key = (word[5], word[6])
        lines[key] = lines.get(key, fitz.Rect()) | fitz.Rect(word[:4])
    return list(lines.values())


class Tooltip:
    """Name an icon-only button after the pointer rests on it."""

    def __init__(self, widget, text):
        self.widget, self.text = widget, text
        widget.keyboard_tip = self
        self.job = self.window = None
        widget.bind("<Enter>", self.schedule, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<ButtonPress-1>", self.hide, add="+")
        widget.bind("<Destroy>", self.hide, add="+")

    def schedule(self, _event=None):
        self.hide()
        self.job = self.widget.after(450, self.show)

    def show(self):
        self.job = None
        self.window = tk.Toplevel(self.widget)
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        tk.Label(
            self.window, text=self.text, bg="#17242B", fg="#FFFFFF", padx=8, pady=4,
            font=("Segoe UI", 10),
        ).pack()
        self.window.update_idletasks()
        x = self.widget.winfo_rootx() + self.widget.winfo_width() // 2
        x -= self.window.winfo_reqwidth() // 2
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        self.window.geometry(f"+{max(x, 0)}+{y}")

    def hide(self, _event=None):
        if self.job is not None:
            self.widget.after_cancel(self.job)
            self.job = None
        if self.window is not None:
            self.window.destroy()
            self.window = None


class EditToolbar:
    """Editing half of the window; expects the preview of ``PDFEditorApp``."""

    def build_toolbar(self, parent, style):
        """Create the toolbar. *style* is the ``ui_shell`` module with colours and buttons."""
        self.style = style
        self.tool = "select"
        self.selected_item = None  # (page index, xref)
        self.drag = None
        self.text_edit = None
        self.nudge = None
        self.tool_colors = {"text": "Black", "highlight": "Yellow", "draw": "Red"}
        self.tool_sizes = {"text": "Medium", "draw": "Medium"}
        self.tool_buttons = {}
        self.swatches = {}

        self.toolbar = ctk.CTkFrame(parent, corner_radius=0, fg_color=style.BAR)
        row = ctk.CTkFrame(self.toolbar, fg_color="transparent")
        row.pack(fill="x", padx=8, pady=5)
        ctk.CTkFrame(self.toolbar, height=1, corner_radius=0, fg_color=style.LINE).pack(fill="x")

        def button(icon_name, hint, command):
            widget = style.plain_button(
                row, "", command, width=32, height=36, corner_radius=5,
                image=icon(icon_name, 20, *style.INK),
            )
            widget.pack(side="left")
            Tooltip(widget, hint)
            return widget

        def separator():
            ctk.CTkFrame(row, width=1, height=24, corner_radius=0, fg_color=style.LINE).pack(
                side="left", padx=3
            )

        # Packed first, so saving stays visible in a narrow window.
        self.save_button = style.primary_button(
            row, "Save", self.save_pdf, width=60, height=36, font=style.font(14, True)
        )
        self.save_button.pack(side="right")
        Tooltip(self.save_button, "Save (Ctrl+S)")
        save_as = style.plain_button(
            row, "Save as", self.save_pdf_as, width=66, height=36, font=style.font(14, True)
        )
        save_as.pack(side="right", padx=(0, 4))
        Tooltip(save_as, "Save as a new file (Ctrl+Shift+S)")

        self.undo_button = button("undo", "Undo (Ctrl+Z)", self.undo_edit)
        self.redo_button = button("redo", "Redo (Ctrl+Y)", self.redo_edit)
        for group in (POINTER_TOOLS, MARKUP_TOOLS, DRAWING_TOOLS):
            separator()
            for name, icon_name, hint in group:
                self.tool_buttons[name] = button(
                    icon_name, hint, lambda name=name: self.choose_tool(name)
                )
            if group is POINTER_TOOLS:
                button("image", "Add picture", self.add_picture)
                self.signature_button = button(
                    "signature", "Add your signature", self.open_signature
                )
        separator()
        for name, color in COLORS.items():
            swatch = ctk.CTkButton(
                row, text="", width=22, height=22, corner_radius=11, border_width=3,
                fg_color=hex_color(color), hover_color=hex_color(color),
                command=lambda name=name: self.choose_color(name),
            )
            swatch.pack(side="left", padx=1)
            Tooltip(swatch, name)
            self.swatches[name] = swatch
        self.size_menu = ctk.CTkOptionMenu(
            row, values=list(SIZES["draw"]), command=self.choose_size, width=86, height=32,
            dynamic_resizing=False,
            corner_radius=6, font=style.font(13), dropdown_font=style.font(13),
            fg_color=style.SOFT, button_color=style.SOFT, button_hover_color=style.HOVER,
            text_color=style.INK, dropdown_fg_color=style.BAR, dropdown_text_color=style.INK,
            dropdown_hover_color=style.HOVER,
        )
        self.size_menu.pack(side="left", padx=(4, 0))
        Tooltip(self.size_menu, "Text size or line width")
        separator()
        self.delete_button = button("delete", "Delete selected item (Del)", self.delete_selected)
        separator()
        button("rotate", "Rotate the page or the selected pages", self.rotate_page)
        button("delete_page", "Delete the page or the selected pages", self.delete_page)

    def bind_editing(self):
        canvas = self.preview_canvas
        canvas.bind("<ButtonPress-1>", self.on_canvas_press)
        canvas.bind("<B1-Motion>", self.on_canvas_drag)
        canvas.bind("<ButtonRelease-1>", self.on_canvas_release)
        canvas.bind("<Double-Button-1>", self.on_canvas_double_click)
        canvas.bind("<Triple-Button-1>", self.on_canvas_triple_click)
        canvas.bind("<Button-3>", self.on_canvas_menu)
        canvas.bind("<Motion>", self.on_canvas_motion)
        for key, dx, dy in (("Left", -1, 0), ("Right", 1, 0), ("Up", 0, -1), ("Down", 0, 1)):
            canvas.bind(f"<{key}>", lambda _event, dx=dx, dy=dy: self.on_page_arrow(dx, dy, 5))
            canvas.bind(
                f"<Shift-{key}>", lambda _event, dx=dx, dy=dy: self.on_page_arrow(dx, dy, 1)
            )
        for key, step in (("<Prior>", -1), ("<Next>", 1)):
            canvas.bind(key, lambda _event, step=step: self.scroll_view(step, "pages"))
        canvas.bind("<Home>", lambda _event: self.scroll_view(0, "start"))
        canvas.bind("<End>", lambda _event: self.scroll_view(0, "end"))
        canvas.bind("<Return>", self.on_page_enter)
        canvas.bind("<Shift-Return>", lambda _event: self.select_next_item(-1))
        canvas.bind("<F2>", self.on_edit_text_key)
        self.bind("<Control-KeyPress>", self.on_shortcut)
        self.bind("<Delete>", self.on_delete_key)
        self.bind("<Escape>", self.on_escape)

    # State

    def can_edit(self):
        """The saved file is in use during a conversion, so editing waits for it."""
        return self.edits is not None and self.screen not in ("start", "files", "progress")

    def choose_tool(self, name):
        """Use a toolbar button: mark text that is already selected, or pick the tool."""
        if name in MARKUP_NAMES and self.tool == "select" and self.selected_word_indices:
            self.mark_selected_words(name)
        else:
            self.set_tool(name)

    def set_tool(self, name):
        """Choose a tool, or None while text is being copied."""
        self.finish_text()
        self.leave_fields()
        if name is not None and self.extract_mode:
            self.show_screen("tools")
        self.tool = name
        self.selected_item = None
        self.drag = None
        self.clear_text_selection_state()
        self.preview_canvas.delete("edit")
        if name is None or name == "text" or name in MARKUP_NAMES:
            cursor = "xterm"
        else:
            cursor = "" if name == "select" else "crosshair"
        self.preview_canvas.configure(cursor=cursor)
        self.update_toolbar()

    def style_group(self):
        """Return which remembered colour and size the current tool uses."""
        if self.tool == "text":
            return "text"
        return "highlight" if self.tool == "highlight" else "draw"

    def can_color(self):
        """Return whether a colour would apply to anything right now."""
        if self.text_edit is not None:
            return True
        if self.selected_item is not None:
            return self.edits.item(*self.selected_item)["kind"] != "Stamp"
        return self.tool not in (None, "select", "signature")

    def current_style(self):
        """Return the names of the colour and size in effect, and the size scale used."""
        if not self.can_color():
            return None, None, None
        if self.text_edit is not None:
            color, size, scale = self.text_edit["color"], self.text_edit["size"], "text"
        elif self.selected_item is not None:
            page_index, xref = self.selected_item
            color, size = self.edits.style_of(page_index, xref)
            kind = self.edits.item(page_index, xref)["kind"]
            scale = "text" if kind == "FreeText" else "draw"
            if kind in MARKUP_KINDS:
                scale = None
        else:
            group = self.style_group()
            scale = None if self.tool in MARKUP_NAMES else group
            return self.tool_colors[group], self.tool_sizes.get(group), scale
        size_name = next(
            (name for name, value in SIZES.get(scale, {}).items() if abs(value - size) < 0.1), None
        )
        return color_name(color), size_name, scale

    def update_toolbar(self):
        style = self.style
        for tools in (POINTER_TOOLS, MARKUP_TOOLS, DRAWING_TOOLS):
            for name, icon_name, _hint in tools:
                chosen = name == self.tool
                self.tool_buttons[name].configure(
                    fg_color=style.TINT if chosen else "transparent",
                    image=icon(icon_name, 20, *(style.ACCENT if chosen else style.INK)),
                )
        signing = self.tool == "signature"
        self.signature_button.configure(
            fg_color=style.TINT if signing else "transparent",
            image=icon("signature", 20, *(style.ACCENT if signing else style.INK)),
        )
        edits = self.edits
        for button, name, enabled in (
            (self.undo_button, "undo", edits is not None and edits.can_undo),
            (self.redo_button, "redo", edits is not None and edits.can_redo),
            (self.delete_button, "delete", self.selected_item is not None),
        ):
            button.configure(
                state="normal" if enabled else "disabled",
                image=icon(name, 20, *(style.INK if enabled else style.LINE)),
            )
        changed = edits is not None and (edits.has_changes or self.text_edit is not None)
        style.set_enabled(self.save_button, changed)
        if self.pdf_path is not None:
            name = style.shorten(self.pdf_path.name, 46)
            self.file_label.configure(text=f"{name} \u2022" if changed else name)

        color, size, scale = self.current_style()
        available = self.can_color()
        for name, swatch in self.swatches.items():
            fill = (
                hex_color(COLORS[name]) if available
                else tuple(faded(COLORS[name], background) for background in style.BAR)
            )
            # The thin outline keeps black and yellow visible on either theme.
            swatch.configure(
                state="normal" if available else "disabled", fg_color=fill, hover_color=fill,
                border_width=3 if name == color else 1,
                border_color=style.ACCENT if name == color
                else style.MUTED if available else style.LINE,
            )
        self.size_menu.configure(state="normal" if scale else "disabled")
        self.size_menu.set((size or "Custom") if scale else "Size")

    def choose_color(self, name):
        if not self.can_edit():
            return
        if self.text_edit is not None:
            self.text_edit["color"] = COLORS[name]
            self.text_edit["widget"].configure(fg=hex_color(COLORS[name]))
            self.tool_colors["text"] = name
        elif self.selected_item is not None:
            self.restyle_selected(color=COLORS[name])
        else:
            self.tool_colors[self.style_group()] = name
        self.update_toolbar()

    def choose_size(self, name):
        if not self.can_edit():
            return
        if self.text_edit is not None:
            self.text_edit["size"] = SIZES["text"][name]
            self.tool_sizes["text"] = name
            self.fit_text_editor()
        elif self.selected_item is not None:
            page_index, xref = self.selected_item
            is_text = self.edits.item(page_index, xref)["kind"] == "FreeText"
            self.restyle_selected(size=SIZES["text" if is_text else "draw"][name])
        elif self.style_group() in self.tool_sizes:
            self.tool_sizes[self.style_group()] = name
        self.update_toolbar()

    # Applying edits

    def apply_edit(self, page_index, action, *args, **options):
        """Run one edit, show the result and return (succeeded, result)."""
        try:
            result = action(*args, **options)
        except Exception as exc:
            messagebox.showerror("Edit error", f"Could not change the PDF.\n\n{exc}")
            self.selected_item = None
            self.show_edited_document(page_index)
            return False, None
        self.show_edited_document(page_index)
        return True, result

    def show_edited_document(self, page_index=None):
        """Redraw one page, or all of them when *page_index* is None."""
        pages_before = len(self.page_layouts)
        self.pdf_document = self.edits.document
        self.forget_words(page_index)
        if page_index is None or pages_before != self.pdf_document.page_count:
            self.pinned_page = None
        if page_index is None or pages_before != self.pdf_document.page_count:
            wanted = min(self.current_page_index, self.pdf_document.page_count - 1)
            self.render_current_page()
            if pages_before != self.pdf_document.page_count:
                self.go_to_page(wanted)
                if self.screen == "pages":
                    self.show_screen("pages")
            self.refresh_thumbnails(stale=True)
        else:
            self.refresh_page(page_index)
            self.redraw_thumbnail(page_index)
        self.clear_text_selection_state()
        self.search_document_changed(page_index)
        self.draw_selected_item()
        self.draw_field_focus()
        self.update_toolbar()

    def select_item(self, page_index, xref):
        self.selected_item = None if xref is None else (page_index, xref)
        self.draw_selected_item()
        self.update_toolbar()

    def restyle_selected(self, **changes):
        page_index, xref = self.selected_item
        succeeded, xref = self.apply_edit(
            page_index, self.edits.restyle, page_index, xref, **changes
        )
        if succeeded:
            self.select_item(page_index, xref)

    def delete_selected(self):
        if not self.can_edit() or self.selected_item is None:
            return
        page_index, xref = self.selected_item
        self.selected_item = None
        self.apply_edit(page_index, self.edits.delete, page_index, xref)

    def undo_edit(self):
        self.step_history("undo")

    def redo_edit(self):
        self.step_history("redo")

    def step_history(self, direction):
        if not self.can_edit():
            return
        self.finish_text()
        if not getattr(self.edits, f"can_{direction}"):
            return
        self.selected_item = None
        self.pick_pages(())
        page_index = getattr(self.edits, direction)()
        self.show_edited_document(page_index)
        if page_index is not None:
            self.scroll_to_page(page_index)

    def scroll_to_page(self, page_index):
        """Bring a page into view unless part of it is already visible."""
        layout = self.layout_for_page(page_index)
        top = self.preview_canvas.canvasy(0)
        bottom = top + self.preview_canvas.winfo_height()
        if layout["y"] >= bottom or layout["y"] + layout["height"] <= top:
            self.go_to_page(page_index)

    def rotate_page(self):
        """Turn the page being read, or the selected ones, to the right."""
        if self.can_edit():
            pages, reading = self.chosen_pages(), self.current_page_index
            self.finish_text()
            self.selected_item = None
            self.apply_edit(None, self.edits.rotate_pages, pages)
            self.show_page(reading)

    def delete_page(self):
        """Delete the page being read, or the selected ones."""
        if not self.can_edit():
            return
        pages = self.chosen_pages()
        self.finish_text()
        if len(pages) == self.pdf_document.page_count:
            messagebox.showinfo("No pages left", "A PDF needs at least one page.")
            return
        self.selected_item = None
        self.pick_pages(())
        self.apply_edit(None, self.edits.delete_pages, pages)

    def add_picture(self):
        if not self.can_edit():
            return
        self.set_tool("select")
        path = filedialog.askopenfilename(
            title="Add picture",
            filetypes=[("Image files", "*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp")],
        )
        if path:
            page_index = self.current_page_index
            succeeded, xref = self.apply_edit(
                page_index, self.edits.add_image, page_index, path
            )
            if succeeded:
                self.select_item(page_index, xref)

    # Saving

    def save_pdf(self):
        """Save over the opened file. Return whether everything is saved."""
        if self.edits is None:
            return False
        self.finish_text()
        return not self.edits.has_changes or self.write_pdf(self.pdf_path)

    def save_pdf_as(self):
        if not self.can_edit():
            return
        self.finish_text()
        path = filedialog.asksaveasfilename(
            title="Save PDF as",
            defaultextension=".pdf",
            initialdir=self.pdf_path.parent,
            initialfile=f"{self.pdf_path.stem}_edited.pdf",
            filetypes=[("PDF files", "*.pdf")],
        )
        if path:
            self.write_pdf(type(self.pdf_path)(path))

    def write_pdf(self, path):
        try:
            self.edits.save(path)
        except Exception as exc:
            messagebox.showerror(
                "Could not save",
                "The PDF was not saved. If it is open in another program, close it there "
                f"or use Save as.\n\n{exc}",
            )
            return False
        self.pdf_path = path
        self.settings.add_recent(path)
        self.update_toolbar()
        return True

    def resolve_unsaved_changes(self, consequence="Otherwise they are lost."):
        """Offer to save pending edits. Return False when the user cancels."""
        self.finish_text()
        if self.edits is None or not self.edits.has_changes:
            return True
        answer = messagebox.askyesnocancel(
            "Unsaved changes", f"Save your changes to {self.pdf_path.name}? {consequence}"
        )
        if answer is None:
            return False
        return self.save_pdf() if answer else True

    # Positions

    def view_scale(self, page_index):
        """Return the canvas pixels per page point."""
        layout = self.layout_for_page(page_index)
        return layout["width"] / self.pdf_document[page_index].rect.width

    def page_point(self, event, page_index=None):
        """Return (page index, x, y) under the pointer, or the nearest point of a given page."""
        x, y = self.preview_canvas.canvasx(event.x), self.preview_canvas.canvasy(event.y)
        if page_index is None:
            layout = self.page_layout_at(x, y)
            if layout is None:
                return None
        else:
            layout = self.layout_for_page(page_index)
        page_index = layout["page_index"]
        scale = self.view_scale(page_index)
        x = max(0, min(x - layout["x"], layout["width"]))
        y = max(0, min(y - layout["y"], layout["height"]))
        return page_index, x / scale, y / scale

    def canvas_box(self, page_index, rect):
        layout, scale = self.layout_for_page(page_index), self.view_scale(page_index)
        return (
            layout["x"] + rect[0] * scale, layout["y"] + rect[1] * scale,
            layout["x"] + rect[2] * scale, layout["y"] + rect[3] * scale,
        )

    def draw_selected_item(self, rect=None):
        """Outline the selected item, or the place it is being dragged to."""
        self.preview_canvas.delete("edit")
        if self.selected_item is None or not self.page_layouts:
            return
        page_index, xref = self.selected_item
        item = self.edits.item(page_index, xref)
        if item is None:
            self.selected_item = None
            return
        x0, y0, x1, y1 = self.canvas_box(page_index, rect or item["rect"])
        accent = self.style.ACCENT[0]
        self.preview_canvas.create_rectangle(
            x0 - 2, y0 - 2, x1 + 2, y1 + 2, outline=accent, dash=(4, 3), tags=("edit",)
        )
        if item["kind"] in RESIZABLE_KINDS:
            self.preview_canvas.create_rectangle(
                x1 + 2 - HANDLE, y1 + 2 - HANDLE, x1 + 2 + HANDLE, y1 + 2 + HANDLE,
                fill="white", outline=accent, width=2, tags=("edit",),
            )

    # Mouse

    def on_canvas_press(self, event):
        self.preview_canvas.focus_set()
        self.finish_field()
        self.leave_fields()
        self.drag = None
        if self.extract_mode or (self.tool in MARKUP_NAMES and self.can_edit()):
            self.start_text_selection(event)
            return
        if not self.can_edit():
            return
        if self.text_edit is not None:
            # This click only finishes the text that was being typed.
            self.finish_text()
            return
        if self.tool == "select":
            self.press_select(event)
            return
        point = self.page_point(event)
        if point is None:
            return
        page_index, x, y = point
        if self.tool == "text":
            self.open_text_editor(page_index, (x, y))
        elif self.tool == "signature":
            self.place_signature(page_index, x, y)
        else:
            self.drag = {"mode": self.tool, "page": page_index, "start": (x, y),
                         "points": [(x, y)], "moved": False, "origin": (event.x, event.y)}

    def press_select(self, event):
        if self.selected_item is not None:
            page_index, xref = self.selected_item
            item = self.edits.item(page_index, xref)
            _x0, _y0, x1, y1 = self.canvas_box(page_index, item["rect"])
            reach = HANDLE + 4
            if (
                item["kind"] in RESIZABLE_KINDS
                and abs(self.preview_canvas.canvasx(event.x) - x1 - 2) <= reach
                and abs(self.preview_canvas.canvasy(event.y) - y1 - 2) <= reach
            ):
                self.drag = {"mode": "resize", "page": page_index, "item": item,
                             "moved": False, "origin": (event.x, event.y)}
                return
        point = self.page_point(event)
        item = self.edits.item_at(*point) if point is not None else None
        chosen = item is not None and self.selected_item == (point[0], item["xref"])
        self.clear_text_selection_state()
        field = self.field_at(point) if item is None else None
        if field is not None:
            self.select_item(None, None)
            self.use_field(point[0], field)
            return
        if point is not None and (
            item is None or item["kind"] in MARKUP_KINDS
            or (item["kind"] not in ("FreeText", "Stamp") and not chosen
                and self.word_at(event) is not None)
        ):
            # Dragging selects text; a click still selects the item lying on it.
            self.select_item(None, None)
            self.drag = {"mode": "words", "press": event, "page": point[0], "item": item,
                         "moved": False, "origin": (event.x, event.y)}
            return
        if item is None:
            self.select_item(None, None)
            return
        self.select_item(point[0], item["xref"])
        if item["kind"] in MOVABLE_KINDS:
            self.drag = {"mode": "move", "page": point[0], "item": item, "start": point[1:],
                         "moved": False, "origin": (event.x, event.y)}

    def on_canvas_drag(self, event):
        if self.extract_mode or self.tool in MARKUP_NAMES:
            self.update_text_selection(event)
            return
        drag = self.drag
        if drag is None:
            return
        if not drag["moved"]:
            distance = max(abs(event.x - drag["origin"][0]), abs(event.y - drag["origin"][1]))
            if distance < DRAG_THRESHOLD:
                return
            drag["moved"] = True
            if drag["mode"] == "words":
                self.start_text_selection(drag["press"])
        if drag["mode"] == "words":
            self.update_text_selection(event)
            return
        _page, x, y = self.page_point(event, drag["page"])
        if drag["mode"] in ("move", "resize"):
            drag["rect"] = self.dragged_rect(drag, x, y)
            self.draw_selected_item(drag["rect"])
        else:
            drag["end"] = (x, y)
            if drag["mode"] == "pen":
                drag["points"].append((x, y))
            self.draw_shape_preview(drag)

    @staticmethod
    def dragged_rect(drag, x, y):
        rect = drag["item"]["rect"]
        if drag["mode"] == "move":
            dx, dy = x - drag["start"][0], y - drag["start"][1]
            return rect + (dx, dy, dx, dy)
        width, height = max(x - rect.x0, 8), max(y - rect.y0, 8)
        if drag["item"]["kind"] == "Stamp":
            # Pictures keep their proportions.
            scale = max(width / rect.width, height / rect.height)
            width, height = rect.width * scale, rect.height * scale
        return fitz.Rect(rect.x0, rect.y0, rect.x0 + width, rect.y0 + height)

    def draw_shape_preview(self, drag):
        canvas, mode = self.preview_canvas, drag["mode"]
        color = hex_color(COLORS[self.tool_colors["draw"]])
        size = SIZES["draw"][self.tool_sizes["draw"]] * self.view_scale(drag["page"])
        canvas.delete("edit")
        if mode == "pen":
            points = [self.canvas_box(drag["page"], (*point, *point))[:2]
                      for point in drag["points"]]
            canvas.create_line(*points, fill=color, width=size, capstyle="round",
                               joinstyle="round", tags=("edit",))
            return
        box = self.canvas_box(drag["page"], (*drag["start"], *drag["end"]))
        if mode in ("line", "arrow"):
            head = {"arrow": "last", "arrowshape": (size * 4, size * 4, size * 2)}
            canvas.create_line(*box, fill=color, width=size, tags=("edit",),
                               **(head if mode == "arrow" else {}))
        else:
            create = canvas.create_rectangle if mode == "rectangle" else canvas.create_oval
            create(*box, outline=color, width=size, tags=("edit",))

    def on_canvas_release(self, event):
        if self.extract_mode or self.tool in MARKUP_NAMES:
            self.finish_text_selection(event)
            return
        if self.drag is not None and self.drag["mode"] == "words" and self.drag["moved"]:
            self.finish_text_selection(event)
            self.drag = None
            return
        drag, self.drag = self.drag, None
        if drag is not None and drag["mode"] == "words" and drag["item"] is not None:
            self.select_item(drag["page"], drag["item"]["xref"])
        if drag is None or not drag["moved"] or not self.can_edit():
            return
        page_index, mode = drag["page"], drag["mode"]
        if mode in ("move", "resize"):
            item, rect = drag["item"], drag["rect"]
            if mode == "move":
                shift = rect.tl - item["rect"].tl
                action, values = self.edits.move, (shift.x, shift.y)
            else:
                action, values = self.edits.resize, (rect,)
            succeeded, xref = self.apply_edit(
                page_index, action, page_index, item["xref"], *values
            )
            if succeeded:
                self.select_item(page_index, xref)
            return

        color = COLORS[self.tool_colors["draw"]]
        width = SIZES["draw"][self.tool_sizes["draw"]]
        self.preview_canvas.delete("edit")
        if mode == "pen":
            # The pen stays active, because drawings usually take several strokes.
            self.apply_edit(
                page_index, self.edits.add_drawing, page_index, drag["points"], color, width
            )
            return
        succeeded, xref = self.apply_edit(
            page_index, self.edits.add_shape, page_index, mode, drag["start"], drag["end"],
            color, width,
        )
        if succeeded:
            self.set_tool("select")
            self.select_item(page_index, xref)

    def on_canvas_double_click(self, event):
        """Edit a text box or select a word.

        Tk reports the second of two quick presses only here, so anything else, such as
        the next stroke of the pen, has to continue as a normal press.
        """
        if self.tool == "select" and self.can_edit() and self.text_edit is None:
            point = self.page_point(event)
            item = self.edits.item_at(*point) if point is not None else None
            if item is not None and item["kind"] == "FreeText":
                self.drag = None
                self.edit_text_item(point[0], item)
                return
        self.on_canvas_press(event)
        self.select_pressed_words(whole_line=False)

    def on_canvas_triple_click(self, event):
        self.on_canvas_press(event)
        self.select_pressed_words(whole_line=True)

    def select_pressed_words(self, whole_line):
        """Select the word or line under a press that could also start a text selection."""
        if self.drag is None or self.drag["mode"] != "words":
            return
        item = self.drag["item"]
        if item is not None and item["kind"] not in MARKUP_KINDS:
            return
        found = self.word_at(self.drag["press"])
        if found is None:
            return
        self.drag = None
        page_index, index = found
        words = self.get_current_page_words(page_index)
        line = words[index][5:7]
        self.select_words(page_index, [
            other for other, word in enumerate(words)
            if other == index or (whole_line and word[5:7] == line)
        ])

    def word_at(self, event):
        """Return (page index, word index) exactly under the pointer, or None."""
        point = self.page_point(event)
        if point is None:
            return None
        page_index = point[0]
        layout = self.page_layouts[page_index]
        position = fitz.Point(
            self.preview_canvas.canvasx(event.x) - layout["x"],
            self.preview_canvas.canvasy(event.y) - layout["y"],
        ) * ~self.word_matrix(page_index)
        for index, word in enumerate(self.get_current_page_words(page_index)):
            if word[0] <= position.x <= word[2] and word[1] <= position.y <= word[3]:
                return page_index, index
        return None

    def on_canvas_motion(self, event):
        """Show the signature to place, or over which text a drag would select words."""
        if self.tool == "signature" and self.can_edit():
            self.show_signature(event)
            return
        if self.tool != "select" or self.drag is not None or not self.can_edit():
            return
        cursor = ""
        field = self.field_at(self.page_point(event))
        if field is not None:
            cursor = "xterm" if field["kind"] == "text" else "hand2"
        elif self.word_at(event) is not None:
            item = self.edits.item_at(*self.page_point(event))
            if item is None or item["kind"] not in ("FreeText", "Stamp"):
                cursor = "xterm"
        if str(self.preview_canvas.cget("cursor")) != cursor:
            self.preview_canvas.configure(cursor=cursor)

    def on_canvas_menu(self, event):
        if self.tool != "select" or not self.can_edit() or not self.selected_word_indices:
            return
        menu = tk.Menu(self, tearoff=False, font=("Segoe UI", 10))
        menu.add_command(label="Copy", accelerator="Ctrl+C", command=self.copy_selected_words)
        menu.add_separator()
        for name, label in (
            ("highlight", "Highlight"), ("underline", "Underline"), ("strikeout", "Strike out")
        ):
            menu.add_command(label=label, command=lambda name=name: self.mark_selected_words(name))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def mark_selected_words(self, kind=None):
        """Mark the selected words, with the current tool unless a kind is given."""
        kind = kind or self.tool
        page_index = self.selection_page_index
        words = self.get_current_page_words(page_index)
        rects = text_line_rects([words[index] for index in self.selected_word_indices])
        self.clear_text_selection_state()
        color = COLORS[self.tool_colors["highlight" if kind == "highlight" else "draw"]]
        self.apply_edit(
            page_index, self.edits.add_markup, page_index, kind, rects, color
        )

    # Typing on the page

    def edit_text_item(self, page_index, item):
        text, size, color = self.edits.text_of(page_index, item["xref"])
        self.open_text_editor(page_index, item["rect"].tl, item["xref"], text, size, color)

    def open_text_editor(self, page_index, position, xref=None, text="", size=None, color=None):
        self.selected_item = None
        self.preview_canvas.delete("edit")
        editor = tk.Text(
            self.preview_canvas, wrap="word", undo=True, bd=0, padx=0, pady=0, bg="white",
            highlightthickness=1, highlightcolor=self.style.ACCENT[0],
            highlightbackground=self.style.ACCENT[0],
        )
        self.text_edit = {
            "widget": editor,
            "page": page_index,
            "position": tuple(position),
            "xref": xref,
            "size": size or SIZES["text"][self.tool_sizes["text"]],
            "color": color or COLORS[self.tool_colors["text"]],
            "original": text,
        }
        self.text_edit["style"] = (self.text_edit["size"], self.text_edit["color"])
        ink = hex_color(self.text_edit["color"])
        editor.configure(fg=ink, insertbackground="black")
        editor.insert("1.0", text)
        editor.edit_reset()
        x, y = self.canvas_box(page_index, (*position, *position))[:2]
        self.text_edit["window"] = self.preview_canvas.create_window(
            x - 1, y - 1, window=editor, anchor="nw"
        )
        editor.bind("<KeyRelease>", lambda _event: self.fit_text_editor())
        self.fit_text_editor()
        self.focus_editor(editor)
        self.update_toolbar()

    def focus_editor(self, editor):
        """Give the keyboard to an editor that a click on the page has opened."""
        editor.focus_set()
        # CustomTkinter focuses what was clicked, the page, after this event is handled.
        self.after(1, lambda: editor.winfo_exists() and editor.focus_set())

    def fit_text_editor(self):
        """Give the editor the size its text will take on the page."""
        if self.text_edit is None:
            return
        editor, page_index = self.text_edit["widget"], self.text_edit["page"]
        scale = self.view_scale(page_index)
        size = max(round(self.text_edit["size"] * scale), 6)
        font = tkfont.Font(self, family="Arial", size=-size)
        self.text_edit["font"] = font  # Tk drops a font that Python no longer refers to.
        editor.configure(font=font)
        lines = editor.get("1.0", "end-1c").split("\n")
        layout = self.layout_for_page(page_index)
        room = layout["width"] - self.text_edit["position"][0] * scale - 6
        width = max(min(max(map(font.measure, lines)) + size, max(room, 150 * scale)), size * 5)
        self.preview_canvas.itemconfigure(self.text_edit["window"], width=round(width))
        editor.update_idletasks()
        rows = editor.count("1.0", "end", "displaylines")
        rows = rows[0] if isinstance(rows, tuple) else rows
        self.preview_canvas.itemconfigure(
            self.text_edit["window"], height=max(rows or 1, 1) * font.metrics("linespace") + 4
        )

    def finish_text(self, keep=True):
        """Close the text editor and, unless *keep* is False, put its text on the page."""
        self.finish_nudge()
        self.finish_field(keep)
        if self.text_edit is None:
            return
        edit, self.text_edit = self.text_edit, None
        text = edit["widget"].get("1.0", "end-1c")
        self.preview_canvas.delete(edit["window"])
        edit["widget"].destroy()
        if not keep:
            return
        page_index, xref = edit["page"], edit["xref"]
        unchanged = (text, edit["size"], edit["color"]) == (edit["original"], *edit["style"])
        if unchanged or (xref is None and not text.strip()):
            self.update_toolbar()
            return
        if xref is None:
            action, target = self.edits.add_text, edit["position"]
        else:
            action, target = self.edits.replace_text, xref
        succeeded, xref = self.apply_edit(
            page_index, action, page_index, target, text, edit["size"], edit["color"]
        )
        if succeeded:
            self.set_tool("select")
            self.select_item(page_index, xref)

    # Keyboard

    def is_typing(self):
        return isinstance(self.focus_get(), (tk.Entry, tk.Text))

    def scroll_view(self, amount, unit):
        """Scroll the pages with the keyboard."""
        if self.pdf_document is not None:
            if unit in ("start", "end"):
                self.on_page_scroll("moveto", 0 if unit == "start" else 1)
            else:
                self.on_page_scroll("scroll", amount, unit)
        return "break"

    def on_page_arrow(self, dx, dy, points):
        """Move the selected item, or scroll when nothing is selected."""
        if self.selected_item is None or not self.can_edit():
            if dx:
                self.preview_canvas.xview_scroll(3 * dx, "units")
                return "break"
            return self.scroll_view(3 * dy, "units")
        page_index, xref = self.selected_item
        item = self.edits.item(page_index, xref)
        if item is None or item["kind"] not in MOVABLE_KINDS:
            return "break"
        if self.nudge is None:
            self.nudge = {"item": self.selected_item, "x": 0, "y": 0, "job": None}
        else:
            self.after_cancel(self.nudge["job"])
        nudge = self.nudge
        nudge["x"] += dx * points
        nudge["y"] += dy * points
        shift = (nudge["x"], nudge["y"])
        self.draw_selected_item(item["rect"] + (*shift, *shift))
        # Presses in a row become one change, and one step to undo.
        nudge["job"] = self.after(350, self.finish_nudge)
        return "break"

    def finish_nudge(self):
        """Move the item to where the arrow keys brought its outline."""
        nudge, self.nudge = self.nudge, None
        if nudge is None:
            return
        self.after_cancel(nudge["job"])
        if nudge["item"] != self.selected_item or not self.can_edit():
            return
        if nudge["x"] or nudge["y"]:
            page_index, xref = nudge["item"]
            succeeded, xref = self.apply_edit(
                page_index, self.edits.move, page_index, xref, nudge["x"], nudge["y"]
            )
            if succeeded:
                self.select_item(page_index, xref)

    def on_page_enter(self, _event):
        """Put text or the signature in the middle of the view, or select the next item."""
        if self.tool in ("text", "signature") and not self.extract_mode:
            canvas = self.preview_canvas
            self.on_canvas_press(SimpleNamespace(
                x=canvas.winfo_width() // 2, y=canvas.winfo_height() // 2
            ))
            return "break"
        if self.focused_field() is not None:
            return self.on_field_space(None)
        return self.select_next_item(1)

    def select_next_item(self, step):
        """Select the next or previous item on the page being read."""
        if self.tool != "select" or not self.can_edit():
            return "break"
        self.finish_nudge()
        page_index = self.current_page_index
        if self.selected_item is not None:
            page_index = self.selected_item[0]
        places = [item["xref"] for item in self.edits.items(page_index)]
        if places:
            if self.selected_item is not None and self.selected_item[1] in places:
                index = (places.index(self.selected_item[1]) + step) % len(places)
            else:
                index = 0 if step > 0 else -1
            self.clear_text_selection_state()
            self.select_item(page_index, places[index])
            self.show_selected_item()
        return "break"

    def show_selected_item(self):
        """Scroll until the selected item is in view."""
        page_index, xref = self.selected_item
        self.show_on_canvas(page_index, self.edits.item(page_index, xref)["rect"])

    def show_on_canvas(self, page_index, rect):
        """Scroll until an area of a page is in view."""
        canvas = self.preview_canvas
        x0, y0, x1, y1 = self.canvas_box(page_index, rect)
        left = canvas.canvasx(0)
        if x0 < left or x1 > left + canvas.winfo_width():
            width = float(canvas.cget("scrollregion").split()[2])
            canvas.xview_moveto(max(x0 - 60, 0) / width)
        top = canvas.canvasy(0)
        if y0 < top or y1 > top + canvas.winfo_height():
            height = float(canvas.cget("scrollregion").split()[3])
            self.on_page_scroll("moveto", max(y0 - 60, 0) / height)

    def on_edit_text_key(self, _event):
        if self.selected_item is not None and self.can_edit():
            self.finish_nudge()
            item = self.edits.item(*self.selected_item)
            if item["kind"] == "FreeText":
                self.edit_text_item(self.selected_item[0], item)
        return "break"

    def on_shortcut(self, event):
        if event.state & ALT:
            return None
        self.finish_nudge()
        shift = event.state & SHIFT
        if event.keycode == KEY_O:
            self.choose_file()
        elif event.keycode == KEY_F:
            self.open_search()
        elif event.keycode == KEY_A and self.focus_get() is self.thumb_canvas:
            self.pick_pages(range(len(self.thumb_boxes)))
        elif event.keycode == KEY_P:
            self.print_document()
        elif event.keycode == KEY_S:
            if self.can_edit():
                self.save_pdf_as() if shift else self.save_pdf()
        elif event.keycode == KEY_C and self.selected_word_indices and not self.is_typing():
            self.copy_selected_words()
        elif event.keycode in (KEY_Z, KEY_Y) and not self.is_typing():
            if event.keycode == KEY_Y or shift:
                self.redo_edit()
            else:
                self.undo_edit()
        else:
            return None
        return "break"

    def on_delete_key(self, _event):
        if not self.is_typing():
            self.delete_selected()

    def on_escape(self, _event):
        """Leave the innermost thing first: typing, search, a tool, then the panel."""
        if self.text_edit is not None:
            page_index, xref = self.text_edit["page"], self.text_edit["xref"]
            self.finish_text()
            self.preview_canvas.focus_set()
            if self.selected_item is None and xref is not None and (
                self.edits.item(page_index, xref) is not None
            ):
                self.select_item(page_index, xref)
        elif self.field_edit is not None:
            self.leave_field_editor()
        elif self.search_open:
            self.close_search()
        elif self.field_focus is not None:
            self.leave_fields()
        elif self.can_edit() and self.tool is not None and (
            self.tool != "select" or self.selected_item is not None or self.selected_word_indices
        ):
            self.set_tool("select")
        elif self.thumb_picks:
            self.pick_pages(())
        else:
            self.go_back()
