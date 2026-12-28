"""Search bar: find text in the open PDF and step through the matches."""

import time
import tkinter as tk

import customtkinter as ctk
from PIL import Image, ImageChops

from text_search import find_on_page, fold, fold_page
from ui_icons import icon


MAX_MATCHES = 2000
TYPING_PAUSE = 180
SLICE_SECONDS = 0.025
BAR_CLEARANCE = 80
MATCH_COLOR = (255, 214, 79)


def tint(picture, rects, scale, color):
    """Colour areas of a page picture like a highlighter, below the text."""
    for rect in rects:
        box = (
            max(round(rect.x0 * scale) - 1, 0), max(round(rect.y0 * scale), 0),
            min(round(rect.x1 * scale) + 1, picture.width),
            min(round(rect.y1 * scale), picture.height),
        )
        if box[0] < box[2] and box[1] < box[3]:
            part = picture.crop(box)
            picture.paste(ImageChops.multiply(part, Image.new("RGB", part.size, color)), box)


class TextSearch:
    """Search half of the window; expects the preview of ``PDFEditorApp``."""

    def build_search(self, parent, style):
        self.search_open = False
        self.search_query = ""
        self.search_matches = []  # (page index, rectangles)
        self.search_index = None
        self.search_anchor = 0
        self.search_next_page = None  # The next page to scan, or None when finished.
        self.search_found_text = False
        self.search_cache = {}
        self.search_job = None

        self.search_bar = ctk.CTkFrame(
            parent, corner_radius=8, fg_color=style.BAR, border_width=1, border_color=style.LINE
        )
        self.search_text = tk.StringVar(self)
        self.search_entry = ctk.CTkEntry(
            self.search_bar, textvariable=self.search_text, width=190, height=36, corner_radius=6,
            font=style.font(14), fg_color=style.BAR, text_color=style.INK,
            border_color=style.MUTED, border_width=1,
        )
        self.search_entry.pack(side="left", padx=(8, 6), pady=7)
        self.search_status = ctk.CTkLabel(
            self.search_bar, text="", width=92, font=style.font(13), text_color=style.MUTED
        )
        self.search_status.pack(side="left")
        self.search_buttons = []
        for icon_name, hint, command in (
            ("up", "Previous match (Shift+Enter)", lambda: self.step_match(-1)),
            ("down", "Next match (Enter)", lambda: self.step_match(1)),
            ("close", "Close search (Esc)", self.close_search),
        ):
            button = style.plain_button(
                self.search_bar, "", command, width=32, height=34,
                image=icon(icon_name, 18, *style.INK),
            )
            button.pack(side="left", padx=(0, 8 if icon_name == "close" else 0))
            style.Tooltip(button, hint)
            if icon_name != "close":
                self.search_buttons.append((button, icon_name))

        self.search_text.trace_add("write", self.on_search_typed)
        self.search_entry.bind("<Return>", lambda _event: self.step_match(1))
        self.search_entry.bind("<Shift-Return>", lambda _event: self.step_match(-1))

    def can_search(self):
        return self.pdf_document is not None and self.screen not in ("start", "files")

    def open_search(self):
        if not self.can_search():
            return
        self.finish_text()
        if not self.search_open:
            self.search_open = True
            self.search_anchor = self.current_page_index
            self.search_bar.place(relx=1.0, x=-28, y=12, anchor="ne")
            self.search_bar.lift()
            self.start_search()
        self.search_entry.focus_set()
        self.search_entry.select_range(0, "end")

    def close_search(self):
        if not self.search_open:
            return
        self.cancel_search_job()
        self.search_open = False
        self.search_bar.place_forget()
        self.search_index = None
        self.search_next_page = None
        self.clear_matches()
        self.preview_canvas.focus_set()

    def clear_matches(self):
        matches, self.search_matches = self.search_matches, []
        self.preview_canvas.delete("search_current")
        self.redraw_matches(matches)

    def forget_search(self):
        """Drop everything that belongs to a document that is being closed."""
        self.close_search()
        self.search_cache = {}

    def cancel_search_job(self):
        if self.search_job is not None:
            self.after_cancel(self.search_job)
            self.search_job = None

    # Finding

    def on_search_typed(self, *_args):
        if self.search_open:
            self.cancel_search_job()
            self.search_job = self.after(TYPING_PAUSE, self.start_search)

    def start_search(self, keep_position=False):
        """Search from the first page. *keep_position* stays at the match being shown."""
        self.cancel_search_job()
        self.search_query = self.search_text.get()
        self.clear_matches()
        self.search_found_text = False
        if not keep_position:
            self.search_index = None
        self.search_next_page = 0 if fold(self.search_query)[0].strip() else None
        if self.search_next_page is None:
            self.search_index = None
        else:
            self.search_job = self.after(1, self.search_more_pages)
        self.update_search_status()

    def search_more_pages(self):
        """Scan pages for a moment and continue later, so the window keeps responding."""
        self.search_job = None
        if self.pdf_document is None or self.search_next_page is None:
            return
        needle = fold(self.search_query)[0].strip()
        deadline = time.perf_counter() + SLICE_SECONDS
        first_new = len(self.search_matches)
        while time.perf_counter() < deadline:
            page_index = self.search_next_page
            if page_index >= self.pdf_document.page_count or first_new >= MAX_MATCHES:
                self.search_next_page = None
                break
            page = self.pdf_document[page_index]
            text = self.search_cache.get(page_index)
            if text is None:
                text = self.search_cache[page_index] = fold_page(page)
            self.search_found_text = self.search_found_text or bool(text.strip())
            if needle in text:
                room = MAX_MATCHES - len(self.search_matches)
                self.search_matches += [
                    (page_index, rects) for rects in find_on_page(page, needle)[:room]
                ]
            self.search_next_page += 1
            if len(self.search_matches) >= MAX_MATCHES:
                self.search_next_page = None
                break

        self.choose_first_match()
        self.redraw_matches(self.search_matches[first_new:])
        self.draw_current_match()
        self.update_search_status()
        if self.search_next_page is not None:
            self.search_job = self.after(1, self.search_more_pages)

    def choose_first_match(self):
        """Show the first match from the page being read onwards, or else the first of all."""
        if not self.search_matches:
            if self.search_next_page is None:
                self.search_index = None
            return
        if self.search_index is not None:
            if self.search_next_page is None:
                self.search_index = min(self.search_index, len(self.search_matches) - 1)
            return
        index = next(
            (index for index, (page_index, _rects) in enumerate(self.search_matches)
             if page_index >= self.search_anchor),
            0 if self.search_next_page is None else None,
        )
        if index is not None:
            self.show_match(index)

    def step_match(self, step):
        if self.search_text.get() != self.search_query:
            # Enter was pressed before the pause that starts a search.
            self.start_search()
        elif self.search_matches:
            index = -1 if self.search_index is None else self.search_index
            self.show_match((index + step) % len(self.search_matches))
        return "break"

    def search_document_changed(self, page_index=None):
        """Search again after an edit to one page, or to all when it is None."""
        if page_index is None:
            self.search_cache = {}
        else:
            self.search_cache.pop(page_index, None)
        if self.search_open:
            self.start_search(keep_position=True)

    # Showing

    def show_match(self, index):
        self.search_index = index
        page_index, rects = self.search_matches[index]
        self.search_anchor = page_index
        canvas = self.preview_canvas
        _x0, y0, _x1, y1 = self.canvas_box(page_index, rects[0])
        top, bottom = self.view_range()
        self.pinned_page = page_index
        if y0 < top + BAR_CLEARANCE or y1 > bottom - 20:
            total = float(canvas.cget("scrollregion").split()[3])
            canvas.yview_moveto((y0 - (bottom - top) * 0.4) / total)
        self.update_current_page_from_scroll()
        self.draw_current_match()
        self.update_search_status()

    def tint_matches(self, picture, page_index):
        rects = [
            rect for match_page, match_rects in self.search_matches if match_page == page_index
            for rect in match_rects
        ]
        if rects:
            scale = picture.width / self.pdf_document[page_index].rect.width
            tint(picture, rects, scale, MATCH_COLOR)

    def redraw_matches(self, matches):
        """Draw the pages of some matches again, now or when they come into view."""
        for page_index in {page_index for page_index, _rects in matches}:
            self.preview_images.pop(page_index, None)
        self.draw_visible_pages()

    def draw_current_match(self):
        self.preview_canvas.delete("search_current")
        if self.search_index is None or self.search_index >= len(self.search_matches):
            return
        page_index, rects = self.search_matches[self.search_index]
        if page_index >= len(self.page_layouts):
            return
        for rect in rects:
            x0, y0, x1, y1 = self.canvas_box(page_index, rect)
            self.preview_canvas.create_rectangle(
                x0 - 3, y0 - 2, x1 + 3, y1 + 2, outline="#B84A00", width=2,
                tags=("search_current",),
            )

    def update_search_status(self):
        count, scanning = len(self.search_matches), self.search_next_page is not None
        if count:
            total = f"{count}+" if count >= MAX_MATCHES else str(count)
            position = "" if self.search_index is None else f"{self.search_index + 1} of "
            text = position + total + ("\u2026" if scanning else "")
        elif scanning:
            text = "Searching\u2026"
        elif not fold(self.search_query)[0].strip():
            text = ""
        else:
            text = "No matches" if self.search_found_text else "No text (scan?)"
        self.search_status.configure(text=text)
        for button, icon_name in self.search_buttons:
            button.configure(
                state="normal" if count else "disabled",
                image=icon(icon_name, 18, *(self.style.INK if count else self.style.LINE)),
            )
