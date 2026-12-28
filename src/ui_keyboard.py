"""Keyboard access to every control, which CustomTkinter does not offer.

Tab and Shift+Tab visit the controls in reading order, the arrow keys move to a
neighbour, F6 moves to the next area and Space or Enter presses. The control in use is
framed as soon as the keyboard is used, and until the mouse is.
"""

import tkinter as tk

import customtkinter as ctk


CONTROL_TAG = "KeyboardControl"
FIELDS = (ctk.CTkEntry, ctk.CTkTextbox)
CHOICES = (ctk.CTkCheckBox, ctk.CTkRadioButton)
PRESSED = (ctk.CTkButton, ctk.CTkOptionMenu, *CHOICES)
RING = 2
CHECK_INTERVAL = 100


def reading_order(boxes):
    """Return the indices of (x, y, width, height) boxes row by row, from left to right."""
    rows = []
    for index in sorted(range(len(boxes)), key=lambda index: boxes[index][1]):
        _x, y, _width, height = boxes[index]
        if rows and y + height / 2 < rows[-1]["bottom"]:
            rows[-1]["members"].append(index)
        else:
            rows.append({"bottom": y + height, "members": [index]})
    return [
        index for row in rows for index in sorted(row["members"], key=lambda i: boxes[i][0])
    ]


def neighbour(boxes, start, dx, dy):
    """Return the index of the nearest box in a direction, or None."""
    x, y, width, height = boxes[start]
    best = None
    for index, (left, top, other_width, other_height) in enumerate(boxes):
        if index == start:
            continue
        if dx:
            ahead = left - x - width if dx > 0 else x - left - other_width
            aside = max(top - y - height, y - top - other_height)
            shift = abs(top + other_height / 2 - y - height / 2)
        else:
            ahead = top - y - height if dy > 0 else y - top - other_height
            aside = max(left - x - width, x - left - other_width)
            shift = abs(left + other_width / 2 - x - width / 2)
        # Sideways the neighbour has to be in the same row.
        if ahead < -2 or (dx and aside >= 0):
            continue
        distance = (max(aside, 0) > 0, ahead, shift)
        if best is None or distance < best[0]:
            best = distance, index
    return None if best is None else best[1]


def box_of(widget):
    return (
        widget.winfo_rootx(), widget.winfo_rooty(), widget.winfo_width(), widget.winfo_height()
    )


def is_shown(widget):
    try:
        return bool(widget.winfo_exists() and widget.winfo_viewable())
    except tk.TclError:
        return False


class Keyboard:
    """Moves the focus in the main window *app* and in its dialogs."""

    def __init__(self, app, ring_color):
        self.app = app
        self.ring_color = ring_color
        self.control = None  # The framed control.
        self.window = None
        self.place = 0
        self.ring = []
        self.job = None
        self.panel_body = None
        # Tk turns Tab into these events, which come before a binding of the key itself.
        app.bind_all("<<NextWindow>>", lambda event: self.on_tab(event, 1))
        app.bind_all("<<PrevWindow>>", lambda event: self.on_tab(event, -1))
        app.bind_all("<F6>", lambda event: self.on_area(event, 1))
        app.bind_all("<Shift-F6>", lambda event: self.on_area(event, -1))
        # CustomTkinter binds the left button too, which would hide it from "<ButtonPress>".
        for button in ("<Button-1>", "<Button-2>", "<Button-3>"):
            app.bind_all(button, self.on_mouse, add="+")
        for key, dx, dy in (
            ("Left", -1, 0), ("Right", 1, 0), ("Up", 0, -1), ("Down", 0, 1)
        ):
            app.bind_class(
                CONTROL_TAG, f"<{key}>", lambda event, dx=dx, dy=dy: self.on_arrow(event, dx, dy)
            )
        app.bind_class(CONTROL_TAG, "<space>", self.on_press)
        app.bind_class(CONTROL_TAG, "<Return>", self.on_press)
        app.bind_class(CONTROL_TAG, "<FocusOut>", self.on_focus_out)

    # Finding the controls

    @staticmethod
    def is_control(widget):
        return isinstance(widget, (*FIELDS, *PRESSED)) or hasattr(widget, "keyboard_command") or (
            getattr(widget, "keyboard_stop", False)
        )

    def controls(self, root, whole_groups=False):
        """Return the usable controls inside *root* in reading order.

        A frame with ``keyboard_group`` counts as one control, unless *whole_groups*.
        """
        found = []

        def visit(widget):
            children = [
                child for child in widget.winfo_children()
                if not isinstance(child, (tk.Toplevel, tk.Menu)) and child.winfo_viewable()
            ]
            for index in reading_order([box_of(child) for child in children]):
                child = children[index]
                if self.is_control(child):
                    if isinstance(child, PRESSED) and child is not self.control and (
                        child.cget("state") == "disabled"
                    ):
                        continue
                    found.append(child)
                elif getattr(child, "keyboard_group", False) and not whole_groups:
                    first = len(found)
                    visit(child)
                    members = found[first:]
                    if members:
                        found[first:] = [
                            self.control if self.control in members else members[0]
                        ]
                else:
                    visit(child)

        visit(root)
        return found

    def focused_control(self, window):
        """Return the control with the keyboard focus, or None."""
        try:
            # Unlike focus_get, this also answers while another program is in front.
            widget = window.focus_lastfor()
        except (KeyError, tk.TclError):  # A menu, or a widget that is gone.
            return None
        while widget is not None and widget is not window:
            if self.is_control(widget):
                return widget
            widget = widget.master
        return None

    # Moving

    def on_tab(self, event, step):
        window = event.widget.winfo_toplevel()
        self.control = self.focused_control(window)
        controls = self.controls(window)
        if controls:
            if self.control in controls:
                index = (controls.index(self.control) + step) % len(controls)
            else:
                index = 0 if step > 0 else -1
            self.focus(controls[index])
        return "break"

    def on_area(self, event, step):
        window = event.widget.winfo_toplevel()
        if window is not self.app:
            return self.on_tab(event, step)
        self.control = self.focused_control(window)
        areas = [self.controls(area) for area in self.app.keyboard_areas() if is_shown(area)]
        areas = [controls for controls in areas if controls]
        if areas:
            index = next(
                (i for i, controls in enumerate(areas) if self.control in controls), None
            )
            if index is None:
                index = 0 if step > 0 else len(areas) - 1
            else:
                index = (index + step) % len(areas)
            self.focus(areas[index][0])
        return "break"

    def on_arrow(self, event, dx, dy):
        control = event.widget.keyboard_control
        self.control = control
        window = control.winfo_toplevel()
        areas = self.app.keyboard_areas() if window is self.app else []
        area = next((area for area in areas if str(control).startswith(f"{area}.")), window)
        controls = self.controls(area, whole_groups=True)
        if control in controls:
            index = neighbour([box_of(other) for other in controls],
                              controls.index(control), dx, dy)
            if index is not None:
                self.focus(controls[index])
        return "break"

    def focus(self, control):
        self.hide_tip()
        if isinstance(control, ctk.CTkEntry):
            control.focus_set()
            control.select_range(0, "end")
        elif isinstance(control, ctk.CTkTextbox) or getattr(control, "keyboard_stop", False):
            control.focus_set()
        else:
            # The canvas of a CustomTkinter widget can hold the focus; its labels may not exist.
            canvas = control._canvas
            if CONTROL_TAG not in canvas.bindtags():
                canvas.keyboard_control = control
                canvas.bindtags((CONTROL_TAG, *canvas.bindtags()))
            canvas.focus_set()
        self.control = control
        self.scroll_to(control)
        self.show()
        tip = getattr(control, "keyboard_tip", None)
        if tip is not None:
            tip.schedule()

    @staticmethod
    def scrolled_canvas(control):
        widget = control.master
        while widget is not None:
            if isinstance(widget, ctk.CTkScrollableFrame):
                return widget._parent_canvas
            widget = widget.master
        return None

    def scroll_to(self, control):
        canvas = self.scrolled_canvas(control)
        if canvas is None:
            return
        control.update_idletasks()
        top = control.winfo_rooty() - canvas.winfo_rooty() - 8
        below = top + control.winfo_height() + 16 - canvas.winfo_height()
        shift = top if top < 0 else max(below, 0)
        region = canvas.bbox("all")
        if shift and region:
            canvas.yview_moveto((canvas.canvasy(0) + shift - region[1]) / (region[3] - region[1]))

    # Pressing

    def on_press(self, event):
        control = event.widget.keyboard_control
        choice = isinstance(control, CHOICES)
        if choice and event.keysym == "Return":
            return None  # Enter confirms a dialog; Space changes the choice.
        self.hide_tip()
        self.control = control
        self.show()
        if hasattr(control, "keyboard_command"):
            control.keyboard_command()
        elif isinstance(control, ctk.CTkCheckBox):
            control.toggle()
        elif isinstance(control, ctk.CTkOptionMenu):
            if control.cget("state") != "disabled":
                control._open_dropdown_menu()
                control._close_on_next_click = False
        else:
            control.invoke()
        if self.job is not None:
            # What replaces the control needs a moment to appear.
            self.app.after(20, self.check)
        return "break"

    # The frame around the control

    def on_mouse(self, event):
        """The mouse takes over: Space must not press a control that is no longer framed."""
        if self.control is None:
            return
        control, window = self.control, self.window
        self.hide()
        if isinstance(control, FIELDS) or getattr(control, "keyboard_stop", False):
            return
        if is_shown(control) and self.focused_control(window) is control:
            window.focus_set()

    def on_focus_out(self, event):
        tip = getattr(event.widget.keyboard_control, "keyboard_tip", None)
        if tip is not None:
            tip.hide()

    def hide_tip(self):
        tip = getattr(self.control, "keyboard_tip", None)
        if tip is not None and is_shown(self.control):
            tip.hide()

    def show(self):
        window = self.control.winfo_toplevel()
        if window is not self.window or not self.ring or not self.ring[0].winfo_exists():
            self.remove_ring()
            self.window = window
            self.ring = [tk.Frame(window, bd=0, highlightthickness=0) for _side in range(4)]
        controls = self.controls(window)
        if self.control in controls:
            self.place = controls.index(self.control)
        self.panel_body = self.app.panel_body
        self.draw_ring()
        if self.job is None:
            self.job = self.app.after(CHECK_INTERVAL, self.tick)

    def draw_ring(self):
        control = self.control
        x, y, width, height = box_of(control)
        canvas = self.scrolled_canvas(control)
        if canvas is not None:
            middle = y + height / 2 - canvas.winfo_rooty()
            if not 0 <= middle <= canvas.winfo_height():
                for side in self.ring:
                    side.place_forget()
                return
        x -= self.window.winfo_rootx()
        y -= self.window.winfo_rooty()
        gap = -RING if getattr(control, "keyboard_stop", False) else 1
        left, top = max(x - gap - RING, 0), max(y - gap - RING, 0)
        right = min(x + width + gap + RING, self.window.winfo_width())
        bottom = min(y + height + gap + RING, self.window.winfo_height())
        color = self.app.themed(self.ring_color)
        for side, (at_x, at_y, wide, high) in zip(self.ring, (
            (left, top, right - left, RING), (left, bottom - RING, right - left, RING),
            (left, top, RING, bottom - top), (right - RING, top, RING, bottom - top),
        )):
            side.configure(bg=color)
            side.place(x=at_x, y=at_y, width=wide, height=high)
            side.lift()

    def tick(self):
        self.job = self.app.after(CHECK_INTERVAL, self.tick)
        self.check()

    def check(self):
        """Keep the frame on its control, which may move, vanish or lose the focus."""
        if self.control is None:
            return
        if not is_shown(self.window):
            self.hide()
            return
        focused = self.focused_control(self.window)
        if is_shown(self.control):
            if focused is self.control:
                self.draw_ring()
            elif focused is not None:
                self.control = focused
                self.show()
            else:
                self.hide()
        elif focused is not None and focused is not self.control and is_shown(focused):
            self.control = focused
            self.show()
        else:
            self.recover()

    def recover(self):
        """Focus what replaced a control that is gone: a new panel, or a new list of files."""
        self.window.update_idletasks()
        controls = []
        body = self.app.panel_body
        if self.window is self.app and body is not self.panel_body and (
            body is not None and is_shown(body)
        ):
            controls = self.controls(body)
        if controls:
            self.focus(controls[0])
            return
        controls = self.controls(self.window)
        if controls:
            self.focus(controls[min(self.place, len(controls) - 1)])
        else:
            self.hide()

    def remove_ring(self):
        for side in self.ring:
            try:
                side.destroy()
            except tk.TclError:
                pass
        self.ring = []

    def hide(self):
        self.hide_tip()
        self.control = None
        self.remove_ring()
        if self.job is not None:
            self.app.after_cancel(self.job)
            self.job = None
