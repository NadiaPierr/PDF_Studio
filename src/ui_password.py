"""Window that asks for the password of a protected PDF."""

import customtkinter as ctk

import ui_shell as style
from ui_dialog import Dialog


class PasswordDialog(Dialog):
    """``answer`` is the typed password, or None when cancelled."""

    def __init__(self, parent, file_name, wrong=False):
        super().__init__(parent, "Password needed")
        self.heading(
            "This PDF is protected", f"Enter the password for {style.shorten(file_name, 40)}"
        )
        self.entry = ctk.CTkEntry(
            self.body, width=380, height=44, corner_radius=6, show="\u2022", font=style.font(15),
            fg_color=style.BAR, text_color=style.INK, border_width=1,
            border_color=style.ERROR if wrong else style.MUTED,
        )
        self.entry.pack(fill="x")
        ctk.CTkLabel(
            self.body, text="That password did not work. Check Caps Lock and the keyboard language."
            if wrong else "", font=style.font(13), text_color=style.ERROR, anchor="w",
            wraplength=380, justify="left",
        ).pack(fill="x", pady=(4, 10))
        style.primary_button(self.body, "Open", self.accept, width=120, height=44).pack(
            side="right"
        )
        style.secondary_button(self.body, "Cancel", self.destroy, width=100, height=44).pack(
            side="right", padx=(0, 10)
        )
        self.bind("<Return>", lambda _event: self.accept())
        self.open_over(parent, self.entry)

    def accept(self):
        self.answer = self.entry.get()
        self.destroy()


def ask_password(parent, file_name, wrong=False):
    dialog = PasswordDialog(parent, file_name, wrong)
    parent.wait_window(dialog)
    return dialog.answer
