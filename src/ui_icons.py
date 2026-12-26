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
    elif name == "copy":
        box(8, 8, 21, 21)
        line((5, 16), (3, 16), (3, 3), (16, 3), (16, 5))
    elif name == "save":
        line((12, 3), (12, 15))
        line((7, 10), (12, 15), (17, 10))
        line((4, 16), (4, 21), (20, 21), (20, 16))
    else:
        raise ValueError(f"Unknown icon: {name}")
    return image


@lru_cache(maxsize=64)
def icon(name, size=18, light="#475569", dark="#cbd5e1"):
    """Return an image that follows CustomTkinter's appearance mode and scaling."""
    return ctk.CTkImage(light_image=draw_icon(name, light), dark_image=draw_icon(name, dark),
                        size=(size, size))
