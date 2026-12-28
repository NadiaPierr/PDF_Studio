"""Page thumbnails: jump to, select, reorder, rotate, extract and delete pages."""

import tkinter as tk
from types import SimpleNamespace

import customtkinter as ctk
from PIL import ImageTk

from ui_icons import icon


SIDEBAR_WIDTH = 158
THUMB_WIDTH, THUMB_HEIGHT = 100, 132
TOP_MARGIN, NUMBER_HEIGHT, GAP = 14, 24, 10
DRAG_THRESHOLD = 5
SCROLL_ZONE = 32
SHIFT, CONTROL = 0x0001, 0x0004


def thumbnail_layout(page_sizes, sidebar_width, scale=1.0):
    """Return the (x, y, width, height) of each thumbnail, one below the other."""
    boxes = []
    y = TOP_MARGIN * scale
    for page_width, page_height in page_sizes:
        zoom = min(THUMB_WIDTH / page_width, THUMB_HEIGHT / page_height) * scale
        width, height = max(round(page_width * zoom), 1), max(round(page_height * zoom), 1)
        boxes.append((round((sidebar_width - width) / 2), round(y), width, height))
        y += height + (NUMBER_HEIGHT + GAP) * scale
    return boxes


def gap_at(boxes, y):
    """Return the gap nearest to *y*: 0 is before the first page."""
    return sum(y > top + height / 2 for _x, top, _width, height in boxes)


class PageThumbnails:
    """Sidebar half of the window; expects the editing methods of ``EditToolbar``."""

    def build_thumbnails(self, parent, style):
        self.thumbs_open = self.settings["thumbnails"]
        self.thumbs_stale = True
        self.thumb_boxes = []
        self.thumb_photos = {}
        self.thumb_job = None
        self.thumb_drag = None
        self.thumb_current = None
        # Pages selected together; empty while only the page being read counts.
        self.thumb_picks = set()
        self.pick_anchor = None

        self.thumbs = ctk.CTkFrame(
            parent, width=SIDEBAR_WIDTH, corner_radius=0, fg_color=style.BAR
        )
        self.thumbs.grid(row=0, column=0, sticky="ns")
        self.thumbs.pack_propagate(False)
        ctk.CTkFrame(self.thumbs, width=1, corner_radius=0, fg_color=style.LINE).pack(
            side="right", fill="y"
        )
        scrollbar = ctk.CTkScrollbar(
            self.thumbs, orientation="vertical", width=14, button_color=style.LINE,
            button_hover_color=style.MUTED,
        )
        scrollbar.pack(side="right", fill="y")
        canvas = tk.Canvas(self.thumbs, bd=0, highlightthickness=0, bg=self.themed(style.BAR))
        canvas.pack(side="left", fill="both", expand=True)
        self.thumb_canvas = canvas
        scrollbar.configure(command=canvas.yview)

        def on_scroll(first, last):
            scrollbar.set(first, last)
            self.queue_thumbnails()

        canvas.configure(yscrollcommand=on_scroll, yscrollincrement=20)
        canvas.bind("<Configure>", self.on_thumbs_resized)
        canvas.bind("<MouseWheel>", self.on_thumb_wheel)
        canvas.bind("<ButtonPress-1>", self.on_thumb_press)
        canvas.bind("<B1-Motion>", self.on_thumb_drag)
        canvas.bind("<ButtonRelease-1>", self.on_thumb_release)
        canvas.bind("<Button-3>", self.on_thumb_menu)
        for key, step in (("<Up>", -1), ("<Down>", 1), ("<Prior>", -1), ("<Next>", 1)):
            canvas.bind(key, lambda _event, step=step: self.step_page(step))
        for key, step in (("<Shift-Up>", -1), ("<Shift-Down>", 1)):
            canvas.bind(key, lambda _event, step=step: self.extend_selection(step))
        canvas.bind("<Delete>", self.on_thumb_delete)
        for key in ("<App>", "<Shift-F10>"):
            canvas.bind(key, self.on_thumb_menu_key)
        canvas.keyboard_stop = True

    # Showing

    def toggle_thumbnails(self):
        self.thumbs_open = not self.thumbs_open
        self.settings.update(thumbnails=self.thumbs_open)
        # A selection that is not visible would make the buttons surprising.
        self.pick_pages(())
        self.refresh_thumbnails()

    def refresh_thumbnails(self, stale=False):
        """Show or hide the sidebar and rebuild it if the pages changed."""
        self.thumbs_stale = self.thumbs_stale or stale
        available = self.pdf_document is not None and self.screen not in ("start", "files")
        style = self.style
        if available:
            self.thumbs_button.pack(side="left", before=self.home_button)
        else:
            self.thumbs_button.pack_forget()
        self.thumbs_button.configure(
            image=icon("thumbnails", 20, *(style.ACCENT if self.thumbs_open else style.INK)),
            fg_color=style.TINT if self.thumbs_open else "transparent",
        )
        if not available or not self.thumbs_open:
            self.thumbs.grid_remove()
            return
        self.thumbs.grid()
        if self.thumbs_stale:
            self.rebuild_thumbnails()

    def clear_thumbnails(self):
        self.cancel_thumb_drag()
        if self.thumb_job is not None:
            self.after_cancel(self.thumb_job)
            self.thumb_job = None
        self.thumb_canvas.delete("all")
        self.thumb_boxes = []
        self.thumb_photos = {}
        self.thumb_current = None
        self.thumb_picks = set()
        self.pick_anchor = None
        self.thumbs_stale = True

    def rebuild_thumbnails(self):
        """Lay out a blank sheet for every page; pictures follow as they come into view."""
        canvas, style = self.thumb_canvas, self.style
        position = canvas.yview()[0] if self.thumb_boxes else 0
        picked, anchor = self.thumb_picks, self.pick_anchor
        self.clear_thumbnails()
        self.thumbs_stale = False
        canvas.configure(bg=self.themed(style.BAR))
        scale = ctk.ScalingTracker.get_window_scaling(self)
        width = canvas.winfo_width()
        if width <= 1:
            width = round((SIDEBAR_WIDTH - 15) * scale)
        sizes = [(page.rect.width, page.rect.height) for page in self.pdf_document]
        self.thumb_boxes = thumbnail_layout(sizes, width, scale)
        for index, (x, y, box_width, box_height) in enumerate(self.thumb_boxes):
            canvas.create_rectangle(
                x - 1, y - 1, x + box_width, y + box_height, fill="white",
                outline=self.themed(style.MUTED), tags=(f"sheet{index}",),
            )
            canvas.create_image(x, y, anchor="nw", tags=(f"image{index}",))
            canvas.create_text(
                width / 2, y + box_height + NUMBER_HEIGHT * scale / 2, text=str(index + 1),
                fill=self.themed(style.MUTED), font=("Segoe UI", 10), tags=(f"number{index}",),
            )
        _x, y, _width, height = self.thumb_boxes[-1]
        canvas.configure(scrollregion=(0, 0, width, y + height + (NUMBER_HEIGHT + GAP) * scale))
        canvas.yview_moveto(position)
        self.mark_current_thumbnail()
        self.pick_anchor = anchor
        self.pick_pages(page for page in picked if page < len(self.thumb_boxes))
        self.queue_thumbnails()

    def on_thumbs_resized(self, event):
        # The width only changes with the display scaling; the height reveals more pages.
        region = self.thumb_canvas.cget("scrollregion").split()
        if self.thumb_boxes and region and abs(float(region[2]) - event.width) > 1:
            self.rebuild_thumbnails()
        else:
            self.queue_thumbnails()

    def redraw_thumbnail(self, page_index):
        """Draw a page again after an edit to it."""
        self.thumb_photos.pop(page_index, None)
        self.queue_thumbnails()

    def queue_thumbnails(self):
        if self.thumb_job is None and self.thumb_boxes:
            self.thumb_job = self.after(10, self.render_next_thumbnail)

    def render_next_thumbnail(self):
        """Render one visible page at a time, so the window keeps responding."""
        self.thumb_job = None
        if self.thumbs_stale or self.pdf_document is None or not self.thumbs.winfo_ismapped():
            return
        canvas = self.thumb_canvas
        top = canvas.canvasy(0)
        bottom = top + canvas.winfo_height()
        for index, (_x, y, width, height) in enumerate(self.thumb_boxes):
            if y + height < top or index in self.thumb_photos:
                continue
            if y > bottom:
                return
            page = self.pdf_document.load_page(index)
            image = self.render_page_image(page, width / page.rect.width).resize((width, height))
            photo = ImageTk.PhotoImage(image)
            self.thumb_photos[index] = photo
            canvas.itemconfigure(f"image{index}", image=photo)
            self.queue_thumbnails()
            return

    def mark_current_thumbnail(self):
        """Outline the page being read and keep it in view."""
        current = self.current_page_index
        if self.thumbs_stale or current == self.thumb_current or current >= len(self.thumb_boxes):
            return
        canvas, style = self.thumb_canvas, self.style
        if self.thumb_current is not None:
            canvas.itemconfigure(
                f"number{self.thumb_current}", fill=self.themed(style.MUTED),
                font=("Segoe UI", 10),
            )
        self.thumb_current = current
        canvas.itemconfigure(
            f"number{current}", fill=self.themed(style.ACCENT), font=("Segoe UI Semibold", 10)
        )
        # Not "current": Tk uses that tag for the item under the pointer.
        canvas.delete("reading")
        x, y, width, height = self.thumb_boxes[current]
        canvas.create_rectangle(
            x - 4, y - 4, x + width + 3, y + height + 3, width=3,
            outline=self.themed(style.ACCENT), tags=("reading",),
        )
        if self.thumb_drag is None:
            top = canvas.canvasy(0)
            if y < top or y + height > top + canvas.winfo_height():
                total = float(canvas.cget("scrollregion").split()[3])
                canvas.yview_moveto((y - (canvas.winfo_height() - height) / 2) / total)

    # Selecting several pages

    def chosen_pages(self):
        """Return the pages an action applies to: the selected ones, or the one being read."""
        return sorted(self.thumb_picks) or [self.current_page_index]

    def pick_pages(self, pages):
        """Select pages together. A single one is simply the page being read."""
        pages = set(pages)
        self.thumb_picks = pages if len(pages) > 1 else set()
        canvas, style = self.thumb_canvas, self.style
        canvas.delete("picked")
        margin = NUMBER_HEIGHT * ctk.ScalingTracker.get_window_scaling(self)
        for index in self.thumb_picks:
            if index < len(self.thumb_boxes):
                _x, y, _width, height = self.thumb_boxes[index]
                canvas.create_rectangle(
                    6, y - 7, canvas.winfo_width() - 6, y + height + margin,
                    fill=self.themed(style.TINT), outline=self.themed(style.ACCENT),
                    tags=("picked",),
                )
        canvas.tag_lower("picked")
        self.show_page_number()

    def pick_with_keys(self, index, extend):
        """Handle a click with Shift, which selects a range, or with Ctrl, which adds."""
        if extend:
            anchor = self.current_page_index if self.pick_anchor is None else self.pick_anchor
            self.pick_anchor = anchor
            self.pick_pages(range(min(anchor, index), max(anchor, index) + 1))
            self.show_page(index)
            return
        pages = set(self.chosen_pages()) ^ {index}
        self.pick_anchor = index
        self.pick_pages(pages)
        if index in pages:
            self.show_page(index)
        elif len(pages) == 1:
            self.show_page(*pages)

    # Mouse and keyboard

    def thumbnail_at(self, event):
        y = self.thumb_canvas.canvasy(event.y)
        for index, (_x, top, _width, height) in enumerate(self.thumb_boxes):
            if top - 4 <= y <= top + height + NUMBER_HEIGHT:
                return index
        return None

    def on_thumb_wheel(self, event):
        self.thumb_canvas.yview_scroll(-4 if event.delta > 0 else 4, "units")
        return "break"

    def step_page(self, step):
        self.pick_pages(())
        self.pick_anchor = None
        self.show_page(self.current_page_index + step)
        return "break"

    def extend_selection(self, step):
        """Select one more or one less page with Shift and an arrow key."""
        page = self.current_page_index + step
        if 0 <= page < len(self.thumb_boxes):
            self.pick_with_keys(page, extend=True)
        return "break"

    def on_thumb_menu_key(self, _event):
        """Open the menu of the page being read with the menu key or Shift+F10."""
        if self.current_page_index < len(self.thumb_boxes):
            canvas = self.thumb_canvas
            x, y, width, height = self.thumb_boxes[self.current_page_index]
            x, y = x + width // 2, round(y + height / 2 - canvas.canvasy(0))
            self.on_thumb_menu(SimpleNamespace(
                x=x, y=y, x_root=canvas.winfo_rootx() + x, y_root=canvas.winfo_rooty() + y
            ))
        return "break"

    def on_thumb_delete(self, _event):
        self.delete_page()
        return "break"

    def on_thumb_press(self, event):
        self.thumb_canvas.focus_set()
        self.cancel_thumb_drag()
        index = self.thumbnail_at(event)
        if index is None:
            self.pick_pages(())
            return
        if event.state & (SHIFT | CONTROL):
            self.pick_with_keys(index, extend=bool(event.state & SHIFT))
            return
        # A press on a selected page may be the start of dragging all of them.
        grouped = index in self.thumb_picks
        if not grouped:
            self.pick_pages(())
        self.pick_anchor = index
        self.show_page(index)
        self.thumb_drag = {"page": index, "grouped": grouped, "origin": event.y, "y": event.y,
                           "gap": None, "job": None}

    def on_thumb_drag(self, event):
        drag = self.thumb_drag
        if drag is None or not self.can_edit():
            return
        drag["y"] = event.y
        if drag["gap"] is None and abs(event.y - drag["origin"]) < DRAG_THRESHOLD:
            return
        self.show_drop_position()
        if drag["job"] is None:
            drag["job"] = self.after(50, self.scroll_while_dragging)

    def show_drop_position(self):
        canvas, drag = self.thumb_canvas, self.thumb_drag
        gap = gap_at(self.thumb_boxes, canvas.canvasy(drag["y"]))
        drag["gap"] = gap
        if gap < len(self.thumb_boxes):
            y = self.thumb_boxes[gap][1] - 7
        else:
            _x, top, _width, height = self.thumb_boxes[-1]
            y = top + height + NUMBER_HEIGHT
        canvas.delete("drop")
        canvas.create_line(
            12, y, canvas.winfo_width() - 12, y, width=3, fill=self.themed(self.style.ACCENT),
            tags=("drop",),
        )
        canvas.configure(cursor="fleur")

    def scroll_while_dragging(self):
        """Keep scrolling while a page is held near the top or bottom edge."""
        drag = self.thumb_drag
        if drag is None:
            return
        if drag["y"] < SCROLL_ZONE:
            self.thumb_canvas.yview_scroll(-1, "units")
        elif drag["y"] > self.thumb_canvas.winfo_height() - SCROLL_ZONE:
            self.thumb_canvas.yview_scroll(1, "units")
        self.show_drop_position()
        drag["job"] = self.after(50, self.scroll_while_dragging)

    def cancel_thumb_drag(self):
        drag, self.thumb_drag = self.thumb_drag, None
        if drag is not None and drag["job"] is not None:
            self.after_cancel(drag["job"])
        self.thumb_canvas.delete("drop")
        self.thumb_canvas.configure(cursor="")
        return drag

    def on_thumb_release(self, _event):
        drag = self.cancel_thumb_drag()
        if drag is None:
            return
        if drag["gap"] is not None:
            self.move_pages_to(self.chosen_pages() if drag["grouped"] else [drag["page"]],
                               drag["gap"])
        elif drag["grouped"]:
            self.pick_pages(())

    def on_thumb_menu(self, event):
        index = self.thumbnail_at(event)
        if index is None or not self.can_edit():
            return
        if index not in self.thumb_picks:
            self.pick_pages(())
            self.pick_anchor = index
            self.show_page(index)
        pages, total = self.chosen_pages(), len(self.thumb_boxes)
        what = "page" if len(pages) == 1 else f"{len(pages)} pages"
        menu = tk.Menu(self, tearoff=False, font=("Segoe UI", 10))
        entries = (
            (f"Rotate {what}", self.rotate_page, True),
            ("Move up", lambda: self.move_pages_to(pages, pages[0] - 1), pages[0] > 0),
            ("Move down", lambda: self.move_pages_to(pages, pages[-1] + 2),
             pages[-1] < total - 1),
            (f"Extract {what}...", self.extract_chosen_pages, True),
            (f"Delete {what}", self.delete_page, len(pages) < total),
        )
        for label, command, enabled in entries:
            menu.add_command(
                label=label, command=command, state="normal" if enabled else "disabled"
            )
        menu.insert_separator(len(entries) - 1)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def extract_chosen_pages(self):
        """Save the selected pages, or the one being read, as a new PDF."""
        if self.can_edit():
            self.finish_text()
            self.split_pdf_pages(", ".join(str(page + 1) for page in self.chosen_pages()))

    def move_pages_to(self, pages, gap):
        """Bring pages together in a gap between pages, and follow them there."""
        together = pages[-1] - pages[0] == len(pages) - 1
        if not self.can_edit() or (together and pages[0] <= gap <= pages[-1] + 1):
            return
        self.finish_text()
        self.selected_item = None
        succeeded, places = self.apply_edit(None, self.edits.move_pages, pages, gap)
        if succeeded:
            self.pick_pages(places)
            self.pick_anchor = places[0]
            self.show_page(places[0])
