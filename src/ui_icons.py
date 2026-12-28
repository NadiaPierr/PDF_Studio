"""Small, theme-aware line icons for the desktop interface."""

from functools import lru_cache

import customtkinter as ctk
from PIL import Image, ImageDraw


def draw_icon(name, color):
    """Draw at four times the logical size to keep diagonal lines smooth."""
    scale = 4
    image = Image.new("RGBA", (24 * scale, 24 * scale))
    draw = ImageDraw.Draw(image)

    def line(*points):
        draw.line([(x * scale, y * scale) for x, y in points], fill=color,
                  width=2 * scale, joint="curve")

    def box(x0, y0, x1, y1, radius=2):
        draw.rounded_rectangle((x0 * scale, y0 * scale, x1 * scale, y1 * scale),
                               radius=radius * scale, outline=color, width=2 * scale)

    def circle(x0, y0, x1, y1):
        draw.ellipse((x0 * scale, y0 * scale, x1 * scale, y1 * scale),
                     outline=color, width=2 * scale)

    def document():
        line((6, 3), (14, 3), (19, 8), (19, 21), (5, 21), (5, 3), (6, 3))
        line((14, 3), (14, 8), (19, 8))

    if name == "folder":
        line((3, 19), (3, 5), (10, 5), (12, 8), (21, 8), (19, 19), (3, 19))
    elif name in {"document", "word", "pdf"}:
        document()
        if name == "word":
            line((7, 12), (9, 17), (12, 13), (15, 17), (17, 12))
        elif name == "pdf":
            line((8, 12), (15, 12))
            line((8, 16), (13, 16))
        else:
            line((8, 12), (16, 12))
            line((8, 16), (16, 16))
    elif name == "scan":
        line((3, 8), (3, 3), (8, 3))
        line((16, 3), (21, 3), (21, 8))
        line((3, 16), (3, 21), (8, 21))
        line((16, 21), (21, 21), (21, 16))
        line((7, 9), (17, 9))
        line((7, 13), (17, 13))
        line((7, 17), (13, 17))
    elif name == "image":
        box(3, 4, 21, 20)
        circle(7, 7, 11, 11)
        line((4, 17), (10, 12), (14, 16), (18, 11), (21, 14))
    elif name == "merge":
        box(3, 3, 10, 10)
        box(14, 3, 21, 10)
        line((6, 10), (6, 14), (12, 18), (18, 14), (18, 10))
        line((12, 18), (12, 22))
    elif name == "split":
        circle(3, 3, 10, 10)
        circle(3, 14, 10, 21)
        line((9, 9), (21, 17))
        line((9, 15), (21, 7))
    elif name == "text":
        line((4, 5), (20, 5))
        line((12, 5), (12, 20))
        line((8, 20), (16, 20))
    elif name == "create":
        document()
        line((9, 14), (15, 14))
        line((12, 11), (12, 17))
    elif name == "organize":
        box(3, 3, 10, 10)
        box(14, 3, 21, 10)
        box(3, 14, 10, 21)
        box(14, 14, 21, 21)
    elif name == "appearance":
        circle(3, 3, 21, 21)
        draw.pieslice((3 * scale, 3 * scale, 21 * scale, 21 * scale), 90, 270, fill=color)
    elif name in {"zoom_in", "zoom_out"}:
        circle(3, 3, 16, 16)
        line((15, 15), (21, 21))
        line((7, 9.5), (12, 9.5))
        if name == "zoom_in":
            line((9.5, 7), (9.5, 12))
    elif name == "fit":
        line((3, 8), (3, 3), (8, 3))
        line((16, 3), (21, 3), (21, 8))
        line((3, 16), (3, 21), (8, 21))
        line((16, 21), (21, 21), (21, 16))
        box(8, 7, 16, 17, 1)
    elif name == "close":
        line((6, 6), (18, 18))
        line((18, 6), (6, 18))
    elif name == "check":
        line((5, 12.5), (10, 17.5), (19, 7))
    elif name == "copy":
        box(8, 8, 21, 21)
        line((5, 16), (3, 16), (3, 3), (16, 3), (16, 5))
    elif name == "save":
        line((12, 3), (12, 15))
        line((7, 10), (12, 15), (17, 10))
        line((4, 16), (4, 21), (20, 21), (20, 16))
    elif name == "select":
        line((6, 3), (6, 18), (10, 14.5), (13, 21), (15.5, 20), (12.5, 13.5), (18, 13), (6, 3))
    elif name == "highlight":
        line((8, 12), (15, 4), (20, 8.5), (13, 16), (8, 12))
        line((8, 12), (7, 17), (13, 16))
        line((3, 21), (21, 21))
    elif name == "underline":
        line((7, 3), (7, 11))
        line((17, 3), (17, 11))
        draw.arc((6 * scale, 5 * scale, 18 * scale, 17 * scale), 0, 180, fill=color,
                 width=2 * scale)
        line((5, 21), (19, 21))
    elif name == "strikeout":
        line((6, 5), (18, 5))
        line((12, 5), (12, 20))
        line((3, 12), (21, 12))
    elif name == "pen":
        line((4, 20), (5, 15), (16, 4), (20, 8), (9, 19), (4, 20))
        line((13, 7), (17, 11))
    elif name == "signature":
        line((3, 15), (8, 5), (10, 5), (9, 12), (7, 17), (12, 11), (13, 15), (16, 12), (17, 15),
             (21, 13))
        line((3, 21), (21, 21))
    elif name == "line":
        line((4, 20), (20, 4))
    elif name == "arrow":
        line((4, 20), (20, 4))
        line((11, 4), (20, 4), (20, 13))
    elif name == "rectangle":
        box(3, 5, 21, 19, 1)
    elif name == "ellipse":
        circle(2, 5, 22, 19)
    elif name in {"undo", "redo"}:
        image_line = [(8, 4), (3, 9), (8, 14)]
        tail = [(3, 9), (15, 9)]
        mirror = name == "redo"
        for points in (image_line, tail, [(15, 19), (9, 19)]):
            line(*((24 - x if mirror else x, y) for x, y in points))
        bend = (4, 8, 14, 20) if mirror else (10, 8, 20, 20)
        draw.arc(tuple(value * scale for value in bend), *((90, 270) if mirror else (270, 90)),
                 fill=color, width=2 * scale)
    elif name == "rotate":
        draw.arc((4 * scale, 4 * scale, 20 * scale, 20 * scale), 0, 300, fill=color,
                 width=2 * scale)
        line((16, 1), (16, 6.5), (10.5, 6.5))
    elif name == "delete":
        line((4, 6), (20, 6))
        line((9, 6), (9, 3), (15, 3), (15, 6))
        line((6, 6), (7, 21), (17, 21), (18, 6))
        line((10, 10), (10, 17))
        line((14, 10), (14, 17))
    elif name == "panel":
        box(3, 4, 21, 20)
        line((14.5, 4), (14.5, 20))
    elif name == "thumbnails":
        box(3, 4, 21, 20)
        line((9.5, 4), (9.5, 20))
    elif name == "search":
        circle(3, 3, 16, 16)
        line((15, 15), (21, 21))
    elif name == "print":
        line((7, 9), (7, 3), (17, 3), (17, 9))
        line((7, 17), (3, 17), (3, 9), (21, 9), (21, 17), (17, 17))
        box(7, 14, 17, 21, 1)
    elif name == "up":
        line((5, 15), (12, 8), (19, 15))
    elif name == "down":
        line((5, 9), (12, 16), (19, 9))
    elif name == "delete_page":
        document()
        line((9, 12), (15, 18))
        line((15, 12), (9, 18))
    else:
        raise ValueError(f"Unknown icon: {name}")
    return image


@lru_cache(maxsize=128)
def icon(name, size=18, light="#475569", dark="#cbd5e1"):
    """Return an image that follows CustomTkinter's appearance mode and scaling."""
    return ctk.CTkImage(light_image=draw_icon(name, light), dark_image=draw_icon(name, dark),
                        size=(size, size))
