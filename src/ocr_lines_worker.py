"""Read the words of scanned pages. Runs in the Python that has the OCR libraries.

    ocr_lines_worker.py input.pdf output.json language errors.txt status.txt pages

The result is {page index: [line, ...]}, where a line is a list of [word, corners] and the
corners are points of the page as it is shown.
"""

import json
import os
from pathlib import Path
import sys
import traceback

import fitz
import numpy as np
from PIL import Image

from ocr_homoglyphs import fix_mixed_scripts
from ocr_lines import turn_back, word_quads
import ocr_to_word_worker as shared


def load_reader(language, status_path):
    shared.report_progress(
        status_path, "Loading the reading models (first use may take several minutes)..."
    )
    os.environ.setdefault("PADDLE_PDX_MODEL_SOURCE", "BOS")
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
    load_reader.dll_handles = shared.configure_gpu_dlls()
    from paddleocr import PaddleOCR

    outputs = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = (
        shared.DownloadProgressStream(output, status_path) for output in outputs
    )
    try:
        return PaddleOCR(
            lang=language,
            device="gpu:0",
            use_doc_orientation_classify=True,
            # Straightening would move the text away from its place on the page.
            use_doc_unwarping=False,
            use_textline_orientation=False,
            text_det_limit_side_len=shared.OCR_TEXT_DETECTION_LIMIT,
            text_det_limit_type="max",
            text_det_box_thresh=0.5,
            text_rec_score_thresh=0.5,
        )
    finally:
        sys.stdout, sys.stderr = outputs


def read_page(reader, page, language):
    scale = shared.render_scale_for_page(page)
    # Notes that the user added are text already.
    pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False, annots=False)
    picture = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
    picture = np.asarray(shared.preprocess_ocr_image(picture).convert("RGB"))
    height, width = picture.shape[:2]
    lines = []
    for result in reader.predict(np.ascontiguousarray(picture[:, :, ::-1])):
        angle = int((result.get("doc_preprocessor_res") or {}).get("angle") or 0) % 360
        upright = np.ascontiguousarray(np.rot90(picture, angle // 90))
        for text, polygon in zip(result["rec_texts"], result["rec_polys"]):
            if language == "el":
                text = fix_mixed_scripts(text)
            line = []
            for word, corners in word_quads(upright, polygon, text):
                corners = turn_back(corners, angle, width, height)
                corners *= (page.rect.width / width, page.rect.height / height)
                line.append([word, np.round(corners, 2).tolist()])
            if line:
                lines.append(line)
    return lines


def main(pdf_path, output_path, language, status_path, pages):
    with shared.acquire_conversion_lock(), fitz.open(pdf_path) as document:
        if document.needs_pass and not document.authenticate(
            os.environ.get("PDF_STUDIO_PASSWORD", "")
        ):
            raise ValueError("The password of the PDF is not correct.")
        reader = load_reader(language, status_path)
        result = {}
        for number, index in enumerate(pages, 1):
            shared.report_progress(status_path, f"Analyzing page {number} of {len(pages)}...")
            result[index] = read_page(reader, document[index], language)
    Path(output_path).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    source, output, chosen_language, errors, status, page_list = sys.argv[1:7]
    try:
        main(source, output, chosen_language, status, [int(p) for p in page_list.split(",")])
    except Exception as exc:
        Path(errors).write_text(
            json.dumps(
                {"message": f"Reading the pages failed: {exc}",
                 "traceback": traceback.format_exc()},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        raise
