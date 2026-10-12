"""Tests for deciding whether OCR is necessary for a PDF page."""

from pathlib import Path
from io import BytesIO
import sys

import fitz
import pytest
from PIL import Image


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ocr_to_word_worker import (
    MINIMUM_DIGITAL_ALPHANUMERIC_CHARACTERS,
    MINIMUM_DIGITAL_TEXT_CHARACTERS,
    embedded_image_regions,
    hybrid_ocr_regions,
    native_image_regions,
    page_has_usable_text_layer,
)


def page_with_text(text):
    """Create an in-memory PDF page with an embedded text layer."""
    document = fitz.open()
    page = document.new_page()
    page.insert_textbox(page.rect + (36, 36, -36, -36), text, fontsize=12)
    return document, page


def test_page_with_sufficient_embedded_text_skips_ocr():
    document, page = page_with_text(
        "This PDF already contains enough selectable embedded text to avoid OCR."
    )
    try:
        assert page_has_usable_text_layer(page) is True
    finally:
        document.close()


@pytest.mark.parametrize(
    "text",
    [
        "7",  # A page number alone must not bypass OCR.
        "A" * (MINIMUM_DIGITAL_TEXT_CHARACTERS - 1),
        "!" * MINIMUM_DIGITAL_TEXT_CHARACTERS,
        "A" * (MINIMUM_DIGITAL_ALPHANUMERIC_CHARACTERS - 1)
        + "!" * (MINIMUM_DIGITAL_TEXT_CHARACTERS - MINIMUM_DIGITAL_ALPHANUMERIC_CHARACTERS + 1),
    ],
)
def test_page_without_a_usable_text_layer_requires_ocr(text):
    document, page = page_with_text(text)
    try:
        assert page_has_usable_text_layer(page) is False
    finally:
        document.close()


def png_bytes(width=300, height=200):
    stream = BytesIO()
    Image.new("RGB", (width, height), "white").save(stream, format="PNG")
    return stream.getvalue()


def test_hybrid_page_ocr_targets_image_without_embedded_text():
    document = fitz.open()
    page = document.new_page(width=600, height=800)
    page.insert_textbox(
        fitz.Rect(30, 30, 270, 180),
        "This is genuine selectable digital text outside the scanned region.",
        fontsize=12,
    )
    image_rect = fitz.Rect(300, 220, 570, 420)
    page.insert_image(image_rect, stream=png_bytes(270, 200))
    try:
        assert page_has_usable_text_layer(page) is True
        assert embedded_image_regions(page) == [image_rect]
        assert hybrid_ocr_regions(page) == [image_rect]
    finally:
        document.close()


def test_searchable_scan_does_not_ocr_full_page_image_twice():
    document = fitz.open()
    page = document.new_page(width=600, height=800)
    image_rect = fitz.Rect(20, 20, 580, 780)
    page.insert_image(image_rect, stream=png_bytes(560, 760))
    page.insert_textbox(
        fitz.Rect(50, 60, 550, 180),
        "This existing OCR text layer already covers the scanned page image.",
        fontsize=12,
    )
    try:
        assert page_has_usable_text_layer(page) is True
        assert hybrid_ocr_regions(page) == []
        assert native_image_regions(page) == []
    finally:
        document.close()


def test_smaller_digital_image_with_native_overlay_is_preserved_without_ocr():
    document = fitz.open()
    page = document.new_page(width=600, height=800)
    image_rect = fitz.Rect(300, 220, 570, 420)
    page.insert_image(image_rect, stream=png_bytes(270, 200))
    page.insert_textbox(
        fitz.Rect(320, 250, 550, 350),
        "Selectable text already associated with this digital image.",
        fontsize=11,
    )
    try:
        assert hybrid_ocr_regions(page) == []
        assert native_image_regions(page) == [image_rect]
    finally:
        document.close()
