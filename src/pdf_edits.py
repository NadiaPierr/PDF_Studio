"""Edits to an open PDF: markup, text, shapes, pictures and pages, with undo.

Everything added here is a standard PDF annotation, so it stays movable and
removable after saving, also in other PDF programs.

Positions are given and returned in "view" points: the page as the reader sees
it, after its rotation, with the origin at the top left.
"""

from contextlib import contextmanager
from io import BytesIO
import os
from pathlib import Path
import tempfile

import fitz
from PIL import Image, ImageOps

import form_fields
import text_layer


MARKUP_KINDS = {"Highlight", "Underline", "StrikeOut", "Squiggly"}
BOX_KINDS = {"Square", "Circle"}
MOVABLE_KINDS = BOX_KINDS | {"FreeText", "Stamp", "Ink", "Line"}
RESIZABLE_KINDS = BOX_KINDS | {"Stamp"}
SIGNATURE_BOX = (150, 60)  # Largest width and height of a new signature, in points.

MAX_UNDO_STEPS = 50
MAX_UNDO_BYTES = 400 * 1024 * 1024
MIN_TEXT_WIDTH = 150


def line_width(annot):
    """Return the outline width; some annotations do not state one."""
    width = (annot.border or {}).get("width", -1)
    return width if width >= 0 else 1


class PdfEdits:
    """An open document and the snapshots that undo and redo move between.

    The document lives in memory, so its file is never locked and can be
    replaced when saving.
    """

    def __init__(self, data, password=""):
        self.password = password
        self.document = self.open_snapshot(data)
        self.snapshots = [data]
        # The page each snapshot changed, or None when it changed several.
        self.changed_pages = [None]
        self.position = 0
        self.saved = data

    def open_snapshot(self, data):
        document = fitz.open(stream=data, filetype="pdf")
        if document.needs_pass and not document.authenticate(self.password):
            document.close()
            raise ValueError("The password is not correct.")
        return document

    # History

    @property
    def has_changes(self):
        return self.snapshots[self.position] is not self.saved

    @property
    def can_undo(self):
        return self.position > 0

    @property
    def can_redo(self):
        return self.position < len(self.snapshots) - 1

    def undo(self):
        """Take one step back and return the page it changed, or None for all."""
        page_index = self.changed_pages[self.position]
        self.restore(self.position - 1)
        return page_index

    def redo(self):
        self.restore(self.position + 1)
        return self.changed_pages[self.position]

    def restore(self, position):
        document = self.open_snapshot(self.snapshots[position])
        self.document.close()
        self.document = document
        self.position = position

    @contextmanager
    def step(self, page_index=None):
        """Record one undoable step, or put the document back if it fails."""
        try:
            yield
            # The default would strip the protection of a protected PDF.
            data = self.document.tobytes(encryption=fitz.PDF_ENCRYPT_KEEP)
        except Exception:
            self.restore(self.position)
            raise
        self.snapshots[self.position + 1:] = [data]
        self.changed_pages[self.position + 1:] = [page_index]
        while len(self.snapshots) > 2 and (
            len(self.snapshots) > MAX_UNDO_STEPS + 1
            or sum(map(len, self.snapshots)) > MAX_UNDO_BYTES
        ):
            del self.snapshots[0], self.changed_pages[0]
        self.position = len(self.snapshots) - 1

    def save(self, path):
        """Write the document in one move, so a failure never damages the file."""
        path = Path(path)
        snapshot = self.snapshots[self.position]
        # Clean-up renumbers objects, so it is done on a copy.
        with self.open_snapshot(snapshot) as copy:
            data = copy.tobytes(garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_KEEP)
        handle, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(handle, "wb") as file:
                file.write(data)
            os.replace(temporary, path)
        except OSError:
            Path(temporary).unlink(missing_ok=True)
            raise
        self.saved = snapshot

    # Finding annotations

    def items(self, page_index):
        """Describe the annotations of a page, in drawing order."""
        page = self.document[page_index]
        return [
            {
                "xref": annot.xref,
                "kind": annot.type[1],
                "rect": (annot.rect * page.rotation_matrix).normalize(),
            }
            for annot in page.annots()
            if annot.type[1] != "Popup"
        ]

    def item(self, page_index, xref):
        return next((item for item in self.items(page_index) if item["xref"] == xref), None)

    def item_at(self, page_index, x, y, tolerance=3):
        """Return the smallest annotation at a position, so none gets covered up."""
        point = fitz.Point(x, y)
        margin = (-tolerance, -tolerance, tolerance, tolerance)
        found = [
            item for item in self.items(page_index)
            if (item["rect"] + margin).contains(point) and (
                item["kind"] not in MARKUP_KINDS
                # The box around several marked lines also covers text that is not marked.
                or any(area.contains(point) for area in self._marked_areas(page_index, item))
            )
        ]
        return min(found, key=lambda item: item["rect"].get_area(), default=None)

    def _marked_areas(self, page_index, item):
        page = self.document[page_index]
        corners = page.load_annot(item["xref"]).vertices or []
        areas = []
        for start in range(0, len(corners) - 3, 4):
            area = fitz.Rect(fitz.Quad(corners[start:start + 4]).rect)
            areas.append((area * page.rotation_matrix).normalize())
        return areas or [item["rect"]]

    def text_of(self, page_index, xref):
        """Return the text, size and colour of a text box."""
        page = self.document[page_index]
        annot = page.load_annot(xref)
        size, color = 12.0, (0.0, 0.0, 0.0)
        # The appearance string looks like "1 0 0 rg /Helv 12 Tf".
        parts = self.document.xref_get_key(xref, "DA")[1].split()
        try:
            if "Tf" in parts:
                size = float(parts[parts.index("Tf") - 1]) or size
            if "rg" in parts:
                at = parts.index("rg")
                color = tuple(float(part) for part in parts[at - 3:at])
            elif "g" in parts:
                color = (float(parts[parts.index("g") - 1]),) * 3
        except ValueError:
            pass
        text = annot.info["content"].replace("\r\n", "\n").replace("\r", "\n")
        return text, size, color

    def style_of(self, page_index, xref):
        """Return the colour and the text size or line width of an annotation."""
        # An annotation is only usable while its page is referenced.
        page = self.document[page_index]
        annot = page.load_annot(xref)
        if annot.type[1] == "FreeText":
            return self.text_of(page_index, xref)[:0:-1]
        color = () if annot.type[1] == "Stamp" else annot.colors.get("stroke") or ()
        return tuple(color), line_width(annot)

    # Adding annotations. Each returns the xref of what it added.

    @contextmanager
    def upright(self, page_index):
        """Yield a page without rotation, its old rotation and the view-to-page matrix."""
        page = self.document[page_index]
        rotation, matrix = page.rotation, page.derotation_matrix
        page.set_rotation(0)
        try:
            yield page, rotation, matrix
        finally:
            page.set_rotation(rotation)

    def add_markup(self, page_index, kind, rects, color):
        """Highlight, underline or strike out text. *rects* are unrotated text lines."""
        with self.step(page_index), self.upright(page_index) as (page, _rotation, _matrix):
            add = {
                "highlight": page.add_highlight_annot,
                "underline": page.add_underline_annot,
                "strikeout": page.add_strikeout_annot,
            }[kind]
            annot = add(quads=[fitz.Rect(rect).quad for rect in rects])
            annot.set_colors(stroke=color)
            annot.update()
            return annot.xref

    def add_shape(self, page_index, kind, start, end, color, width):
        """Add a "line", "arrow", "rectangle" or "ellipse" between two points."""
        with self.step(page_index), self.upright(page_index) as (page, _rotation, matrix):
            start, end = fitz.Point(start) * matrix, fitz.Point(end) * matrix
            colors = {"stroke": color}
            if kind in ("line", "arrow"):
                annot = page.add_line_annot(start, end)
                if kind == "arrow":
                    annot.set_line_ends(fitz.PDF_ANNOT_LE_NONE, fitz.PDF_ANNOT_LE_CLOSED_ARROW)
                    colors["fill"] = color
            else:
                add = page.add_rect_annot if kind == "rectangle" else page.add_circle_annot
                annot = add(fitz.Rect(start, end).normalize())
            annot.set_border(width=width)
            annot.set_colors(**colors)
            annot.update()
            return annot.xref

    def add_drawing(self, page_index, points, color, width):
        with self.step(page_index), self.upright(page_index) as (page, _rotation, matrix):
            return self._add_ink(
                page, [[fitz.Point(point) * matrix for point in points]], color, width
            ).xref

    @staticmethod
    def _add_ink(page, strokes, color, width):
        annot = page.add_ink_annot([[tuple(point) for point in stroke] for stroke in strokes])
        annot.set_border(width=width)
        annot.set_colors(stroke=color)
        annot.update()
        return annot

    def add_text(self, page_index, position, text, size, color):
        with self.step(page_index):
            return self._add_text(page_index, position, text, size, color)

    def replace_text(self, page_index, xref, text, size, color):
        """Change a text box in place. Empty text removes it."""
        with self.step(page_index):
            corner = self.item(page_index, xref)["rect"].tl
            page = self.document[page_index]
            page.delete_annot(page.load_annot(xref))
            if text.strip():
                return self._add_text(page_index, corner, text, size, color)
            return None

    def _add_text(self, page_index, position, text, size, color):
        text = text.rstrip()
        view = self.document[page_index].rect
        x, y = position
        width = max(view.width - x - 6, min(MIN_TEXT_WIDTH, view.width))

        with self.upright(page_index) as (page, rotation, matrix):
            def place(box):
                return page.add_freetext_annot(
                    (box * matrix).normalize(), text, fontsize=size, fontname="helv",
                    text_color=color, rotate=rotation,
                )

            # Lay the text out in a tall box first to learn how much room it takes.
            draft = place(fitz.Rect(x, y, x + width, y + 20 * view.height))
            used = fitz.Rect()
            for word in draft.get_text("words"):
                used |= fitz.Rect(word[:4])
            page.delete_annot(draft)
            used = (used * ~matrix).normalize()
            width = min(used.x1 - x + size * 0.6, width)
            height = used.y1 - y + size * 0.3

            x = max(min(x, view.width - width), 0)
            y = max(min(y, view.height - height), 0)
            return place(fitz.Rect(x, y, x + width, y + height)).xref

    def add_image(self, page_index, image_path):
        """Add a picture in the middle of the page, at most half as large as it."""
        with Image.open(image_path) as image:
            image = ImageOps.exif_transpose(image).convert("RGBA")
        view = self.document[page_index].rect
        scale = min(view.width / 2 / image.width, view.height / 2 / image.height, 0.75)
        width, height = image.width * scale, image.height * scale
        left, top = (view.width - width) / 2, (view.height - height) / 2
        return self._add_picture(
            page_index, image, fitz.Rect(left, top, left + width, top + height)
        )

    def add_text_layer(self, pages):
        """Put invisible text on scanned pages: {page index: lines of (word, corners)}."""
        with self.step():
            font = text_layer.add_font(self.document)
            for page_index, lines in pages.items():
                with self.upright(page_index) as (page, _rotation, matrix):
                    text_layer.write_lines(page, lines, matrix, font)

    def signature_rect(self, page_index, size, center):
        """Return where a signature goes: about 5 cm wide and completely on the page."""
        view = self.document[page_index].rect
        scale = min(
            SIGNATURE_BOX[0] / size[0], SIGNATURE_BOX[1] / size[1],
            view.width / size[0], view.height / size[1],
        )
        width, height = size[0] * scale, size[1] * scale
        left = min(max(center[0] - width / 2, 0), view.width - width)
        top = min(max(center[1] - height / 2, 0), view.height - height)
        return fitz.Rect(left, top, left + width, top + height)

    def add_signature(self, page_index, image, center):
        rect = self.signature_rect(page_index, image.size, center)
        return self._add_picture(page_index, image, rect)

    def _add_picture(self, page_index, image, rect):
        with self.step(page_index), self.upright(page_index) as (page, rotation, matrix):
            buffer = BytesIO()
            # Turned against the page, the picture looks upright to the reader.
            image.rotate(rotation, expand=True).save(buffer, format="PNG")
            return page.add_stamp_annot((rect * matrix).normalize(), stamp=buffer.getvalue()).xref

    # Changing annotations. Each returns the xref, which can be a new one.

    def move(self, page_index, xref, dx, dy):
        with self.step(page_index), self.upright(page_index) as (page, _rotation, matrix):
            shift = fitz.Point(dx, dy) * matrix - fitz.Point(0, 0) * matrix
            annot = page.load_annot(xref)
            if annot.type[1] in ("Ink", "Line"):
                return self._redraw_moved(page, annot, shift).xref
            self._set_box(annot, annot.rect + (shift.x, shift.y, shift.x, shift.y))
            return xref

    @staticmethod
    def _redraw_moved(page, annot, shift):
        """Ink and lines have no box to move, so draw them again elsewhere."""
        width, colors = line_width(annot), annot.colors
        opacity, info, ends = annot.opacity, annot.info, annot.line_ends
        if annot.type[1] == "Ink":
            strokes = [
                [fitz.Point(point) + shift for point in stroke] for stroke in annot.vertices
            ]
            moved = page.add_ink_annot([[tuple(point) for point in stroke] for stroke in strokes])
        else:
            start, end = annot.vertices
            moved = page.add_line_annot(fitz.Point(start) + shift, fitz.Point(end) + shift)
            moved.set_line_ends(*ends)
        moved.set_border(width=width)
        moved.set_colors(stroke=colors["stroke"], fill=colors["fill"] or None)
        moved.set_info(info)
        if 0 <= opacity < 1:
            moved.set_opacity(opacity)
        moved.update()
        page.delete_annot(annot)
        return moved

    @staticmethod
    def _set_box(annot, box):
        if annot.type[1] in BOX_KINDS:
            # The reported box includes half the outline; the stored one does not.
            half = line_width(annot) / 2
            box = box + (half, half, -half, -half)
        annot.set_rect(box)
        if annot.type[1] in BOX_KINDS:
            annot.update()

    def resize(self, page_index, xref, rect):
        with self.step(page_index), self.upright(page_index) as (page, _rotation, matrix):
            self._set_box(page.load_annot(xref), (fitz.Rect(rect) * matrix).normalize())
            return xref

    def restyle(self, page_index, xref, color=None, size=None):
        """Change the colour, or the text size or line width, of an annotation."""
        kind = self.item(page_index, xref)["kind"]
        if kind == "FreeText":
            text, old_size, old_color = self.text_of(page_index, xref)
            return self.replace_text(page_index, xref, text, size or old_size, color or old_color)
        if kind == "Stamp" or (kind in MARKUP_KINDS and color is None):
            return xref
        with self.step(page_index), self.upright(page_index) as (page, _rotation, _matrix):
            annot = page.load_annot(xref)
            if color is not None:
                filled = kind == "Line" and annot.colors["fill"]
                annot.set_colors(stroke=color, fill=color if filled else None)
            if size is not None:
                annot.set_border(width=size)
            annot.update()
            return xref

    def delete(self, page_index, xref):
        with self.step(page_index):
            page = self.document[page_index]
            page.delete_annot(page.load_annot(xref))

    # Form fields

    def fields(self, page_index):
        """Describe the form fields of a page that can be filled in."""
        return form_fields.page_fields(self.document, page_index)

    def fill_field(self, page_index, field, value):
        with self.step(None if field["shared"] else page_index):
            form_fields.fill(self.document, page_index, field["xref"], value)

    # Pages

    def rotate_pages(self, pages):
        with self.step():
            for page_index in pages:
                page = self.document[page_index]
                page.set_rotation((page.rotation + 90) % 360)

    def move_pages(self, pages, gap):
        """Bring pages together in a gap, 0 being before the first. Return their new places."""
        pages = sorted(set(pages))
        before = [page for page in pages if page < gap]
        after = [page for page in pages if page >= gap]
        # In this order, no move changes the number of a page that still has to move.
        moves = [(page, gap - done) for done, page in enumerate(reversed(before))]
        moves += [(page, gap + done) for done, page in enumerate(after)]
        with self.step():
            count = self.document.page_count
            for page, target in moves:
                if target not in (page, page + 1):
                    self.document.move_page(page, target if target < count else -1)
        first = gap - len(before)
        return list(range(first, first + len(pages)))

    def delete_pages(self, pages):
        with self.step():
            self.document.delete_pages(sorted(set(pages)))
