"""Shared behaviour of the application's own dialog windows."""

import customtkinter as ctk

import ui_shell as style


class Dialog(ctk.CTkToplevel):
    """Modal window over *parent*; ``answer`` stays None when it is cancelled."""

    def __init__(self, parent, title):
        super().__init__(parent, fg_color=style.BAR)
        self.answer = None
        self.title(title)
        self.resizable(False, False)
        self.transient(parent)
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(padx=24, pady=22)
        self.bind("<Escape>", lambda _event: self.destroy())

    def heading(self, text, detail):
        ctk.CTkLabel(
            self.body, text=text, font=style.font(20, True), text_color=style.INK, anchor="w"
        ).pack(fill="x")
        ctk.CTkLabel(
            self.body, text=detail, font=style.font(15), text_color=style.MUTED, anchor="w"
        ).pack(fill="x", pady=(4, 14))

    def open_over(self, parent, focus):
        """Place the finished window and give the keyboard to *focus*."""
        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_reqwidth()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_reqheight()) // 3
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        self.after(50, lambda: self.take_focus(focus))
        # CustomTkinter sets its own icon after 200 ms.
        self.after(250, lambda: parent.set_window_icon(self))

    def take_focus(self, focus):
        self.lift()
        self.grab_set()
        focus.focus_set()
