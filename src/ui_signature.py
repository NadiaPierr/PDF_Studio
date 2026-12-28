"""Making a signature and placing it on a page."""

import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image, ImageTk

from signature import NoSignatureFound, SignatureStore, from_picture, from_strokes
import ui_shell as style
from ui_dialog import Dialog


INKS = {"Black": (20, 20, 20), "Blue": (20, 60, 160)}
AREA = (520, 200)
PEN_WIDTH = 3


class SignatureDialog(Dialog):
    """``answer`` is (picture, whether to remember it), or None when cancelled."""

    def __init__(self, parent):
        super().__init__(parent, "Signature")
        self.strokes = []
        self.imported = None
        self.photo = None
        self.ink = tk.StringVar(self, value="Black")
        self.remember = tk.BooleanVar(self, value=True)
        self.heading("Your signature", "Draw it below, or import a photo or scan of it")

        self.pixels = ctk.ScalingTracker.get_window_scaling(self)
        self.area = tuple(round(side * self.pixels) for side in AREA)
        # White in both themes, like the page it will be placed on.
        self.canvas = tk.Canvas(
            self.body, width=self.area[0], height=self.area[1], bg="white", cursor="pencil",
            highlightthickness=1, highlightbackground="#8A9AA2",
        )
        self.canvas.pack()
        self.canvas.bind("<ButtonPress-1>", self.start_stroke)
        self.canvas.bind("<B1-Motion>", self.continue_stroke)
        self.canvas.bind("<ButtonRelease-1>", lambda _event: self.redraw())

        row = ctk.CTkFrame(self.body, fg_color="transparent")
        row.pack(fill="x", pady=(10, 0))
        self.ink_buttons = []
        for name in INKS:
            ink_button = ctk.CTkRadioButton(
                row, text=name, value=name, variable=self.ink, command=self.redraw,
                font=style.font(14), text_color=style.INK, fg_color=style.ACCENT,
                hover_color=style.ACCENT_HOVER, width=80,
            )
            ink_button.pack(side="left")
            self.ink_buttons.append(ink_button)
        style.plain_button(
            row, "Clear", self.clear, width=70, height=36, font=style.font(14, True)
        ).pack(side="right")
        style.plain_button(
            row, "Import picture", self.import_picture, width=120, height=36,
            font=style.font(14, True),
        ).pack(side="right", padx=(0, 4))

        ctk.CTkCheckBox(
            self.body, text="Remember it on this computer", variable=self.remember,
            font=style.font(14), text_color=style.INK, fg_color=style.ACCENT,
            hover_color=style.ACCENT_HOVER,
        ).pack(anchor="w", pady=(14, 18))
        self.use_button = style.primary_button(
            self.body, "Use signature", self.accept, width=150, height=44
        )
        self.use_button.pack(side="right")
        style.secondary_button(self.body, "Cancel", self.destroy, width=100, height=44).pack(
            side="right", padx=(0, 10)
        )
        self.redraw()
        self.open_over(parent, self.canvas)

    def start_stroke(self, event):
        self.imported = None
        self.strokes.append([(event.x, event.y)])
        self.redraw()

    def continue_stroke(self, event):
        if not self.strokes:
            return
        self.canvas.create_line(
            *self.strokes[-1][-1], event.x, event.y, fill=self.ink_color(), capstyle="round",
            width=PEN_WIDTH * self.pixels,
        )
        self.strokes[-1].append((event.x, event.y))

    def ink_color(self):
        return "#{:02x}{:02x}{:02x}".format(*INKS[self.ink.get()])

    def redraw(self):
        self.canvas.delete("all")
        width, height = self.area
        if self.imported is not None:
            picture = self.imported.copy()
            picture.thumbnail((width - 40, height - 40), Image.LANCZOS)
            self.photo = ImageTk.PhotoImage(picture)
            self.canvas.create_image(width // 2, height // 2, image=self.photo)
        else:
            base = round(height * 0.75)
            self.canvas.create_line(40, base, width - 40, base, fill="#C5CED3")
            radius = PEN_WIDTH * self.pixels / 2
            for stroke in self.strokes:
                if len(stroke) > 1:
                    self.canvas.create_line(
                        *stroke, fill=self.ink_color(), width=radius * 2, capstyle="round",
                        joinstyle="round", smooth=True,
                    )
                else:
                    x, y = stroke[0]
                    self.canvas.create_oval(
                        x - radius, y - radius, x + radius, y + radius, width=0,
                        fill=self.ink_color(),
                    )
        for ink_button in self.ink_buttons:
            # An imported signature keeps the colour of its own ink.
            ink_button.configure(state="normal" if self.imported is None else "disabled")
        style.set_enabled(self.use_button, bool(self.strokes or self.imported))

    def clear(self):
        self.strokes = []
        self.imported = None
        self.redraw()

    def import_picture(self):
        path = filedialog.askopenfilename(
            parent=self, title="Import signature",
            filetypes=[("Image files", "*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp")],
        )
        if not path:
            return
        try:
            picture = from_picture(path)
        except NoSignatureFound:
            messagebox.showinfo(
                "No signature found",
                "Use a picture that shows only the signature, in dark ink on light paper.",
                parent=self,
            )
            return
        except Exception as exc:
            messagebox.showerror(
                "Import error", f"Could not read the picture.\n\n{exc}", parent=self
            )
            return
        self.strokes = []
        self.imported = picture
        self.redraw()

    def accept(self):
        if self.imported is None and not self.strokes:
            return
        try:
            picture = self.imported or from_strokes(
                self.strokes, self.area, INKS[self.ink.get()], PEN_WIDTH * self.pixels
            )
        except NoSignatureFound:
            return
        self.answer = picture, self.remember.get()
        self.destroy()


class SignatureTool:
    """The toolbar's signature button; expects the rest of ``PDFEditorApp``."""

    signature_photo = None  # (size, picture for the canvas)

    @property
    def signature(self):
        if not hasattr(self, "signature_store"):
            self.signature_store = SignatureStore(self.settings.path.with_name("signature.png"))
        return self.signature_store

    def open_signature(self):
        """Place the signature, after making one the first time."""
        if not self.can_edit():
            return
        self.finish_text()
        if self.signature.picture is None:
            self.make_signature()
            return
        menu = tk.Menu(self, tearoff=False, font=("Segoe UI", 10))
        menu.add_command(label="Place signature", command=lambda: self.set_tool("signature"))
        menu.add_separator()
        menu.add_command(label="New signature...", command=self.make_signature)
        menu.add_command(label="Delete signature", command=self.delete_signature)
        button = self.signature_button
        try:
            menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())
        finally:
            menu.grab_release()

    def make_signature(self):
        dialog = SignatureDialog(self)
        self.wait_window(dialog)
        if dialog.answer is None:
            return
        try:
            self.signature.keep(*dialog.answer)
        except OSError as exc:
            messagebox.showwarning(
                "Not remembered",
                f"You can use the signature now, but it could not be stored.\n\n{exc}",
            )
        self.signature_photo = None
        if self.can_edit():
            self.set_tool("signature")

    def delete_signature(self):
        if not messagebox.askokcancel(
            "Delete signature",
            "Delete the remembered signature? PDFs that already have it do not change.",
        ):
            return
        try:
            self.signature.forget()
        except OSError as exc:
            messagebox.showerror("Could not delete", f"The signature was not deleted.\n\n{exc}")
            return
        if self.tool == "signature":
            self.set_tool("select")

    def show_signature(self, event):
        """Let the signature follow the pointer, at its size on the page."""
        self.preview_canvas.delete("edit")
        point = self.page_point(event)
        if point is None or self.signature.picture is None:
            return
        rect = self.edits.signature_rect(point[0], self.signature.picture.size, point[1:])
        x0, y0, x1, y1 = self.canvas_box(point[0], rect)
        size = max(round(x1 - x0), 1), max(round(y1 - y0), 1)
        if self.signature_photo is None or self.signature_photo[0] != size:
            picture = self.signature.picture.resize(size, Image.LANCZOS)
            self.signature_photo = size, ImageTk.PhotoImage(picture)
        self.preview_canvas.create_image(
            x0, y0, anchor="nw", image=self.signature_photo[1], tags=("edit",)
        )

    def place_signature(self, page_index, x, y):
        self.preview_canvas.delete("edit")
        succeeded, xref = self.apply_edit(
            page_index, self.edits.add_signature, page_index, self.signature.picture, (x, y)
        )
        if succeeded:
            self.set_tool("select")
            self.select_item(page_index, xref)
