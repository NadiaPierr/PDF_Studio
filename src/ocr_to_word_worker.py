"""OCR a scanned PDF into a Word document outside the GUI process."""

import os
import json
from pathlib import Path
import re
import sys
import tempfile
import traceback
from html.parser import HTMLParser
from io import BytesIO
from collections.abc import Mapping
from dataclasses import replace

import fitz
import numpy as np
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

if __package__:
    from .ocr_homoglyphs import fix_mixed_scripts, fix_mixed_scripts_html, script_insensitive_key
    from .ocr_typography import OriginalLineLocator, estimate_line_typography, representative_typography, style_for_text, typography_for_region, available_font_variants, REFERENCE_SIZE
else:
    from ocr_homoglyphs import fix_mixed_scripts, fix_mixed_scripts_html, script_insensitive_key
    from ocr_typography import OriginalLineLocator, estimate_line_typography, representative_typography, style_for_text, typography_for_region, available_font_variants, REFERENCE_SIZE


# Text layers produced by PDF applications are much more accurate than OCR.
# Keep the threshold deliberately modest: a page with only a page number or a
# few accessibility labels should still be treated as a scan.
MINIMUM_DIGITAL_TEXT_CHARACTERS = 40
MINIMUM_DIGITAL_ALPHANUMERIC_CHARACTERS = 12
# Larger detection inputs split noisy scans into fragments and lose whole lines.
# Recognition still reads its line crops from the full-resolution page.
OCR_TEXT_DETECTION_LIMIT = 1536
TARGET_OCR_SCALE = 300 / 72
MAX_OCR_LONG_SIDE = 4200
MAX_OCR_PIXELS = 16_000_000
MINIMUM_OCR_SCALE = 1.25


def configure_gpu_dlls():
    """Make CUDA DLLs installed in this virtual environment visible on Windows."""
    site_packages = Path(sys.executable).resolve().parent.parent / "Lib" / "site-packages"
    dll_directories = [
        site_packages / "nvidia" / "cu13" / "bin" / "x86_64",
        site_packages / "nvidia" / "cudnn",
    ]
    handles = []
    existing_path = os.environ.get("PATH", "")
    for directory in dll_directories:
        if directory.is_dir():
            handles.append(os.add_dll_directory(str(directory)))
            existing_path = f"{directory}{os.pathsep}{existing_path}"
    os.environ["PATH"] = existing_path
    return handles


class TableHTMLParser(HTMLParser):
    """Parse Paddle table HTML, including merged cells and line breaks."""

    def __init__(self):
        super().__init__()
        self.rows = []
        self.current_row = None
        self.current_cell = None

    def handle_starttag(self, tag, _attrs):
        attributes = dict(_attrs)
        if tag == "tr":
            self.current_row = []
        elif tag in {"td", "th"} and self.current_row is not None:
            self.current_cell = {
                "parts": [],
                "rowspan": max(1, int(attributes.get("rowspan", "1") or 1)),
                "colspan": max(1, int(attributes.get("colspan", "1") or 1)),
                "header": tag == "th",
            }
        elif tag == "br" and self.current_cell is not None:
            self.current_cell["parts"].append("\n")

    def handle_data(self, data):
        if self.current_cell is not None:
            self.current_cell["parts"].append(data)

    def handle_endtag(self, tag):
        if tag in {"td", "th"} and self.current_cell is not None:
            self.current_cell["text"] = "".join(self.current_cell.pop("parts")).strip()
            self.current_row.append(self.current_cell)
            self.current_cell = None
        elif tag == "tr" and self.current_row:
            self.rows.append(self.current_row)
            self.current_row = None


def add_html_table(document, html, typography=None):
    parser = TableHTMLParser()
    parser.feed(html)
    rows = [row for row in parser.rows if row]
    if not rows:
        document.add_paragraph(html)
        return

    # Lay cells into a rectangular grid first, so Word merges can be applied
    # correctly even when an earlier cell spans rows or columns.
    occupied = {}
    placements = []
    widest_column = 0
    for row_index, row in enumerate(rows):
        column_index = 0
        for cell in row:
            while (row_index, column_index) in occupied:
                column_index += 1
            rowspan, colspan = cell["rowspan"], cell["colspan"]
            for grid_row in range(row_index, row_index + rowspan):
                for grid_column in range(column_index, column_index + colspan):
                    occupied[(grid_row, grid_column)] = cell
            placements.append((row_index, column_index, rowspan, colspan, cell))
            widest_column = max(widest_column, column_index + colspan)
            column_index += colspan

    row_count = max((row + rowspan for row, _column, rowspan, _colspan, _cell in placements), default=0)
    if not row_count or not widest_column:
        document.add_paragraph(html)
        return
    table = document.add_table(rows=row_count, cols=widest_column)
    table.style = "Table Grid"
    for row_index, column_index, rowspan, colspan, cell_data in placements:
        anchor = table.cell(row_index, column_index)
        if rowspan > 1 or colspan > 1:
            anchor = anchor.merge(table.cell(row_index + rowspan - 1, column_index + colspan - 1))
        paragraph = anchor.paragraphs[0]
        paragraph.paragraph_format.space_after = Pt(0)
        paragraph.paragraph_format.line_spacing = 1.0
        for line_index, line in enumerate(cell_data["text"].splitlines() or [""]):
            if line_index:
                paragraph.add_run().add_break()
            run = paragraph.add_run(line)
            run.bold = cell_data["header"]
            style = style_for_text(line, typography or [])
            if style:
                apply_ocr_typography(run, style, style.size, cell_data["header"], False)


def configure_section_from_pdf_page(section, page):
    """Make each Word section match its source PDF page geometry."""
    section.page_width = Inches(page.rect.width / 72)
    section.page_height = Inches(page.rect.height / 72)
    # Small, consistent margins give content room while respecting the page.
    margin = min(Inches(0.5), section.page_width // 12, section.page_height // 12)
    section.top_margin = margin
    section.bottom_margin = margin
    section.left_margin = margin
    section.right_margin = margin


def available_content_width(section):
    return section.page_width - section.left_margin - section.right_margin


def add_image_block(document, page_image, bbox, section, source_size_points=None, source_left=0):
    if bbox is None or len(bbox) != 4:
        return
    left, top, right, bottom = (int(value) for value in bbox)
    left = max(0, left)
    top = max(0, top)
    right = min(page_image.width, right)
    bottom = min(page_image.height, bottom)
    if right <= left or bottom <= top:
        return

    crop = page_image.crop((left, top, right, bottom))
    image_bytes = BytesIO()
    crop.save(image_bytes, format="PNG")
    image_bytes.seek(0)
    # Scale according to the visual width on the original page, preserving
    # aspect ratio and never exceeding the usable Word page width.
    source_width = max(page_image.width, 1)
    physical_width = source_size_points[0] if source_size_points else section.page_width.pt
    scale = physical_width / source_width
    visual_width = Pt((right - left) * scale)
    width = min(visual_width, available_content_width(section))
    paragraph = document.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
    indent = max(0, source_left + left * scale - section.left_margin.pt)
    paragraph.paragraph_format.left_indent = Pt(min(indent, max(0, (available_content_width(section) - width) / Pt(1))))
    paragraph.paragraph_format.space_before = Pt(0)
    paragraph.paragraph_format.space_after = Pt(0)
    paragraph.add_run().add_picture(image_bytes, width=width)


def normalized_text_lines(content):
    """Clean OCR lines and join words split only by a visual line break."""
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    normalized = []
    for line in lines:
        if (
            normalized
            and normalized[-1].endswith(("-", "‐", "‑"))
            and line
            and line[0].islower()
        ):
            normalized[-1] = normalized[-1][:-1] + line
        else:
            normalized.append(line)
    return normalized


def inferred_alignment(bbox, page_width, label="text"):
    """Infer Word paragraph alignment from semantics and page geometry."""
    if label in {"header", "footer", "page_number"}:
        return WD_ALIGN_PARAGRAPH.CENTER
    if not bbox or len(bbox) != 4 or not page_width:
        return WD_ALIGN_PARAGRAPH.LEFT
    left, _top, right, _bottom = (float(value) for value in bbox)
    left_margin = max(0.0, left)
    right_margin = max(0.0, page_width - right)
    block_width = max(0.0, right - left)
    centered_width_limit = 0.9 if "title" in label else 0.6
    if (
        block_width < page_width * centered_width_limit
        and abs(left_margin - right_margin) <= page_width * 0.07
    ):
        return WD_ALIGN_PARAGRAPH.CENTER
    if left_margin >= page_width * 0.55 and right_margin <= page_width * 0.12:
        return WD_ALIGN_PARAGRAPH.RIGHT
    if label in {"text", "paragraph"} and block_width >= page_width * 0.62:
        return WD_ALIGN_PARAGRAPH.JUSTIFY
    return WD_ALIGN_PARAGRAPH.LEFT


def inferred_ocr_font_size(bbox, line_count, page_image, section, label, points_per_pixel=None):
    """Estimate OCR text size from its visual line height on the source page."""
    defaults = {"title": 20.0, "doc_title": 22.0, "section_title": 15.0}
    if not bbox or not page_image or not section or page_image.height <= 0:
        return defaults.get(label, 11.0)
    height_pixels = max(1.0, float(bbox[3]) - float(bbox[1]))
    points_per_pixel = points_per_pixel or (section.page_height.inches * 72) / page_image.height
    # A layout box includes ascender/descender whitespace, hence the 0.78.
    estimated = height_pixels / max(line_count, 1) * points_per_pixel * 0.78
    if "title" in label:
        return max(14.0, min(28.0, estimated))
    # Paddle can merge several visual lines into a single paragraph string.
    # A tall layout rectangle alone is weak evidence for oversized body text.
    return max(7.0, min(11.0, estimated))


def set_word_font_family(run, family):
    run.font.name = family
    fonts = run._element.get_or_add_rPr().get_or_add_rFonts()
    for attribute in ("eastAsia", "cs", "hAnsi"):
        fonts.set(qn(f"w:{attribute}"), family)


def native_font_family(name):
    """Resolve common PDF PostScript font aliases to installed Word font families."""
    name = str(name).split("+")[-1]
    compact = re.sub(r"[^a-z0-9]", "", name.lower())
    compact = re.sub(r"(?:ps)?(?:bolditalic|boldoblique|bold|italic|oblique|regular)?(?:ps)?(?:mt)?$", "", compact)
    aliases = {
        "arial": "Arial", "helvetica": "Arial",
        "times": "Times New Roman", "timesroman": "Times New Roman",
        "timesnewroman": "Times New Roman",
        "courier": "Courier New", "couriernew": "Courier New",
        "calibri": "Calibri", "cambria": "Cambria", "georgia": "Georgia",
        "segoeui": "Segoe UI", "verdana": "Verdana", "tahoma": "Tahoma",
    }
    return aliases.get(compact, name)


def apply_ocr_typography(run, style, fallback_size, default_bold, default_italic):
    """Set all Word font script slots, including Greek and Chinese text."""
    run.font.size = Pt(style.size if style else fallback_size)
    run.bold = style.bold if style and style.bold is not None else default_bold
    run.italic = style.italic if style and style.italic is not None else default_italic
    if style and style.family:
        set_word_font_family(run, style.family)
    run.font.color.rgb = RGBColor(*(style.color if style and style.color is not None else (0, 0, 0)))


def recognized_rows(ocr, bbox, content, verify=True):
    """Recover visual rows only when the OCR fragments account for the entire block."""
    if not bbox:
        return []
    left, top, right, bottom = bbox
    fragments = []
    for text, box in zip(ocr.get("rec_texts", []), ocr.get("rec_boxes", [])):
        if len(box) != 4 or not text.strip():
            continue
        x0, y0, x1, y1 = map(float, box)
        if x1 > x0 and y1 > y0 and left <= (x0 + x1) / 2 <= right and top <= (y0 + y1) / 2 <= bottom:
            fragments.append((x0, y0, x1, y1, text.strip()))
    rows = []
    for fragment in sorted(fragments, key=lambda item: item[1]):
        if rows:
            previous = rows[-1][0]
            overlap = min(previous[3], fragment[3]) - fragment[1]
            if overlap >= 0.5 * min(previous[3] - previous[1], fragment[3] - fragment[1]):
                rows[-1].append(fragment)
                continue
        rows.append([fragment])
    for row in rows:
        row.sort(key=lambda item: item[0])
    combined = "".join(item[4] for row in rows for item in row)
    if verify and script_insensitive_key(combined) != script_insensitive_key(content):
        return []
    return rows


def format_ocr_position(paragraph, rows, bounds, section, points_per_pixel, flowing=False):
    """Place a block relative to Word's existing margins and recover baseline spacing."""
    left, right = bounds
    fmt = paragraph.paragraph_format
    fmt.space_before = Pt(0)
    if paragraph.alignment == WD_ALIGN_PARAGRAPH.JUSTIFY and rows and not flowing:
        # Word stretches manual line breaks across the entire available width.
        paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
    if paragraph.alignment in (WD_ALIGN_PARAGRAPH.LEFT, WD_ALIGN_PARAGRAPH.JUSTIFY):
        indent = max(0, left - section.left_margin.pt)
        if indent < available_content_width(section) / Pt(1) - 36:
            fmt.left_indent = Pt(indent)
    elif paragraph.alignment == WD_ALIGN_PARAGRAPH.RIGHT:
        indent = max(0, section.page_width.pt - section.right_margin.pt - right)
        if indent < available_content_width(section) / Pt(1) - 36:
            fmt.right_indent = Pt(indent)
    if len(rows) < 2:
        return
    if paragraph.alignment in (WD_ALIGN_PARAGRAPH.LEFT, WD_ALIGN_PARAGRAPH.JUSTIFY) and right - left >= 72:
        # Keep the source column width, with a small allowance for font substitution.
        fmt.right_indent = Pt(max(0, section.page_width.pt - section.right_margin.pt - right - 6))
    baselines = [np.median([item[3] for item in row]) for row in rows]
    pitch = float(np.median(np.diff(baselines))) * points_per_pixel
    largest = max((run.font.size.pt for run in paragraph.runs if run.font.size), default=11)
    if largest <= pitch <= 2.5 * largest:
        fmt.line_spacing = Pt(pitch)
    if paragraph.alignment in (WD_ALIGN_PARAGRAPH.LEFT, WD_ALIGN_PARAGRAPH.JUSTIFY):
        starts = [row[0][0] for row in rows]
        offset = (starts[0] - np.median(starts[1:])) * points_per_pixel
        if 3 <= abs(offset) <= 54:
            base = max(0, left - section.left_margin.pt)
            fmt.left_indent = Pt(base + max(0, -offset))
            fmt.first_line_indent = Pt(float(offset))


def is_flowing_prose(rows, label, content, page_width):
    """Recognize dense continuous prose by its repeated full-width text rows."""
    if label not in {"text", "paragraph"} or len(rows or []) < 4 or len(content) < 180 or not page_width:
        return False
    row_characters = sum(len(item[4].replace(" ", "")) for row in rows for item in row)
    if not 0.8 <= row_characters / max(1, len("".join(content.split()))) <= 1.2:
        return False
    widths = [row[-1][2] - row[0][0] for row in rows[:-1]]
    median_width = float(np.median(widths))
    if median_width < 0.45 * page_width:
        return False
    return sum(width >= 0.85 * median_width for width in widths) >= 0.8 * len(widths)


def add_text_block(
    document,
    content,
    label,
    bbox=None,
    page_image=None,
    section=None,
    gap_after_pixels=None,
    typography=None,
    points_per_pixel=None,
    rows=None,
    bounds=None,
    geometry_rows=None,
):
    lines = normalized_text_lines(content)
    if not lines:
        return
    if "title" in label:
        level = 1 if label in {"title", "doc_title"} else 2
        paragraph = document.add_heading(level=level)
    else:
        paragraph = document.add_paragraph()

    page_width = page_image.width if page_image else None
    paragraph.alignment = inferred_alignment(bbox, page_width, label)
    paragraph.paragraph_format.line_spacing = 1.0
    if label in {"header", "footer", "page_number", "caption", "figure_caption"}:
        paragraph.style = "Caption"
    font_size = inferred_ocr_font_size(bbox, len(lines), page_image, section, label, points_per_pixel)
    block_style = representative_typography(typography or [])
    default_bold = "title" in label or label == "header"
    default_italic = label in {"caption", "figure_caption", "footer", "page_number"}
    geometry_rows = geometry_rows or rows or []
    flowing = is_flowing_prose(geometry_rows, label, content, page_width)
    if flowing:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        if (block_style and not block_style.family and points_per_pixel
                and not re.search(r"[\u3400-\u9fff]", content)):
            # When a long photographed text line cannot be visually matched,
            # recover its size from the physical width of recognized words.
            # Times New Roman is a practical serif fallback for dense prose.
            font = next((font for family, bold, italic, font in available_font_variants(False)
                         if family == "Times New Roman" and not bold and not italic), None)
            sizes = []
            if font:
                for row in geometry_rows:
                    text = " ".join(item[4] for item in row)
                    advance = font.getlength(text)
                    if len(text) >= 20 and advance > 0:
                        sizes.append((row[-1][2] - row[0][0]) * points_per_pixel * REFERENCE_SIZE / advance)
            if len(sizes) >= 3:
                size = float(np.median(sizes))
                if 4 <= size <= 96 and np.median(np.abs(np.asarray(sizes) - size)) <= size * 0.15:
                    block_style = replace(block_style, family="Times New Roman", size=round(size * 2) / 2)
                    typography = [replace(style, family=block_style.family, size=block_style.size)
                                  if not style.family else style for style in typography]
        if not rows:
            lines = [" ".join(lines)]
    # Keep dehyphenation when the original lines contain split words.
    if not flowing and rows and any(row[-1][4].endswith(("-", "\u2010", "\u2011")) for row in rows[:-1]):
        rows = None
    if rows:
        lines = ["".join(item[4] for item in row) for row in rows]
    normalized_content = " ".join(content.split())
    for line_index, line in enumerate(lines):
        row_separator = ""
        if line_index:
            if flowing:
                last_run = paragraph.runs[-1]
                if last_run.text.endswith(("-", "\u2010", "\u00ad")) and line[0].islower():
                    last_run.text = last_run.text[:-1]
                else:
                    row_separator = " "
            else:
                paragraph.runs[-1].add_break()
        fragments = rows[line_index] if rows else [(0, 0, 0, 0, line)]
        for index, (left, top, right, bottom, text) in enumerate(fragments):
            separator = row_separator if index == 0 else ""
            if index:
                previous = fragments[index - 1]
                gap = left - previous[2]
                pair = previous[4] + " " + text
                if pair in normalized_content or (gap >= 0.18 * (bottom - top)
                                       and previous[4][-1].isalnum() and text[0].isalnum()
                                       and not re.search(r"[\u3400-\u9fff]", previous[4][-1] + text[0])):
                    separator = " "
            run = paragraph.add_run(separator + text)
            style = style_for_text(text, typography or []) or block_style
            apply_ocr_typography(run, style, font_size, default_bold, default_italic)

    if bounds and section:
        format_ocr_position(paragraph, geometry_rows, bounds, section, points_per_pixel, flowing)

    if gap_after_pixels is not None and page_image and section:
        points_per_pixel = points_per_pixel or (section.page_height.inches * 72) / max(page_image.height, 1)
        spacing = max(0.0, min(144.0, gap_after_pixels * points_per_pixel))
    else:
        spacing = 5.0
    paragraph.paragraph_format.space_after = Pt(spacing)
    paragraph.paragraph_format.keep_with_next = False
    paragraph.paragraph_format.keep_together = False
    paragraph.paragraph_format.widow_control = False


def page_has_usable_text_layer(page):
    """Return whether the PDF page has real, extractable text.

    Many scanned PDFs contain a tiny invisible text fragment (often a page
    number).  Requiring both a reasonable amount of text and alphanumeric
    characters prevents those files from accidentally bypassing OCR.
    """
    text = page.get_text("text").strip()
    alphanumeric_count = sum(character.isalnum() for character in text)
    return (
        len(text) >= MINIMUM_DIGITAL_TEXT_CHARACTERS
        and alphanumeric_count >= MINIMUM_DIGITAL_ALPHANUMERIC_CHARACTERS
    )


def pdf_color(value):
    """Convert PyMuPDF's packed 0xRRGGBB colour to a python-docx colour."""
    value = int(value or 0)
    return RGBColor((value >> 16) & 255, (value >> 8) & 255, value & 255)


def is_hidden_pdf_span(span):
    """Invisible searchable-scan text supplies characters but may have artificial fonts."""
    return span.get("alpha") == 0 or "glyphlessfont" in str(span.get("font", "")).lower()


def searchable_scan_typography(page, blocks):
    if not any(is_hidden_pdf_span(span) for block in blocks for line in block.get("lines", [])
               for span in line.get("spans", [])):
        return None
    regions = [fitz.Rect(info["bbox"]) for info in page.get_image_info()
               if info.get("bbox") and fitz.Rect(info["bbox"]).get_area() > 0]
    if not regions:
        return None
    return render_pdf_image(page), regions


def hidden_span_typography(page, typography_source, span):
    if typography_source is None or not is_hidden_pdf_span(span) or not span.get("bbox"):
        return None
    page_image, regions = typography_source
    native_bbox = fitz.Rect(span["bbox"])
    centre = fitz.Point((native_bbox.x0 + native_bbox.x1) / 2, (native_bbox.y0 + native_bbox.y1) / 2)
    if not any(region.contains(centre) for region in regions):
        return None
    bbox = native_bbox * page.rotation_matrix
    scale_x = page_image.width / page.rect.width
    scale_y = page_image.height / page.rect.height
    pixels = (bbox.x0 * scale_x, bbox.y0 * scale_y, bbox.x1 * scale_x, bbox.y1 * scale_y)
    if page.rotation:
        crop_bounds = (max(0, round(pixels[0])), max(0, round(pixels[1])),
                       min(page_image.width, round(pixels[2])), min(page_image.height, round(pixels[3])))
        if crop_bounds[2] <= crop_bounds[0] or crop_bounds[3] <= crop_bounds[1]:
            return None
        crop = page_image.crop(crop_bounds).rotate(page.rotation, expand=True)
        return estimate_line_typography(crop, span["text"], (0, 0, crop.width, crop.height), 1 / scale_y)
    return estimate_line_typography(page_image, span["text"], pixels, 1 / scale_y)


def add_digital_text_block(
    document, block, page_width, usable_width, gap_after_points=None, page=None, typography_source=None
):
    """Add one native PDF text block to Word with its span formatting."""
    paragraph = document.add_paragraph()
    left, _top, right, _bottom = block.get("bbox", (0, 0, page_width, 0))
    margin = max(0, (page_width - usable_width / Pt(1)) / 2)
    paragraph.paragraph_format.left_indent = Pt(max(0, left - margin))
    paragraph.paragraph_format.right_indent = Pt(max(0, page_width - right - margin))
    paragraph.alignment = inferred_alignment(block.get("bbox"), page_width)
    paragraph.paragraph_format.line_spacing = 1.0
    paragraph.paragraph_format.space_after = Pt(
        max(2.0, min(14.0, gap_after_points)) if gap_after_points is not None else 3.0
    )

    for line_index, line in enumerate(block.get("lines", [])):
        if line_index:
            paragraph.add_run().add_break()
        for span in line.get("spans", []):
            text = span.get("text", "")
            if not text:
                continue
            run = paragraph.add_run(text)
            flags = int(span.get("flags", 0))
            run.bold = bool(flags & 16)
            run.italic = bool(flags & 2)
            run.font.superscript = bool(flags & 1)
            run.font.size = Pt(max(1.0, float(span.get("size", 11))))
            run.font.color.rgb = pdf_color(span.get("color", 0))
            font_name = span.get("font")
            style = hidden_span_typography(page, typography_source, span)
            if not style and font_name and "glyphlessfont" not in str(font_name).lower():
                set_word_font_family(run, native_font_family(font_name))
            if style:
                apply_ocr_typography(run, style, span.get("size", 11), run.bold, run.italic)


def add_digital_page_text(document, page, section=None):
    """Copy editable PDF text while retaining span-level visual formatting."""
    section = section or document.sections[-1]
    page_width = max(float(page.rect.width), 1.0)
    usable_width = available_content_width(section)
    blocks = [
        block
        for block in page.get_text("dict").get("blocks", [])
        if block.get("type") == 0 and block.get("lines")
    ]

    typography_source = searchable_scan_typography(page, blocks)
    ordered = order_positioned_items(blocks, lambda item: item.get("bbox"), page_width)
    for index, block in enumerate(ordered):
        bbox = block.get("bbox", (0, 0, 0, 0))
        next_bbox = ordered[index + 1].get("bbox") if index + 1 < len(ordered) else None
        gap = max(0.0, float(next_bbox[1]) - float(bbox[3])) if next_bbox else None
        add_digital_text_block(document, block, page_width, usable_width, gap, page, typography_source)


def native_text_blocks(page):
    return [
        block
        for block in page.get_text("dict").get("blocks", [])
        if block.get("type") == 0 and block.get("lines")
    ]


def embedded_image_regions(page):
    """Return meaningful raster-image regions in PDF coordinates."""
    minimum_area = max(float(page.rect.width * page.rect.height) * 0.0025, 1.0)
    regions = []
    for block in page.get_text("dict").get("blocks", []):
        if block.get("type") != 1 or not block.get("bbox"):
            continue
        region = fitz.Rect(block["bbox"]) & page.rect
        if region.width >= 24 and region.height >= 24 and region.get_area() >= minimum_area:
            regions.append(region)
    return regions


def text_in_region(text_blocks, region):
    """Return native alphanumeric text whose block centre lies in *region*."""
    parts = []
    for block in text_blocks:
        bbox = fitz.Rect(block.get("bbox", (0, 0, 0, 0)))
        centre = fitz.Point((bbox.x0 + bbox.x1) / 2, (bbox.y0 + bbox.y1) / 2)
        if region.contains(centre):
            for line in block.get("lines", []):
                parts.extend(span.get("text", "") for span in line.get("spans", []))
    return "".join(parts)


def hybrid_ocr_regions(page):
    """Find image regions that need OCR on a page with native text.

    Images already covered by a substantial text layer are skipped. This is
    important for searchable scans, whose full-page image and invisible OCR
    text would otherwise be emitted twice.
    """
    text_blocks = native_text_blocks(page)
    regions = []
    for region in embedded_image_regions(page):
        alphanumeric = sum(character.isalnum() for character in text_in_region(text_blocks, region))
        if alphanumeric < MINIMUM_DIGITAL_ALPHANUMERIC_CHARACTERS:
            regions.append(region)
    return regions


def native_image_regions(page):
    """Return non-background images already associated with native text.

    A large covered image is normally the scan behind a searchable PDF and is
    deliberately omitted. Smaller covered images are genuine page content and
    must still be preserved in the reconstructed document.
    """
    text_blocks = native_text_blocks(page)
    page_area = max(float(page.rect.get_area()), 1.0)
    regions = []
    for region in embedded_image_regions(page):
        alphanumeric = sum(character.isalnum() for character in text_in_region(text_blocks, region))
        if (
            alphanumeric >= MINIMUM_DIGITAL_ALPHANUMERIC_CHARACTERS
            and region.get_area() / page_area < 0.65
        ):
            regions.append(region)
    return regions


def render_scale_for_page(page):
    """Render near 300 DPI while bounding memory for unusually large pages."""
    width = max(float(page.rect.width), 1.0)
    height = max(float(page.rect.height), 1.0)
    long_side_limit = MAX_OCR_LONG_SIDE / max(width, height)
    pixel_limit = (MAX_OCR_PIXELS / (width * height)) ** 0.5
    return max(
        MINIMUM_OCR_SCALE,
        min(TARGET_OCR_SCALE, long_side_limit, pixel_limit),
    )


def image_needs_denoising(image):
    """Detect a meaningful amount of isolated high-contrast scan noise."""
    sample = ImageOps.grayscale(image)
    sample.thumbnail((1000, 1000), Image.Resampling.NEAREST)
    baseline = sample.filter(ImageFilter.MedianFilter(size=3))
    pixels = np.asarray(sample, dtype=np.int16)
    median_pixels = np.asarray(baseline, dtype=np.int16)
    impulse_ratio = float(np.mean(np.abs(pixels - median_pixels) >= 70))
    return impulse_ratio >= 0.035


def preprocess_ocr_image(image):
    """Normalize a rendered page losslessly and denoise only noisy scans."""
    image = ImageOps.exif_transpose(image).convert("RGB")
    if image_needs_denoising(image):
        image = image.filter(ImageFilter.MedianFilter(size=3))
    image = ImageOps.autocontrast(image, cutoff=0.1, preserve_tone=True)
    return ImageEnhance.Contrast(image).enhance(1.08)


def render_pdf_image(page, region=None):
    scale = render_scale_for_page(page)
    pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=region, alpha=False)
    return Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)


def prepare_scanned_page_image(page):
    """Render and lightly normalize a scanned page before OCR."""
    return preprocess_ocr_image(render_pdf_image(page))


def prepare_page_region_image(page, region):
    """Render one hybrid-page image region at the page's OCR resolution."""
    return preprocess_ocr_image(render_pdf_image(page, region))

def add_fallback_region_image(document, region_image, section):
    """Preserve a hybrid image when layout analysis returns no blocks."""
    add_image_block(
        document,
        region_image,
        (0, 0, region_image.width, region_image.height),
        section,
    )


def order_positioned_items(items, bbox_getter, page_width):
    """Return a reading order using recursive whitespace (XY-cut) analysis.

    Unlike a plain top/left sort, this keeps the full left column together
    before moving to the right column, while full-width titles and footers are
    separated naturally by horizontal whitespace.
    """
    positioned = [item for item in items if bbox_getter(item) and len(bbox_getter(item)) == 4]
    unpositioned = [item for item in items if item not in positioned]

    def axis_gap(group, axis):
        starts = sorted(group, key=lambda item: float(bbox_getter(item)[axis]))
        best = None
        running_end = float(bbox_getter(starts[0])[axis + 2])
        for index in range(1, len(starts)):
            start = float(bbox_getter(starts[index])[axis])
            gap = start - running_end
            if gap > 0 and (best is None or gap > best[0]):
                best = (gap, index, starts)
            running_end = max(running_end, float(bbox_getter(starts[index])[axis + 2]))
        return best

    def xy_cut(group):
        if len(group) < 2:
            return group
        horizontal = axis_gap(group, 1)
        vertical = axis_gap(group, 0)
        # A vertical separator is decisive evidence of columns. Full-width
        # titles/footers overlap both columns, so they naturally prevent that
        # cut until a horizontal band has separated them from the body.
        cut = vertical or horizontal
        if cut is None:
            return sorted(group, key=lambda item: (bbox_getter(item)[1], bbox_getter(item)[0]))
        _gap, index, ordered = cut
        return xy_cut(ordered[:index]) + xy_cut(ordered[index:])

    return xy_cut(positioned) + unpositioned


def predict_layout(structure, image):
    """Paddle expects BGR arrays, and returns boxes in corrected image coordinates."""
    return structure.predict(np.ascontiguousarray(np.asarray(image)[:, :, ::-1]))


def add_layout_blocks(
    document, result, page_image, section, source_size_points=None, source_left=0, fix_greek=False
):
    preprocessor = result.get("doc_preprocessor_res", {})
    corrected = preprocessor.get("output_img")
    if isinstance(corrected, np.ndarray):
        page_image = Image.fromarray(np.ascontiguousarray(corrected[:, :, ::-1]))
    source_width, source_height = source_size_points or (section.page_width.pt, section.page_height.pt)
    points_per_pixel = (source_width * source_height / (page_image.width * page_image.height)) ** 0.5
    original_locator = None
    oriented = preprocessor.get("rot_img")
    if isinstance(oriented, np.ndarray) and isinstance(corrected, np.ndarray) and not np.array_equal(oriented, corrected):
        original_image = Image.fromarray(np.ascontiguousarray(oriented[:, :, ::-1]))
        original_scale = (source_width * source_height / (original_image.width * original_image.height)) ** 0.5
        original_locator = OriginalLineLocator(original_image, page_image.size, original_scale)
    ocr = result.get("overall_ocr_res", {})
    if fix_greek:
        ocr = {**ocr, "rec_texts": [fix_mixed_scripts(text) for text in ocr.get("rec_texts", [])]}
    blocks = result.get("parsing_res_list", [])
    if not blocks:
        blocks = [
            {"label": "text", "content": content, "bbox": list(bbox)}
            for content, bbox in zip(ocr.get("rec_texts", []), ocr.get("rec_boxes", []))
            if content.strip()
        ]
    if not blocks:
        return False
    normalized_blocks = []
    for block in blocks:
        # Live PaddleX results contain LayoutBlock objects; exported JSON uses
        # block_* keys. Support both without losing the live object's fields.
        if isinstance(block, Mapping):
            label = block.get("block_label", block.get("label", "text"))
            content = block.get("block_content", block.get("content", ""))
            bbox = block.get("block_bbox", block.get("bbox"))
        else:
            label = block.label
            content = block.content
            bbox = block.bbox
        label = str(label).lower()
        content = str(content or "").strip()
        if fix_greek:
            content = fix_mixed_scripts_html(content) if label == "table" else fix_mixed_scripts(content)
        if bbox is not None:
            bbox = list(bbox)
        normalized_blocks.append((label, content, bbox))

    ordered_blocks = order_positioned_items(
        normalized_blocks, lambda item: item[2], page_image.width
    )
    if source_size_points is None:
        text_boxes = [box for label, content, box in ordered_blocks
                      if box and label in {"text", "paragraph", "title", "doc_title"} and content]
        if text_boxes:
            scale_x = source_width / page_image.width
            left_margin = max(0, min(box[0] for box in text_boxes) * scale_x)
            right_margin = max(0, source_width - max(box[2] for box in text_boxes) * scale_x)
            section.left_margin = Pt(min(section.left_margin.pt, left_margin))
            section.right_margin = Pt(min(section.right_margin.pt, right_margin))
    first_paragraph_index = len(document.paragraphs)
    for index, (label, content, bbox) in enumerate(ordered_blocks):
        next_bbox = ordered_blocks[index + 1][2] if index + 1 < len(ordered_blocks) else None
        gap_after = (
            max(0.0, float(next_bbox[1]) - float(bbox[3]))
            if bbox and next_bbox
            else None
        )
        if label in {"image", "figure", "chart"}:
            add_image_block(document, page_image, bbox, section, (source_width, source_height), source_left)
            if gap_after is not None and document.paragraphs:
                document.paragraphs[-1].paragraph_format.space_after = Pt(min(144, gap_after * points_per_pixel))
            continue
        typography = typography_for_region(ocr, bbox, page_image, points_per_pixel, original_locator)
        if label == "table":
            table_count = len(document.tables)
            add_html_table(document, content, typography)
            if bbox and len(document.tables) > table_count:
                table = document.tables[-1]
                width = min(available_content_width(section), Pt((bbox[2] - bbox[0]) * source_width / page_image.width))
                if width > 0:
                    table.autofit = False
                    table.alignment = WD_TABLE_ALIGNMENT.LEFT
                    indent = max(0, source_left + bbox[0] * source_width / page_image.width - section.left_margin.pt)
                    indent = min(indent, max(0, (available_content_width(section) - width) / Pt(1)))
                    table_indent = OxmlElement("w:tblInd")
                    table_indent.set(qn("w:w"), str(round(indent * 20)))
                    table_indent.set(qn("w:type"), "dxa")
                    table._tbl.tblPr.insert_element_before(table_indent, "w:tblLayout", "w:tblCellMar", "w:tblLook")
                    for column in table.columns:
                        column.width = int(width / len(table.columns))
                    for row in table.rows:
                        for cell in row.cells:
                            cell.width = int(width * cell.grid_span / len(table.columns))
        else:
            rows = recognized_rows(ocr, bbox, content)
            geometry_rows = rows or recognized_rows(ocr, bbox, content, verify=False)
            bounds = None
            if bbox:
                scale_x = source_width / page_image.width
                bounds = (source_left + bbox[0] * scale_x, source_left + bbox[2] * scale_x)
            add_text_block(
                document,
                content,
                label,
                bbox,
                page_image,
                section,
                gap_after,
                typography,
                points_per_pixel,
                rows,
                bounds,
                geometry_rows,
            )
    # Preserve the initial vertical offset for full-page OCR. Word otherwise
    # begins all pages at the same fixed margin.
    if source_size_points is None and ordered_blocks and len(document.paragraphs) > first_paragraph_index:
        first_bbox = ordered_blocks[0][2]
        if first_bbox and ordered_blocks[0][0] not in {"table", "image", "figure", "chart"}:
            paragraph = document.paragraphs[first_paragraph_index]
            top = first_bbox[1] * source_height / page_image.height
            paragraph.paragraph_format.space_before = Pt(max(0, min(144, top - section.top_margin.pt)))
    return True


def add_hybrid_page_content(
    document, page, ocr_regions, structure, section, preserved_image_regions=None, fix_greek=False
):
    """Combine native text and OCR-only image regions in visual reading order."""
    page_width = max(float(page.rect.width), 1.0)
    usable_width = available_content_width(section)
    text_blocks = native_text_blocks(page)
    typography_source = searchable_scan_typography(page, text_blocks)
    items = [("text", block, block.get("bbox")) for block in text_blocks]
    items.extend(("ocr", region, tuple(region)) for region in ocr_regions)
    items.extend(
        ("image", region, tuple(region)) for region in (preserved_image_regions or [])
    )

    ordered_items = order_positioned_items(items, lambda item: item[2], page_width)
    for index, (kind, content, bbox) in enumerate(ordered_items):
        next_bbox = ordered_items[index + 1][2] if index + 1 < len(ordered_items) else None
        gap_after = (
            max(0.0, float(next_bbox[1]) - float(bbox[3]))
            if bbox and next_bbox
            else None
        )
        if kind == "text":
            add_digital_text_block(
                document, content, page_width, usable_width, gap_after, page, typography_source
            )
            continue

        region_image = prepare_page_region_image(page, content)
        if kind == "image":
            add_fallback_region_image(document, region_image, section)
            continue
        results = predict_layout(structure, region_image)
        produced_blocks = False
        for result in results:
            if add_layout_blocks(document, result, region_image, section,
                                 (content.width, content.height), content.x0, fix_greek):
                produced_blocks = True
        if not produced_blocks:
            add_fallback_region_image(document, region_image, section)


def report_progress(status_path, message):
    """Append a structured progress event that the GUI can safely consume."""
    event = {"type": "progress", "message": message}
    with Path(status_path).open("a", encoding="utf-8") as status_file:
        status_file.write(json.dumps(event, ensure_ascii=False) + "\n")
        status_file.flush()


def acquire_conversion_lock():
    """Allow only one memory-intensive PP-Structure conversion at a time."""
    import msvcrt

    lock_path = Path(tempfile.gettempdir()) / "pdf_editor_scan_to_word.lock"
    handle = open(lock_path, "a+b")
    try:
        handle.write(b"0")
        handle.flush()
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError as exc:
        handle.close()
        raise RuntimeError(
            "Another Scan PDF to Word conversion is already running. "
            "Wait for it to finish, then try again."
        ) from exc
    return handle


class DownloadProgressStream:
    """Relays Paddle's model-download progress to the GUI status file."""

    def __init__(self, stream, status_path):
        self.stream = stream
        self.status_path = status_path
        self.model_name = "OCR model"
        self.last_message = ""

    def write(self, data):
        self.stream.write(data)
        model_match = re.search(r"Using official model \(([^)]+)\)", data)
        if model_match:
            self.model_name = model_match.group(1)
        percentage_match = re.search(r"(\d+(?:\.\d+)?)%", data)
        if percentage_match:
            message = f"Downloading {self.model_name}: {percentage_match.group(1)}%..."
            if message != self.last_message:
                report_progress(self.status_path, message)
                self.last_message = message
        return len(data)

    def flush(self):
        self.stream.flush()

    def __getattr__(self, name):
        return getattr(self.stream, name)


def convert(pdf_path, output_path, language, status_path, unwarp=False):
    fix_greek = language == "el"
    with acquire_conversion_lock():
        document = Document()
        with fitz.open(pdf_path) as pdf_document:
            if pdf_document.needs_pass and not pdf_document.authenticate(
                os.environ.get("PDF_STUDIO_PASSWORD", "")
            ):
                raise ValueError("The password of the PDF is not correct.")
            native_text_pages = [
                page_has_usable_text_layer(pdf_document.load_page(page_index))
                for page_index in range(pdf_document.page_count)
            ]
            page_ocr_regions = [
                (
                    hybrid_ocr_regions(pdf_document.load_page(page_index))
                    if native_text_pages[page_index]
                    else [pdf_document.load_page(page_index).rect]
                )
                for page_index in range(pdf_document.page_count)
            ]
            page_native_image_regions = [
                (
                    native_image_regions(pdf_document.load_page(page_index))
                    if native_text_pages[page_index]
                    else []
                )
                for page_index in range(pdf_document.page_count)
            ]
            structure = None
            if any(page_ocr_regions):
                report_progress(
                    status_path,
                    "Loading OCR, layout and table models (first use may take several minutes)...",
                )
                os.environ.setdefault("PADDLE_PDX_MODEL_SOURCE", "BOS")
                os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
                _dll_handles = configure_gpu_dlls()

                from paddleocr import PPStructureV3

                original_stdout, original_stderr = sys.stdout, sys.stderr
                sys.stdout = DownloadProgressStream(original_stdout, status_path)
                sys.stderr = DownloadProgressStream(original_stderr, status_path)
                try:
                    structure = PPStructureV3(
                        lang=language,
                        device="gpu:0",
                        use_doc_orientation_classify=True,
                        # Only useful for photographed or curved pages.
                        use_doc_unwarping=unwarp,
                        # This classifier flips upright Greek lines upside down.
                        # Whole-page rotation is still detected above.
                        use_textline_orientation=False,
                        use_table_recognition=True,
                        use_formula_recognition=False,
                        use_chart_recognition=False,
                        format_block_content=True,
                        text_det_limit_side_len=OCR_TEXT_DETECTION_LIMIT,
                        text_det_limit_type="max",
                        text_det_box_thresh=0.5,
                    )
                finally:
                    sys.stdout, sys.stderr = original_stdout, original_stderr
            else:
                report_progress(status_path, "Using text already embedded in the PDF; OCR is not needed.")

            for page_index in range(pdf_document.page_count):
                page = pdf_document.load_page(page_index)
                page_number = page_index + 1
                total_pages = pdf_document.page_count
                # A Word section is the closest editable equivalent of a PDF
                # page: it lets mixed portrait/landscape PDFs retain their
                # original geometry without rasterising the entire page.
                section = (
                    document.sections[0]
                    if page_index == 0
                    else document.add_section(WD_SECTION.NEW_PAGE)
                )
                configure_section_from_pdf_page(section, page)
                if (
                    native_text_pages[page_index]
                    and not page_ocr_regions[page_index]
                    and not page_native_image_regions[page_index]
                ):
                    report_progress(
                        status_path,
                        f"Extracting digital text from page {page_number} of {total_pages}...",
                    )
                    add_digital_page_text(document, page, section)
                elif native_text_pages[page_index]:
                    if page_ocr_regions[page_index] and structure is None:
                        raise RuntimeError("The OCR engine was not initialized for a hybrid page.")
                    report_progress(
                        status_path,
                        f"Analyzing hybrid page {page_number} of {total_pages}...",
                    )
                    add_hybrid_page_content(
                        document,
                        page,
                        page_ocr_regions[page_index],
                        structure,
                        section,
                        page_native_image_regions[page_index],
                        fix_greek,
                    )
                else:
                    if structure is None:
                        raise RuntimeError("The OCR engine was not initialized for a scanned page.")
                    render_scale = render_scale_for_page(page)
                    report_progress(
                        status_path,
                        f"Analyzing scanned page {page_number} of {total_pages} at {render_scale:.1f}x...",
                    )
                    page_image = prepare_scanned_page_image(page)
                    results = predict_layout(structure, page_image)
                    produced_blocks = False
                    for result in results:
                        if add_layout_blocks(document, result, page_image, section, fix_greek=fix_greek):
                            produced_blocks = True
                    if not produced_blocks:
                        add_fallback_region_image(document, page_image, section)
        report_progress(status_path, "Creating Word document...")
        output_path = Path(output_path)
        if not output_path.parent.is_dir():
            raise RuntimeError("The selected output folder does not exist.")

        # Never write directly to the user's destination.  A native-library
        # crash or a cancelled conversion can otherwise leave a corrupt DOCX.
        temporary_output = None
        try:
            with tempfile.NamedTemporaryFile(
                prefix=f".{output_path.stem}_",
                suffix=".docx",
                dir=output_path.parent,
                delete=False,
            ) as output_file:
                temporary_output = Path(output_file.name)
            document.save(temporary_output)
            if not temporary_output.is_file() or temporary_output.stat().st_size == 0:
                raise RuntimeError("Word document creation did not produce an output file.")
            os.replace(temporary_output, output_path)
            temporary_output = None
        finally:
            if temporary_output is not None:
                try:
                    temporary_output.unlink(missing_ok=True)
                except OSError:
                    pass


if __name__ == "__main__":
    error_destination = Path(sys.argv[4])
    try:
        convert(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[5], unwarp="--unwarp" in sys.argv[6:])
    except Exception as exc:
        error_destination.write_text(
            json.dumps(
                {
                    "message": f"OCR conversion failed: {exc}",
                    "traceback": traceback.format_exc(),
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        raise
