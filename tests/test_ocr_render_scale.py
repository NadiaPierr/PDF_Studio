"""Tests for the OCR render scale chosen from PDF page dimensions."""

from pathlib import Path
import sys
from types import SimpleNamespace

import fitz
import numpy as np
import pytest
from PIL import Image


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ocr_to_word_worker import (
    TARGET_OCR_SCALE,
    image_needs_denoising,
    preprocess_ocr_image,
    render_scale_for_page,
)


def page_with_size(width, height):
    """Return the minimum page-like object needed by ``render_scale_for_page``."""
    return SimpleNamespace(rect=fitz.Rect(0, 0, width, height))


@pytest.mark.parametrize(
    ("width", "height", "expected_scale"),
    [
        # A small receipt and a normal A4 page are rendered at about 300 DPI.
        (200, 300, TARGET_OCR_SCALE),
        (595, 842, TARGET_OCR_SCALE),
        # A large page must not request an unnecessarily memory-heavy render.
        (2000, 3000, 4200 / 3000),
    ],
)
def test_render_scale_uses_safe_range_for_page_sizes(width, height, expected_scale):
    scale = render_scale_for_page(page_with_size(width, height))

    assert scale == pytest.approx(expected_scale)
    assert 1.25 <= scale <= TARGET_OCR_SCALE


def test_render_scale_is_independent_of_page_orientation():
    portrait_scale = render_scale_for_page(page_with_size(595, 842))
    landscape_scale = render_scale_for_page(page_with_size(842, 595))

    assert landscape_scale == pytest.approx(portrait_scale)


def test_render_scale_handles_zero_dimensions_defensively():
    scale = render_scale_for_page(page_with_size(0, 0))

    assert scale == pytest.approx(TARGET_OCR_SCALE)


def test_noise_detection_leaves_clean_pages_untouched():
    clean = Image.new("RGB", (300, 300), "white")

    assert image_needs_denoising(clean) is False


def test_impulse_noise_is_detected_and_reduced_before_ocr():
    rng = np.random.default_rng(7)
    pixels = np.full((300, 300, 3), 245, dtype=np.uint8)
    noise_mask = rng.random((300, 300)) < 0.10
    pixels[noise_mask] = 0
    noisy = Image.fromarray(pixels, mode="RGB")

    processed = preprocess_ocr_image(noisy)

    assert image_needs_denoising(noisy) is True
    assert np.asarray(processed).std() < np.asarray(noisy).std()
