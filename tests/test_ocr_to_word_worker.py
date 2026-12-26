"""Tests for the Word-document helpers used by the OCR worker."""

from docx import Document
from docx.oxml.ns import qn
from docx.enum.text import WD_ALIGN_PARAGRAPH
from PIL import Image, ImageDraw, ImageFont
from pathlib import Path
import os
import pytest
import numpy as np
import fitz

from types import SimpleNamespace

from src.ocr_to_word_worker import (
    add_digital_page_text,
    add_html_table,
    add_layout_blocks,
    add_text_block,
    configure_section_from_pdf_page,
    normalized_text_lines,
    native_font_family,
    order_positioned_items,
    predict_layout,
)


def test_add_html_table_creates_a_simple_table_with_cell_text():
    document = Document()

    add_html_table(
        document,
        "<table><tr><td>Name</td><td>Score</td></tr>"
        "<tr><td>Ada</td><td>10</td></tr></table>",
    )

    assert len(document.tables) == 1
    table = document.tables[0]
    assert len(table.rows) == 2
    assert len(table.columns) == 2
    assert [[cell.text for cell in row.cells] for row in table.rows] == [
        ["Name", "Score"],
        ["Ada", "10"],
    ]


def test_add_html_table_supports_headers_line_breaks_and_merged_cells():
    document = Document()

    add_html_table(
        document,
        "<table>"
        "<tr><th colspan='2'>Results</th></tr>"
        "<tr><td rowspan='2'>Ada<br>Smith</td><td>First</td></tr>"
        "<tr><td>Second</td></tr>"
        "</table>",
    )

    table = document.tables[0]
    assert len(table.rows) == 3
    assert len(table.columns) == 2
    assert table.cell(0, 0).text == "Results"
    assert table.cell(0, 1).text == "Results"
    assert table.cell(0, 0).paragraphs[0].runs[0].bold is True
    assert table.cell(1, 0).text == "Ada\nSmith"
    assert table.cell(2, 0).text == "Ada\nSmith"
    assert table.cell(1, 1).text == "First"
    assert table.cell(2, 1).text == "Second"


def test_add_html_table_falls_back_to_a_paragraph_when_no_rows_are_parsed():
    document = Document()
    html = "Not a table at all"

    add_html_table(document, html)

    assert not document.tables
    assert [paragraph.text for paragraph in document.paragraphs] == [html]


def test_add_html_table_handles_empty_html_without_creating_a_table():
    document = Document()

    add_html_table(document, "")

    assert not document.tables
    assert len(document.paragraphs) == 1
    assert document.paragraphs[0].text == ""


def test_add_layout_blocks_sorts_and_formats_mixed_ocr_content():
    """OCR blocks must follow their visual reading order in the DOCX."""
    document = Document()
    page_image = Image.new("RGB", (400, 300), "white")
    section = document.sections[0]

    # Deliberately provide the blocks out of order, as can happen in OCR output.
    result = {
        "parsing_res_list": [
            {"block_label": "image", "block_bbox": [20, 220, 120, 280]},
            {"block_label": "table", "block_content": "<table><tr><td>Cell</td></tr></table>", "block_bbox": [20, 160, 180, 200]},
            {"block_label": "text", "block_content": "Opening paragraph", "block_bbox": [20, 80, 250, 110]},
            {"block_label": "title", "block_content": "Document title", "block_bbox": [20, 20, 250, 50]},
        ]
    }

    add_layout_blocks(document, result, page_image, section)

    body_children = list(document.element.body)
    assert [child.tag for child in body_children[:-1]] == [
        qn("w:p"),
        qn("w:p"),
        qn("w:tbl"),
        qn("w:p"),
    ]
    assert [paragraph.text for paragraph in document.paragraphs[:2]] == [
        "Document title",
        "Opening paragraph",
    ]
    assert document.paragraphs[0].style.name == "Heading 1"
    assert document.tables[0].cell(0, 0).text == "Cell"
    assert list(body_children[3].iter(qn("w:drawing")))


def test_ocr_title_infers_centering_bold_and_visual_font_size():
    document = Document()
    page_image = Image.new("RGB", (1200, 1600), "white")

    add_text_block(
        document,
        "Document title",
        "title",
        bbox=[240, 80, 960, 150],
        page_image=page_image,
        section=document.sections[0],
        gap_after_pixels=35,
    )

    paragraph = document.paragraphs[0]
    assert paragraph.style.name == "Heading 1"
    assert paragraph.alignment == WD_ALIGN_PARAGRAPH.CENTER
    assert paragraph.runs[0].bold is True
    assert paragraph.runs[0].font.size.pt >= 14
    assert paragraph.paragraph_format.space_after.pt > 2


def test_ocr_caption_is_italic_and_centered():
    document = Document()
    page_image = Image.new("RGB", (1200, 1600), "white")

    add_text_block(
        document,
        "Figure 1",
        "figure_caption",
        bbox=[420, 800, 780, 835],
        page_image=page_image,
        section=document.sections[0],
    )

    paragraph = document.paragraphs[0]
    assert paragraph.style.name == "Caption"
    assert paragraph.alignment == WD_ALIGN_PARAGRAPH.CENTER
    assert paragraph.runs[0].italic is True


def test_reading_order_keeps_columns_together():
    blocks = [
        {"text": "right 1", "bbox": [220, 80, 380, 110]},
        {"text": "left 1", "bbox": [20, 80, 180, 110]},
        {"text": "right 2", "bbox": [220, 130, 380, 160]},
        {"text": "left 2", "bbox": [20, 130, 180, 160]},
    ]

    ordered = order_positioned_items(blocks, lambda item: item["bbox"], 400)

    assert [item["text"] for item in ordered] == [
        "left 1",
        "left 2",
        "right 1",
        "right 2",
    ]


def test_digital_text_retains_span_formatting():
    page = SimpleNamespace(
        rect=SimpleNamespace(width=600),
        get_text=lambda _kind: {
            "blocks": [
                {
                    "type": 0,
                    "bbox": [60, 40, 540, 80],
                    "lines": [
                        {
                            "spans": [
                                {
                                    "text": "Styled",
                                    "font": "ABCDEF+Arial",
                                    "size": 14,
                                    "flags": 18,
                                    "color": 0x123456,
                                }
                            ]
                        }
                    ],
                }
            ]
        },
    )
    document = Document()

    add_digital_page_text(document, page)

    run = document.paragraphs[0].runs[0]
    assert run.text == "Styled"
    assert run.bold is True
    assert run.italic is True
    assert run.font.name == "Arial"
    assert run.font.size.pt == 14
    assert str(run.font.color.rgb) == "123456"


def test_ocr_postprocessing_joins_only_line_break_hyphenation():
    assert normalized_text_lines("μετα-\nτροπή\nPDF-123") == ["μετατροπή", "PDF-123"]


def test_predict_layout_uses_contiguous_bgr_pixels():
    image = Image.new("RGB", (2, 3), (10, 20, 30))
    engine = SimpleNamespace(predict=lambda pixels: pixels)
    pixels = predict_layout(engine, image)
    assert pixels.flags.c_contiguous
    assert pixels[0, 0].tolist() == [30, 20, 10]


def test_layout_falls_back_to_recognized_lines():
    document = Document()
    result = {
        "parsing_res_list": [],
        "overall_ocr_res": {
            "rec_texts": ["Recovered text"],
            "rec_boxes": np.array([[10, 10, 90, 30]]),
        },
    }
    assert add_layout_blocks(document, result, Image.new("RGB", (100, 100)), document.sections[0])
    assert document.paragraphs[0].text == "Recovered text"


def test_empty_layout_reports_no_content():
    document = Document()
    assert not add_layout_blocks(document, {}, Image.new("RGB", (100, 100)), document.sections[0])
    assert not document.paragraphs


def render_font_line(image, filename, text, size, x, y, color):
    font_path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / filename
    if not font_path.is_file():
        pytest.skip(f"Windows font unavailable: {filename}")
    font = ImageFont.truetype(str(font_path), size)
    left, top, right, bottom = font.getbbox(text)
    ImageDraw.Draw(image).text((x - left + 6, y - top + 6), text, font=font, fill=color)
    return [x, y, x + right - left + 12, y + bottom - top + 12]


def test_ocr_preserves_distinct_line_fonts_sizes_and_styles():
    image = Image.new("RGB", (1400, 700), "white")
    text1 = "The quick brown fox jumps 123"
    text2 = "The second line is italic"
    bbox1 = render_font_line(image, "arialbd.ttf", text1, 48, 30, 50, "#123456")
    bbox2 = render_font_line(image, "timesi.ttf", text2, 64, 30, 160, "black")
    result = {
        "parsing_res_list": [{"label": "text", "content": text1 + "\n" + text2, "bbox": [0, 0, 1400, 300]}],
        "overall_ocr_res": {"rec_texts": [text1, text2], "rec_boxes": np.array([bbox1, bbox2]), "rec_scores": [0.99, 0.99]},
    }
    document = Document()
    add_layout_blocks(document, result, image, document.sections[0], source_size_points=(350, 175))
    runs = [run for run in document.paragraphs[0].runs if run.text.strip()]
    assert [run.font.name for run in runs] == ["Arial", "Times New Roman"]
    assert [run.font.size.pt for run in runs] == pytest.approx([12, 16], abs=1)
    assert runs[0].bold and not runs[0].italic
    assert not runs[1].bold and runs[1].italic
    assert str(runs[0].font.color.rgb) == "123456"
    assert runs[1]._element.rPr.rFonts.get(qn("w:eastAsia")) == "Times New Roman"


def test_ocr_hybrid_region_uses_its_physical_size_for_font_metrics():
    image = Image.new("RGB", (600, 200), "white")
    text = "Sample text in a table"
    box = render_font_line(image, "calibri.ttf", text, 48, 20, 20, "black")
    result = {
        "parsing_res_list": [{"label": "table", "content": f"<table><tr><td>{text}</td></tr></table>", "bbox": [0, 0, 600, 200]}],
        "overall_ocr_res": {"rec_texts": [text], "rec_boxes": [box]},
    }
    document = Document()
    add_layout_blocks(document, result, image, document.sections[0], source_size_points=(150, 50))
    run = document.tables[0].cell(0, 0).paragraphs[0].runs[0]
    assert run.font.name == "Calibri"
    assert run.font.size.pt == pytest.approx(12, abs=1)


@pytest.mark.parametrize(("name", "expected"), [
    ("ABCDEF+Arial-BoldMT", "Arial"),
    ("TimesNewRomanPS-ItalicMT", "Times New Roman"),
    ("Times-Roman", "Times New Roman"),
    ("Courier-BoldOblique", "Courier New"),
    ("CustomDocumentFont", "CustomDocumentFont"),
])
def test_native_pdf_font_aliases_resolve_to_word_families(name, expected):
    assert native_font_family(name) == expected


def test_searchable_scan_infers_visible_font_from_image_without_rerunning_ocr():
    font_path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "timesbd.ttf"
    if not font_path.is_file():
        pytest.skip("Windows Times New Roman font unavailable")
    text = "The quick brown fox jumps 123"
    with fitz.open() as original, fitz.open() as scanned:
        source_page = original.new_page(width=400, height=250)
        source_page.insert_text((30, 80), text, fontsize=15, fontname="timescustom",
                                fontfile=str(font_path), color=(0.05, 0.2, 0.4))
        page = scanned.new_page(width=400, height=250)
        page.insert_image(page.rect, pixmap=source_page.get_pixmap(matrix=fitz.Matrix(4, 4)))
        page.insert_text((30, 80), text, fontsize=15, fontname="helv", render_mode=3)
        document = Document()
        configure_section_from_pdf_page(document.sections[0], page)
        add_digital_page_text(document, page)
    run = document.paragraphs[0].runs[0]
    assert run.text == text
    assert run.font.name == "Times New Roman"
    assert run.font.size.pt == pytest.approx(15, abs=1)
    assert run.bold is True
    assert run.italic is False
    assert run.font.color.rgb[2] >= 90


@pytest.mark.parametrize(("filename", "family", "text", "size"), [
    ("arial.ttf", "Arial", "\u0395\u03bb\u03bb\u03b7\u03bd\u03b9\u03ba\u03cc \u03ba\u03b5\u03af\u03bc\u03b5\u03bd\u03bf", 32),
    ("msyh.ttc", "Microsoft YaHei", "\u4e2d\u6587\u6587\u6863\u6d4b\u8bd5", 80),
])
def test_ocr_font_estimation_supports_greek_and_chinese(filename, family, text, size):
    image = Image.new("RGB", (1000, 200), "white")
    box = render_font_line(image, filename, text, size, 10, 10, "black")
    result = {
        "parsing_res_list": [{"label": "text", "content": text, "bbox": box}],
        "overall_ocr_res": {"rec_texts": [text], "rec_boxes": [box]},
    }
    document = Document()
    add_layout_blocks(document, result, image, document.sections[0], source_size_points=(250, 50))
    run = document.paragraphs[0].runs[0]
    assert run.font.name == family
    assert run.font.size.pt == pytest.approx(size / 4, abs=1)
    assert run._element.rPr.rFonts.get(qn("w:eastAsia")) == family


def test_ocr_font_metrics_use_original_scan_before_document_unwarping():
    original = Image.new("RGB", (1200, 1600), "white")
    corrected = Image.new("RGB", original.size, "white")
    text = "Font size before document correction"
    source_box = render_font_line(original, "timesi.ttf", text, 56, 150, 400, "black")
    source_line = original.crop(source_box)
    stretched = source_line.resize((round(source_line.width * 0.9), round(source_line.height * 1.65)))
    corrected.paste(stretched, (120, 310))
    box = [120, 310, 120 + stretched.width, 310 + stretched.height]
    result = {
        "doc_preprocessor_res": {"rot_img": np.asarray(original)[:, :, ::-1],
                                 "output_img": np.asarray(corrected)[:, :, ::-1]},
        "parsing_res_list": [{"label": "text", "content": text, "bbox": box}],
        "overall_ocr_res": {"rec_texts": [text], "rec_boxes": [box]},
    }
    document = Document()
    add_layout_blocks(document, result, original, document.sections[0], source_size_points=(300, 400))
    run = document.paragraphs[0].runs[0]
    assert run.font.name == "Times New Roman"
    assert run.font.size.pt == pytest.approx(14, abs=1)
    assert run.italic is True


def test_short_number_uses_font_metrics_without_assigning_a_family():
    image = Image.new("RGB", (300, 100), "white")
    box = render_font_line(image, "calibri.ttf", "1234", 48, 10, 10, "black")
    result = {"overall_ocr_res": {"rec_texts": ["1234"], "rec_boxes": [box]}}
    document = Document()
    add_layout_blocks(document, result, image, document.sections[0], source_size_points=(75, 25))
    run = document.paragraphs[0].runs[0]
    assert run.font.size.pt == 12
    assert run.font.name is None


def test_ocr_low_confidence_line_ignores_stray_ink_above_text():
    image = Image.new("RGB", (1100, 180), "white")
    text = "Sample text with descenders 123"
    box = render_font_line(image, "arial.ttf", text, 48, 15, 85, "black")
    box[1] = 0
    ImageDraw.Draw(image).rectangle((50, 5, 52, 7), fill="black")
    result = {"overall_ocr_res": {"rec_texts": [text], "rec_boxes": [box], "rec_scores": [0.7]}}
    document = Document()
    add_layout_blocks(document, result, image, document.sections[0], source_size_points=(275, 45))
    assert document.paragraphs[0].runs[0].font.size.pt == pytest.approx(12, abs=1)


def test_merged_paragraph_without_line_boxes_uses_body_size():
    document = Document()
    image = Image.new("RGB", (1200, 1600), "white")
    add_text_block(document, "A long paragraph " * 25, "text", [40, 100, 1100, 500],
                   image, document.sections[0])
    assert document.paragraphs[0].runs[0].font.size.pt == 11


def test_ocr_restores_visual_rows_and_indents_in_saved_word_file(tmp_path):
    image = Image.new("RGB", (1224, 1584), "white")
    document = Document()
    result = {
        "parsing_res_list": [{"label": "text", "content": "Firstline Second line",
                              "bbox": [200, 80, 600, 152]}],
        "overall_ocr_res": {
            "rec_texts": ["Second line", "line", "First"],
            "rec_boxes": [[200, 128, 490, 152], [365, 80, 430, 104], [240, 80, 350, 104]],
        },
    }
    add_layout_blocks(document, result, image, document.sections[0])
    path = tmp_path / "layout.docx"
    document.save(path)
    paragraph = Document(path).paragraphs[0]
    assert paragraph.text == "First line\nSecond line"
    assert paragraph.paragraph_format.first_line_indent.pt == 20
    assert paragraph.paragraph_format.left_indent.pt == 100 - document.sections[0].left_margin.pt
    assert paragraph.paragraph_format.line_spacing.pt == 24


def test_incomplete_ocr_fragments_keep_layout_text():
    document = Document()
    image = Image.new("RGB", (1224, 1584), "white")
    result = {
        "parsing_res_list": [{"label": "text", "content": "Full paragraph with numbers 123",
                              "bbox": [200, 80, 600, 152]}],
        "overall_ocr_res": {"rec_texts": ["Full paragraph"], "rec_boxes": [[200, 80, 490, 104]]},
    }
    add_layout_blocks(document, result, image, document.sections[0])
    assert document.paragraphs[0].text == "Full paragraph with numbers 123"


def test_page_layout_preserves_physical_gaps_and_image_size(tmp_path):
    document = Document()
    section = document.sections[0]
    image = Image.new("RGB", (1224, 1584), "white")
    result = {"parsing_res_list": [
        {"label": "text", "content": "Opening", "bbox": [200, 200, 400, 224]},
        {"label": "text", "content": "Next paragraph", "bbox": [200, 320, 500, 344]},
        {"label": "image", "bbox": [200, 400, 600, 600]},
    ]}
    add_layout_blocks(document, result, image, section)
    path = tmp_path / "layout.docx"
    document.save(path)
    saved = Document(path)
    assert saved.paragraphs[0].paragraph_format.space_before.pt == 100 - section.top_margin.pt
    assert saved.paragraphs[0].paragraph_format.space_after.pt == 48
    assert saved.inline_shapes[0].width.pt == 200
    assert saved.inline_shapes[0].height.pt == 100


def test_table_width_follows_source_geometry():
    document = Document()
    image = Image.new("RGB", (1224, 1584), "white")
    result = {"parsing_res_list": [
        {"label": "table", "content": "<table><tr><td colspan='2'>Heading</td></tr><tr><td>A</td><td>B</td></tr></table>",
         "bbox": [200, 200, 600, 400]}
    ]}
    add_layout_blocks(document, result, image, document.sections[0])
    table = document.tables[0]
    assert sum(column.width.pt for column in table.columns) == pytest.approx(200)
    assert table.cell(0, 0).width.pt == pytest.approx(200)


def test_dense_prose_reflows_as_justified_editable_paragraph():
    image = Image.new("RGB", (1224, 1584), "white")
    document = Document()
    texts = [
        "The original text is a long continuous paragraph",
        "with evenly spaced words and consistent margins",
        "so that Word can wrap the text naturally when",
        "the user changes its formatting and page size.",
    ]
    boxes = [[20, 100 + i * 44, 1170, 130 + i * 44] for i in range(len(texts))]
    result = {
        "parsing_res_list": [{"label": "text", "content": "\n".join(texts), "bbox": [20, 100, 1170, 262]}],
        "overall_ocr_res": {"rec_texts": texts, "rec_boxes": boxes},
    }
    add_layout_blocks(document, result, image, document.sections[0])
    paragraph = document.paragraphs[0]
    assert paragraph.text == " ".join(texts)
    assert paragraph.alignment == WD_ALIGN_PARAGRAPH.JUSTIFY
    assert document.sections[0].left_margin.pt == 10
    assert document.sections[0].right_margin.pt == 27
