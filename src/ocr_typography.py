"""Estimate editable Word typography by comparing OCR line images to installed fonts."""

from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
import math
import os
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont


REFERENCE_SIZE = 48
# Common Windows document fonts. Each tuple lists regular, bold, italic and bold italic.
FONT_FAMILIES = {
    "Arial": ("arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf"),
    "Times New Roman": ("times.ttf", "timesbd.ttf", "timesi.ttf", "timesbi.ttf"),
    "Calibri": ("calibri.ttf", "calibrib.ttf", "calibrii.ttf", "calibriz.ttf"),
    "Cambria": ("cambria.ttc", "cambriab.ttf", "cambriai.ttf", "cambriaz.ttf"),
    "Courier New": ("cour.ttf", "courbd.ttf", "couri.ttf", "courbi.ttf"),
    "Georgia": ("georgia.ttf", "georgiab.ttf", "georgiai.ttf", "georgiaz.ttf"),
    "Segoe UI": ("segoeui.ttf", "segoeuib.ttf", "segoeuii.ttf", "segoeuiz.ttf"),
    "Microsoft YaHei": ("msyh.ttc", "msyhbd.ttc", None, None),
    "SimSun": ("simsun.ttc", "simsunb.ttf", None, None),
}


@dataclass(frozen=True)
class LineTypography:
    text: str
    size: float
    family: str | None = None
    bold: bool | None = None
    italic: bool | None = None
    color: tuple[int, int, int] | None = None


@lru_cache(maxsize=2)
def available_font_variants(cjk):
    folder = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    variants = []
    for family, files in FONT_FAMILIES.items():
        if cjk != (family in {"Microsoft YaHei", "SimSun"}):
            continue
        for index, filename in enumerate(files):
            if filename is None:
                continue
            try:
                font = ImageFont.truetype(str(folder / filename), REFERENCE_SIZE)
            except OSError:
                continue
            variants.append((family, bool(index & 1), bool(index & 2), font))
    return variants


def normalized_mask(mask):
    """Normalize position and scale while retaining the actual aspect ratio separately."""
    bounds = mask.getbbox()
    if not bounds:
        return None
    cropped = mask.crop(bounds)
    width, height = cropped.size
    pixels = np.asarray(cropped.resize((256, 40), Image.Resampling.LANCZOS), dtype=np.float32) / 255
    return pixels, width / height, height


def source_mask(image):
    """Extract ink from a text-line crop using its local background and contrast."""
    gray = np.asarray(image.convert("L"), dtype=np.float32)
    border = np.concatenate((gray[0], gray[-1], gray[:, 0], gray[:, -1]))
    background = float(np.median(border))
    if background >= 128:
        contrast = background - gray
    else:
        contrast = gray - background
    peak = float(np.percentile(contrast, 99))
    if peak < 18:
        return None, None
    ink = contrast > max(12, peak * 0.28)
    if np.count_nonzero(ink) < 20 or np.mean(ink) > 0.65:
        return None, None
    # Use the darker core of glyphs to avoid averaging antialiasing into pale text.
    foreground = np.asarray(image.convert("RGB"))[contrast >= peak * 0.75]
    color = tuple(int(value) for value in np.median(foreground, axis=0)) if len(foreground) else None
    if color and max(color) > 210 and min(color) > 150:
        color = None  # Pale text would disappear against a white Word page.
    return normalized_mask(Image.fromarray(ink.astype(np.uint8) * 255)), color


def reference_mask(text, font):
    left, top, right, bottom = font.getbbox(text)
    if right <= left or bottom <= top:
        return None
    image = Image.new("L", (right - left, bottom - top))
    ImageDraw.Draw(image).text((-left, -top), text, font=font, fill=255)
    return normalized_mask(image.point(lambda value: 255 if value >= 80 else 0))


def match_font(text, observed):
    pixels, ratio, _height = observed
    cjk = any("\u3400" <= char <= "\u9fff" for char in text)
    matches = []
    for family, bold, italic, font in available_font_variants(cjk):
        rendered = reference_mask(text, font)
        if rendered is None:
            continue
        reference, reference_ratio, reference_height = rendered
        overlap = 2 * np.minimum(pixels, reference).sum() / (pixels.sum() + reference.sum())
        aspect_similarity = math.exp(-abs(math.log(ratio / reference_ratio)))
        score = float(overlap * aspect_similarity)
        matches.append((score, family, bold, italic, reference_height, reference_ratio))
    if not matches:
        return None
    matches.sort(reverse=True)
    score, family, bold, italic, height, reference_ratio = matches[0]
    # Low similarity usually indicates OCR errors, distortion or an unsupported font.
    if score < 0.62:
        return None
    different_style = next((match for match in matches[1:] if match[2:4] != (bold, italic)), None)
    if different_style and score - different_style[0] < 0.045:
        bold = italic = None
    other_family = next((match for match in matches[1:] if match[1] != family), None)
    if other_family and score - other_family[0] < 0.015:
        family = None
    return family, bold, italic, height, reference_ratio


def unmatched_line_size(text, crop, observed, points_per_pixel):
    """Estimate the em from individual letters, ignoring line tilt and stray marks."""
    _, ratio, height = observed
    gray = np.asarray(crop.convert("L"))
    mode = cv2.THRESH_BINARY_INV if np.median(gray) >= 128 else cv2.THRESH_BINARY
    _, mask = cv2.threshold(gray, 0, 255, mode | cv2.THRESH_OTSU)
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    components = stats[1:]
    heights = components[(components[:, cv2.CC_STAT_AREA] >= 5) &
                         (components[:, cv2.CC_STAT_WIDTH] < crop.width * 0.8), cv2.CC_STAT_HEIGHT]
    cjk = any("\u3400" <= char <= "\u9fff" for char in text)
    # The upper quartile approximates capital height even in mixed-case lines.
    if len(heights) >= 4:
        cap_height = np.percentile(heights, 75)
        size = cap_height * points_per_pixel / (0.9 if cjk else 0.69)
    else:
        size = height * points_per_pixel / (0.95 if cjk else 0.78)
    if 5 <= len(text) <= 160:
        widths = [font.getlength(text) for _, bold, italic, font in available_font_variants(cjk)
                  if not bold and not italic]
        if widths and min(widths) > 0:
            width_size = ratio * height * points_per_pixel * REFERENCE_SIZE / np.median(widths)
            # Width is independent of excess vertical padding and baseline slope.
            if width_size >= size * 0.5:
                size = min(size, width_size * 1.05)
    return size


def estimate_line_typography(image, text, bbox, points_per_pixel, confidence=1.0):
    """Estimate point size from ink height and font metrics, with a safe fallback."""
    left, top, right, bottom = bbox
    bounds = (max(0, math.floor(left)), max(0, math.floor(top)),
              min(image.width, math.ceil(right)), min(image.height, math.ceil(bottom)))
    if bounds[2] - bounds[0] < 5 or bounds[3] - bounds[1] < 6:
        return None
    crop = image.crop(bounds)
    observed, color = source_mask(crop)
    if observed is None:
        return None
    _pixels, ratio, height = observed
    family = bold = italic = None
    size = None
    # Short strings and uncertain OCR cannot reliably distinguish typefaces.
    if len(text.strip()) >= 3 and len(text) <= 160 and confidence >= 0.8:
        match = match_font(text, observed)
        if match:
            family, bold, italic, reference_height, reference_ratio = match
            size = height * points_per_pixel * REFERENCE_SIZE / reference_height
            # Width spans many more pixels than height, reducing rounding error
            # on small glyphs. Ignore it when tracking or distortion is substantial.
            width_factor = ratio / reference_ratio
            if 0.9 <= width_factor <= 1.1 and ratio >= 2:
                size *= 0.2 + 0.8 * width_factor
            if len(text.strip()) < 5:
                family = bold = italic = None
    if size is None:
        size = unmatched_line_size(text, crop, observed, points_per_pixel)
    size = max(4.0, min(96.0, round(size * 2) / 2))
    return LineTypography(text, size, family, bold, italic, color)


def straighten_template(pixels):
    """Remove a residual baseline slope before searching the original scan."""
    positions = []
    centres = []
    for columns in np.array_split(np.arange(pixels.shape[1]), 12):
        rows, _columns = np.where(pixels[:, columns] > 0.4)
        if len(rows) >= 5:
            positions.append(float(np.mean(columns)))
            centres.append(float(np.median(rows)))
    if len(positions) < 6:
        return pixels, 1.0
    slope, _intercept = np.polyfit(positions, centres, 1)
    displacement = slope * pixels.shape[1]
    if not 2 <= abs(displacement) <= 20:
        return pixels, 1.0
    transform = np.float32([[1, 0, 0], [-slope, 1, 20 + displacement / 2]])
    straight = cv2.warpAffine(pixels, transform, (pixels.shape[1], pixels.shape[0] + 40))
    occupied = np.flatnonzero(np.any(straight > 0.3, axis=1))
    if not len(occupied):
        return pixels, 1.0
    straight = straight[occupied[0]:occupied[-1] + 1]
    return straight, straight.shape[0] / pixels.shape[0]


class OriginalLineLocator:
    """Find corrected OCR lines in the pre-unwarping page to recover their true scale."""

    def __init__(self, original_image, corrected_size, points_per_pixel):
        self.image = original_image
        self.corrected_width, self.corrected_height = corrected_size
        self.points_per_pixel = points_per_pixel
        self.matches = []
        self.scale = min(1.0, 1400 / max(original_image.size))
        width = max(1, round(original_image.width * self.scale))
        height = max(1, round(original_image.height * self.scale))
        self.gray = np.asarray(original_image.convert("L").resize((width, height), Image.Resampling.LANCZOS))

    def remember_match(self, corrected_bbox, original_bbox):
        """Use reliably matched nearby lines to predict local geometric displacement."""
        x0, y0, x1, y1 = corrected_bbox
        source_y = (original_bbox[1] + original_bbox[3]) / 2
        predicted_y = (y0 + y1) / 2 * self.image.height / self.corrected_height
        self.matches.append((predicted_y, source_y - predicted_y))

    def locate(self, corrected_image, bbox):
        """Locate a text line by multiscale correlation in a nearby source region."""
        x0, y0, x1, y1 = bbox
        corrected_crop = corrected_image.crop((math.floor(x0), math.floor(y0), math.ceil(x1), math.ceil(y1)))
        observed, _color = source_mask(corrected_crop)
        if observed is None:
            return None
        pixels, ratio, ink_height = observed
        pixels, height_ratio = straighten_template(pixels)
        scale_x = self.gray.shape[1] / self.corrected_width
        scale_y = self.gray.shape[0] / self.corrected_height
        # Unwarping may move text and stretch its horizontal and vertical axes independently.
        margin_x = self.gray.shape[1] * 0.12
        margin_y = self.gray.shape[0] * 0.09
        offset_y = 0.0
        if self.matches:
            predicted_y = (y0 + y1) / 2 * self.image.height / self.corrected_height
            _reference_y, displacement = min(self.matches, key=lambda match: abs(match[0] - predicted_y))
            offset_y = displacement * self.scale
            margin_y = max(self.gray.shape[0] * 0.035, ink_height * scale_y * 2)
        left = max(0, int(x0 * scale_x - margin_x))
        top = max(0, int(y0 * scale_y + offset_y - margin_y))
        right = min(self.gray.shape[1], math.ceil(x1 * scale_x + margin_x))
        bottom = min(self.gray.shape[0], math.ceil(y1 * scale_y + offset_y + margin_y))
        if right <= left or bottom <= top:
            return None
        region = self.gray[top:bottom, left:right]
        if np.median(region) >= 128:
            region = 255 - region
        _threshold, region = cv2.threshold(np.ascontiguousarray(region), 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        base_width = ratio * ink_height * scale_x
        base_height = ink_height * height_ratio * scale_y
        best = None

        def search(width_scales, height_scales):
            nonlocal best
            for width_scale in width_scales:
                width = round(base_width * width_scale)
                if width < 8 or width > region.shape[1]:
                    continue
                for height_scale in height_scales:
                    height = round(base_height * height_scale)
                    if height < 4 or height > region.shape[0]:
                        continue
                    template = cv2.resize(pixels, (width, height), interpolation=cv2.INTER_AREA)
                    template = np.clip(template * 255, 0, 255).astype(np.uint8)
                    scores = cv2.matchTemplate(region, template, cv2.TM_CCORR_NORMED)
                    _min_score, score, _min_location, location = cv2.minMaxLoc(scores)
                    if best is None or score > best[0]:
                        best = (score, location, width, height, width_scale, height_scale)

        search((0.65, 0.8, 0.95, 1.1, 1.25, 1.4), (0.45, 0.6, 0.8, 1.0, 1.25))
        if best is None:
            return None
        _score, _location, _width, _height, width_scale, height_scale = best
        search((width_scale * 0.92, width_scale, width_scale * 1.08),
               (height_scale * 0.9, height_scale, height_scale * 1.1))
        score, (x, y), width, height, _width_scale, _height_scale = best
        if score < 0.52:
            return None
        # Small padding compensates for downsampling and includes edge antialiasing.
        bounds = ((left + x - 1) / self.scale, (top + y - 1) / self.scale,
                  (left + x + width + 1) / self.scale, (top + y + height + 1) / self.scale)
        return bounds


def typography_for_region(ocr, bbox, image, points_per_pixel, original_locator=None):
    """Use OCR lines whose centres fall inside this layout block."""
    if bbox is None or len(bbox) != 4:
        return []
    left, top, right, bottom = bbox
    scores = ocr.get("rec_scores", [])
    styles = []
    for index, (text, line_box) in enumerate(zip(ocr.get("rec_texts", []), ocr.get("rec_boxes", []))):
        if len(line_box) != 4 or not text.strip():
            continue
        x0, y0, x1, y1 = map(float, line_box)
        if x1 <= x0 or y1 <= y0 or not (left <= (x0 + x1) / 2 <= right and top <= (y0 + y1) / 2 <= bottom):
            continue
        confidence = float(scores[index]) if index < len(scores) else 1.0
        line_box = (x0, y0, x1, y1)
        style = None
        if original_locator is not None:
            original_box = original_locator.locate(image, line_box)
            if original_box is not None:
                style = estimate_line_typography(original_locator.image, text, original_box,
                                                 original_locator.points_per_pixel, confidence)
                if style is not None and style.family is not None:
                    original_locator.remember_match(line_box, original_box)
        if style is None:
            style = estimate_line_typography(image, text, line_box, points_per_pixel, confidence)
        if style is not None:
            styles.append(style)
    return styles


def text_key(text):
    return " ".join(text.split())


def style_for_text(text, styles):
    matches = [style for style in styles if text_key(style.text) == text_key(text)]
    return matches[0] if len(matches) == 1 else None


def representative_typography(styles):
    """Choose a representative size and the most frequent confidently matched face."""
    if not styles:
        return None
    matched = [style for style in styles if style.family]
    family, bold, italic = (None, None, None)
    if matched:
        family, bold, italic = Counter((style.family, style.bold, style.italic) for style in matched).most_common(1)[0][0]
    colors = [style.color for style in styles if style.color is not None]
    color = tuple(int(value) for value in np.median(colors, axis=0)) if colors else None
    return LineTypography("", float(np.median([style.size for style in styles])), family, bold, italic, color)
