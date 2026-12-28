"""Make a signature with a transparent background and keep it for the next time."""

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps


MAX_SIDE = 1600
DETAIL = 4  # Pixels drawn for each pixel of the drawing area.


class NoSignatureFound(ValueError):
    """Raised for a picture in which no ink can be told from the paper."""


def smooth(points):
    """Round the corners of a stroke by cutting them twice."""
    for _ in range(2):
        if len(points) < 3:
            break
        cut = [points[0]]
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            cut.append((0.75 * x0 + 0.25 * x1, 0.75 * y0 + 0.25 * y1))
            cut.append((0.25 * x0 + 0.75 * x1, 0.25 * y0 + 0.75 * y1))
        points = [*cut, points[-1]]
    return points


def from_strokes(strokes, size, color, width):
    """Turn strokes, each a list of points in an area of *size*, into a picture."""
    mask = Image.new("L", (round(size[0] * DETAIL), round(size[1] * DETAIL)))
    pen = ImageDraw.Draw(mask)
    radius = width * DETAIL / 2
    for stroke in strokes:
        points = [(x * DETAIL, y * DETAIL) for x, y in smooth(stroke)]
        pen.line(points, fill=255, width=round(radius * 2), joint="curve")
        for x, y in points:
            pen.ellipse((x - radius, y - radius, x + radius, y + radius), fill=255)
    return trimmed(mask.resize((mask.width // 2, mask.height // 2), Image.LANCZOS), color)


def from_picture(path):
    """Read a signature from a picture, removing the paper behind it."""
    with Image.open(path) as image:
        image = ImageOps.exif_transpose(image)
        image.thumbnail((MAX_SIDE, MAX_SIDE))
        image = image.convert("RGBA")
    alpha = image.getchannel("A")
    if alpha.getextrema()[0] < 128:
        # Already cut out.
        box = alpha.point(lambda value: 255 * (value > 40)).getbbox()
        if box is None:
            raise NoSignatureFound
        return image.crop(box)

    gray = image.convert("L")
    # The brightness of the paper around each point, so that shadows are not taken for ink.
    small = gray.resize((max(gray.width // 8, 1), max(gray.height // 8, 1)), Image.BOX)
    paper = small.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(6))
    paper = np.asarray(paper.resize(gray.size, Image.BILINEAR), dtype=float)
    darkness = 1 - np.asarray(gray, dtype=float) / np.maximum(paper, 1)
    ink = darkness > 0.3
    if not 0.0002 < ink.mean() < 0.4:
        raise NoSignatureFound
    color = np.median(np.asarray(image)[..., :3][darkness >= np.quantile(darkness[ink], 0.5)], axis=0)
    strength = np.clip((darkness - 0.12) / 0.3, 0, 1) * 255
    return trimmed(Image.fromarray(strength.astype(np.uint8)), tuple(int(part) for part in color))


def trimmed(mask, color):
    """Fill the mask with one colour and cut away the empty margins."""
    # Specks of dust must not decide where the signature ends.
    solid = mask.filter(ImageFilter.MedianFilter(5)).point(lambda value: 255 * (value > 100))
    box = solid.getbbox()
    if box is None:
        raise NoSignatureFound
    margin = 4
    box = (max(box[0] - margin, 0), max(box[1] - margin, 0),
           min(box[2] + margin, mask.width), min(box[3] + margin, mask.height))
    mask = mask.crop(box)
    picture = Image.new("RGBA", mask.size, (*color, 255))
    picture.putalpha(mask)
    return picture


class SignatureStore:
    """The signature in use, and its file when the user wants it remembered."""

    def __init__(self, path):
        self.path = Path(path)
        self.picture = None
        try:
            with Image.open(self.path) as image:
                self.picture = image.convert("RGBA")
        except (OSError, ValueError):
            pass

    def keep(self, picture, remember):
        """Use a picture from now on. Raises OSError when it cannot be written."""
        self.picture = picture
        if remember:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            picture.save(self.path, format="PNG")
        else:
            self.path.unlink(missing_ok=True)

    def forget(self):
        self.path.unlink(missing_ok=True)
        self.picture = None
