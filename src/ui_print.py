"""The print window and its progress."""

import threading
import tkinter as tk
from tkinter import messagebox

import customtkinter as ctk
import fitz

import printing
import ui_shell as style
from ui_dialog import Dialog


MAX_COPIES = 99
SIZES = {"Fit to paper": True, "Actual size": False}


class PrintDialog(Dialog):
    """Chooses what to print and stays open, with progress, until it is sent."""

    def __init__(self, parent, printers, printer_name):
        super().__init__(parent, "Print")
        self.app = parent
        self.job = self.printer = self.next_step = None
        self.pages = tk.StringVar(self, value="all")
        self.copies = tk.StringVar(self, value="1")
        self.two_sided = tk.BooleanVar(self)
        self.gray = tk.BooleanVar(self)
        self.printer_name = tk.StringVar(self, value=printer_name)
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.bind("<Escape>", lambda _event: self.cancel())
        self.bind("<Return>", lambda _event: self.print())

        total = parent.pdf_document.page_count
        self.heading("Print", style.shorten(parent.pdf_path.name, 44))
        self.controls = []
        choice = dict(font=style.font(14), text_color=style.INK, fg_color=style.ACCENT,
                      hover_color=style.ACCENT_HOVER)
        field = dict(height=40, corner_radius=6, font=style.font(14), fg_color=style.BAR,
                     text_color=style.INK, border_color=style.MUTED, border_width=1)

        self.label("Printer")
        row = self.row()
        self.printer_menu = self.keep(ctk.CTkOptionMenu(
            row, values=printers, variable=self.printer_name, command=self.use_printer,
            width=290, height=40, dynamic_resizing=False, corner_radius=6,
            font=style.font(14), dropdown_font=style.font(14), fg_color=style.SOFT,
            button_color=style.SOFT, button_hover_color=style.HOVER, text_color=style.INK,
            dropdown_fg_color=style.BAR, dropdown_text_color=style.INK,
            dropdown_hover_color=style.HOVER,
        ))
        self.printer_menu.pack(side="left")
        self.settings_button = self.keep(style.plain_button(
            row, "Settings...", self.printer_settings, width=100, height=40,
            font=style.font(14, True),
        ))
        self.settings_button.pack(side="right")

        self.label("Pages")
        row = self.row()
        for value, text in (
            ("all", f"All ({total})"), ("current", f"This page ({parent.current_page_index + 1})"),
            ("some", "Pages"),
        ):
            self.keep(ctk.CTkRadioButton(
                row, text=text, value=value, variable=self.pages, width=20, **choice
            )).pack(side="left", padx=(0, 14))
        self.range_entry = self.keep(ctk.CTkEntry(
            row, width=110, placeholder_text="1, 3, 5-8", **field
        ))
        self.range_entry.pack(side="left")
        if parent.thumb_picks:
            self.range_entry.insert(
                0, style.format_page_ranges({page + 1 for page in parent.thumb_picks})
            )
            self.pages.set("some")
        self.range_entry.bind("<Key>", self.on_range_key)

        self.label("Copies and size")
        row = self.row()
        self.copies_entry = self.keep(ctk.CTkEntry(
            row, width=64, textvariable=self.copies, justify="center", **field
        ))
        self.copies_entry.pack(side="left")
        self.size = self.keep(ctk.CTkSegmentedButton(
            row, values=list(SIZES), height=40, corner_radius=6, font=style.font(14),
            fg_color=style.SOFT, unselected_color=style.SOFT, selected_color=style.TINT,
            selected_hover_color=style.TINT, unselected_hover_color=style.HOVER,
            text_color=style.INK,
        ))
        self.size.set("Fit to paper")
        self.size.pack(side="right")

        row = self.row()
        self.two_sided_box = self.keep(ctk.CTkCheckBox(
            row, text="Print on both sides", variable=self.two_sided,
            text_color_disabled=style.MUTED, **choice
        ))
        self.two_sided_box.pack(side="left")
        self.gray_box = self.keep(ctk.CTkCheckBox(
            row, text="Black and white", variable=self.gray, **choice
        ))
        self.gray_box.pack(side="right")

        self.message = ctk.CTkLabel(
            self.body, text="", font=style.font(14), text_color=style.ERROR, anchor="w",
            wraplength=400, justify="left", height=40,
        )
        self.message.pack(fill="x", pady=(8, 8))
        self.print_button = style.primary_button(
            self.body, "Print", self.print, width=120, height=44
        )
        self.print_button.pack(side="right")
        self.cancel_button = style.secondary_button(
            self.body, "Cancel", self.cancel, width=100, height=44
        )
        self.cancel_button.pack(side="right", padx=(0, 10))
        self.use_printer(printer_name)
        self.open_over(parent, self.print_button)

    def on_range_key(self, event):
        """Typing pages chooses them; passing through the field with Tab does not."""
        if event.char and event.char.isprintable():
            self.pages.set("some")

    def label(self, text):
        ctk.CTkLabel(
            self.body, text=text, font=style.font(14, True), text_color=style.INK, anchor="w"
        ).pack(fill="x", pady=(2, 4))

    def row(self):
        row = ctk.CTkFrame(self.body, fg_color="transparent")
        row.pack(fill="x", pady=(0, 12))
        return row

    def keep(self, widget):
        """Remember a control that is switched off while printing."""
        self.controls.append(widget)
        return widget

    def say(self, text, error=True):
        self.message.configure(text=text, text_color=style.ERROR if error else style.INK)

    # Before printing

    def use_printer(self, name):
        try:
            self.printer = printing.Printer(name)
        except Exception:
            self.printer = None
            self.say("This printer is not available. Check that it is on and connected.")
        else:
            self.say("")
        self.update_controls()

    def update_controls(self):
        """Offer only what the printer can do."""
        idle, ready = self.job is None, self.printer is not None
        for widget in self.controls:
            widget.configure(state="normal" if idle else "disabled")
        self.settings_button.configure(state="normal" if idle and ready else "disabled")
        can_turn = ready and self.printer.two_sided
        if not can_turn:
            self.two_sided.set(False)
        self.two_sided_box.configure(state="normal" if idle and can_turn else "disabled")
        style.set_enabled(self.print_button, idle and ready)

    def printer_settings(self):
        try:
            changed = self.printer.choose_settings(self.winfo_id())
        except Exception as exc:
            self.say(f"The printer's settings did not open. {exc}")
            return
        if changed:
            # Show here what was chosen there, because these fields decide.
            chosen = self.printer.settings
            self.copies.set(str(max(chosen.Copies, 1)))
            self.two_sided.set(self.printer.two_sided and chosen.Duplex > 1)
            self.gray.set(self.printer.color and chosen.Color == 1)

    def chosen_pages(self):
        total = self.app.pdf_document.page_count
        if self.pages.get() == "all":
            return list(range(total))
        if self.pages.get() == "current":
            return [self.app.current_page_index]
        return self.app.parse_page_selection(self.range_entry.get(), total)

    # Printing

    def print(self):
        if self.job is not None or self.printer is None:
            return
        try:
            pages = self.chosen_pages()
        except ValueError as exc:
            self.say(str(exc))
            self.range_entry.focus_set()
            return
        copies = self.copies.get().strip()
        if not (copies.isdecimal() and 1 <= int(copies) <= MAX_COPIES):
            self.say(f"Copies must be a number from 1 to {MAX_COPIES}.")
            self.copies_entry.focus_set()
            return
        self.job = printing.PrintJob(
            self.app.pdf_document, pages, self.printer, int(copies), self.two_sided.get(),
            self.gray.get(), SIZES[self.size.get()],
        )
        self.update_controls()
        self.say("Contacting the printer...", error=False)
        # Printers that write files ask for a name here, which would freeze the window.
        self.start_error = None
        self.starter = threading.Thread(target=self.start_job, daemon=True)
        self.starter.start()
        self.next_step = self.after(50, self.wait_for_start)

    def start_job(self):
        try:
            self.job.start(self.app.pdf_path.name)
        except Exception as exc:
            self.start_error = exc

    def wait_for_start(self):
        if self.starter.is_alive():
            self.next_step = self.after(50, self.wait_for_start)
        elif isinstance(self.start_error, printing.PrintCancelled):
            self.stop("")
        elif self.start_error is not None:
            self.stop(f"Printing did not start. {self.start_error}")
        else:
            self.print_page()

    def print_page(self):
        self.say(f"Printing page {self.job.printed + 1} of {len(self.job.pages)}...", error=False)
        self.update_idletasks()
        try:
            if self.job.print_next():
                # The pause lets a click on Cancel through.
                self.next_step = self.after(10, self.print_page)
                return
            self.job.finish()
        except Exception as exc:
            self.stop(f"Printing stopped. {exc}")
            return
        self.next_step = None
        self.answer = self.printer.name
        self.destroy()

    def stop(self, message):
        """End an unfinished job and return to the choices."""
        job, self.job = self.job, None
        if self.next_step is not None:
            self.after_cancel(self.next_step)
            self.next_step = None
        try:
            job.cancel()
        except Exception:
            pass  # The printer already gave the job up.
        self.say(message)
        self.update_controls()

    def cancel(self):
        if self.job is None:
            self.destroy()
        elif not self.starter.is_alive():
            self.stop("Printing was cancelled.")


class PrintTool:
    """The print button; expects the rest of ``PDFEditorApp``."""

    def print_document(self):
        """Print the document as it is on screen, with changes that are not saved yet."""
        if not self.can_edit():
            return
        self.finish_text()
        if not self.pdf_document.permissions & fitz.PDF_PERM_PRINT:
            messagebox.showinfo(
                "Printing not allowed", "The author of this PDF does not allow printing it."
            )
            return
        try:
            printers, default = printing.list_printers()
        except Exception as exc:
            messagebox.showerror("Print error", f"Could not list the printers.\n\n{exc}")
            return
        if not printers:
            messagebox.showinfo(
                "No printers", "Add a printer in the Windows settings, then try again."
            )
            return
        last = self.settings["printer"]
        dialog = PrintDialog(self, printers, last if last in printers else default)
        self.wait_window(dialog)
        if dialog.answer is not None:
            self.settings.update(printer=dialog.answer)
