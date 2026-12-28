"""Filling in PDF forms directly on the page, with the mouse or the keyboard."""

import tkinter as tk
from types import SimpleNamespace


FIELD_COLOR = (214, 230, 255)
MENU_ROWS = 30


class FormFilling:
    """Part of the window that fills in fields; expects the preview of ``PDFEditorApp``."""

    def build_forms(self):
        self.field_focus = None  # (page index, field) the keyboard is at.
        self.field_edit = None  # The field being typed in.
        self.field_cache = (None, {})
        canvas = self.preview_canvas
        canvas.bind("<<NextWindow>>", lambda _event: self.step_field(1))
        canvas.bind("<<PrevWindow>>", lambda _event: self.step_field(-1))
        canvas.bind("<space>", self.on_field_space)

    # Finding fields

    def form_fields(self, page_index):
        """Return the fields of a page, read once for every state of the document."""
        if self.edits is None:
            return []
        state = self.edits.snapshots[self.edits.position]
        if self.field_cache[0] is not state:
            self.field_cache = (state, {})
        pages = self.field_cache[1]
        if page_index not in pages:
            pages[page_index] = self.edits.fields(page_index)
        return pages[page_index]

    def field_at(self, point):
        """Return the field at a (page index, x, y) point, or None."""
        if point is None:
            return None
        page_index, x, y = point
        for field in reversed(self.form_fields(page_index)):
            rect = field["rect"]
            if rect.x0 <= x <= rect.x1 and rect.y0 <= y <= rect.y1:
                return field
        return None

    # Using a field

    def use_field(self, page_index, field):
        """Do what a click on a field does: type, switch a box or offer the choices."""
        self.select_field(page_index, field)
        if field["kind"] == "text":
            self.open_field_editor(page_index, field)
        elif field["kind"] == "check":
            self.fill_field(page_index, field, not field["value"])
        elif field["kind"] == "radio":
            self.fill_field(page_index, field, True)
        else:
            self.offer_choices(page_index, field)

    def fill_field(self, page_index, field, value):
        if value != field["value"]:
            self.apply_edit(
                None if field["shared"] else page_index,
                self.edits.fill_field, page_index, field, value,
            )
        self.draw_field_focus()

    def offer_choices(self, page_index, field):
        x0, _y0, _x1, y1 = self.canvas_box(page_index, field["rect"])
        canvas = self.preview_canvas
        menu = tk.Menu(self, tearoff=False, font=("Segoe UI", 10))
        chosen = tk.StringVar(menu, field["value"])
        for number, (value, text) in enumerate(field["choices"]):
            menu.add_radiobutton(
                label=text or " ", variable=chosen, value=value,
                columnbreak=bool(number) and number % MENU_ROWS == 0,
                command=lambda value=value: self.fill_field(page_index, field, value),
            )
        menu.add_separator()
        if field["editable"]:
            menu.add_command(
                label="Type something else...",
                command=lambda: self.open_field_editor(page_index, field),
            )
        menu.add_command(
            label="Clear", state="normal" if field["value"] else "disabled",
            command=lambda: self.fill_field(page_index, field, ""),
        )
        try:
            menu.tk_popup(
                round(canvas.winfo_rootx() + x0 - canvas.canvasx(0)),
                round(canvas.winfo_rooty() + y1 - canvas.canvasy(0)) + 2,
            )
        finally:
            menu.grab_release()

    # Typing

    def open_field_editor(self, page_index, field):
        scale = self.view_scale(page_index)
        x0, y0, x1, y1 = self.canvas_box(page_index, field["rect"])
        # A size of 0 lets the PDF program choose one that fits.
        size = field["size"] or (
            12 if field["multiline"] else min(max(field["rect"].height * 0.65, 4), 24)
        )
        options = {
            "font": ("Arial", -max(round(size * scale), 8)), "bd": 0, "bg": "white",
            "fg": "black", "insertbackground": "black", "highlightthickness": 1,
            "highlightcolor": self.style.ACCENT[0], "highlightbackground": self.style.ACCENT[0],
        }
        if field["multiline"]:
            editor = tk.Text(self.preview_canvas, wrap="word", undo=True, padx=1, pady=1,
                             **options)
            editor.insert("1.0", field["value"])
            editor.edit_reset()
            editor.tag_add("sel", "1.0", "end-1c")
        else:
            editor = tk.Entry(
                self.preview_canvas, justify=field["align"],
                show="\u2022" if field["password"] else "", **options,
            )
            editor.insert(0, field["value"])
            editor.select_range(0, "end")
            editor.icursor("end")
            editor.bind("<Return>", lambda _event: self.leave_field_editor())
        if field["limit"]:
            self.limit_length(editor, field)
        # Bound to the keys themselves, because Tk's Text would insert a tab.
        editor.bind("<Tab>", lambda _event: self.step_field(1, always=True))
        editor.bind("<Shift-Tab>", lambda _event: self.step_field(-1, always=True))
        for event in ("<<NextWindow>>", "<<PrevWindow>>"):
            step = 1 if "Next" in event else -1
            editor.bind(event, lambda _event, step=step: self.step_field(step, always=True))
        self.field_edit = {
            "widget": editor, "page": page_index, "field": field,
            "window": self.preview_canvas.create_window(
                x0, y0, window=editor, anchor="nw", width=max(round(x1 - x0), 24),
                height=max(round(y1 - y0), 18),
            ),
        }
        self.focus_editor(editor)

    @staticmethod
    def limit_length(editor, field):
        limit = field["limit"]
        if field["multiline"]:
            editor.bind("<KeyRelease>", lambda _event: editor.delete(f"1.0+{limit}c", "end-1c"))
        else:
            check = editor.register(lambda text: len(text) <= limit)
            editor.configure(validate="key", validatecommand=(check, "%P"))

    def finish_field(self, keep=True):
        """Close the editor of a field and, unless *keep* is False, put its text into the form."""
        edit, self.field_edit = self.field_edit, None
        if edit is None:
            return
        editor = edit["widget"]
        text = editor.get("1.0", "end-1c") if edit["field"]["multiline"] else editor.get()
        self.preview_canvas.delete(edit["window"])
        editor.destroy()
        if keep:
            self.fill_field(edit["page"], edit["field"], text)

    def leave_field_editor(self):
        self.finish_field()
        self.preview_canvas.focus_set()
        return "break"

    # Keyboard

    def select_field(self, page_index, field):
        self.field_focus = (page_index, field["xref"])
        self.draw_field_focus()

    def focused_field(self):
        """Return (page index, field) for the field the keyboard is at, or None."""
        if self.field_focus is None or self.edits is None:
            return None
        page_index, xref = self.field_focus
        if page_index < self.pdf_document.page_count:
            for field in self.form_fields(page_index):
                if field["xref"] == xref:
                    return page_index, field
        return None

    def leave_fields(self):
        self.field_focus = None
        self.preview_canvas.delete("field")

    def draw_field_focus(self):
        self.preview_canvas.delete("field")
        focused = self.focused_field()
        if focused is None or not self.page_layouts:
            return
        page_index, field = focused
        x0, y0, x1, y1 = self.canvas_box(page_index, field["rect"])
        self.preview_canvas.create_rectangle(
            x0 - 2, y0 - 2, x1 + 2, y1 + 2, outline=self.style.ACCENT[0], width=2, tags=("field",)
        )

    def next_field(self, step):
        """Return the (page index, field) after or before the current one, or None."""
        count = self.pdf_document.page_count
        focused = self.focused_field()
        page_index = self.current_page_index
        if focused is not None:
            page_index, field = focused
            fields = self.form_fields(page_index)
            index = fields.index(field) + step
            # The buttons of a radio group are reached one by one, like every other field.
            if 0 <= index < len(fields):
                return page_index, fields[index]
            page_index += step
        while 0 <= page_index < count:
            fields = self.form_fields(page_index)
            if fields:
                return page_index, fields[0 if step > 0 else -1]
            page_index += step
        return None

    def step_field(self, step, always=False):
        """Go to the next field with Tab, or on to the next button after the last one."""
        if self.field_edit is not None:
            self.finish_field()
            self.preview_canvas.focus_set()
        found = None
        # Shift+Tab leaves the page unless a field is in use.
        if self.can_fill() and (step > 0 or self.focused_field() is not None):
            found = self.next_field(step)
        if found is None:
            self.leave_fields()
            if not always:
                return None  # Tab goes on to the next control.
            return self.keyboard.on_tab(SimpleNamespace(widget=self.preview_canvas), step)
        page_index, field = found
        self.selected_item = None
        self.draw_selected_item()
        self.select_field(page_index, field)
        self.show_on_canvas(page_index, field["rect"])
        if field["kind"] == "text":
            self.open_field_editor(page_index, field)
        else:
            self.preview_canvas.focus_set()
        return "break"

    def can_fill(self):
        return self.can_edit() and self.tool == "select" and not self.extract_mode

    def on_field_space(self, _event):
        focused = self.focused_field()
        if focused is not None and self.can_fill():
            self.use_field(*focused)
        return "break"
