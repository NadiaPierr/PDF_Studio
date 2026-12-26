"""Tests for the Word to PDF backend selection and validation."""

from pathlib import Path
import sys

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import word_to_pdf


def test_convert_word_to_pdf_uses_fallback_backend(tmp_path, monkeypatch):
    source = tmp_path / "sample.docx"
    output = tmp_path / "sample.pdf"
    source.write_bytes(b"word")

    def unavailable(_source, _output):
        raise word_to_pdf.BackendUnavailable("Word unavailable")

    def fallback(_source, target):
        target.write_bytes(b"%PDF-1.7")

    monkeypatch.setattr(word_to_pdf, "_convert_with_microsoft_word", unavailable)
    monkeypatch.setattr(word_to_pdf, "_convert_with_libreoffice", fallback)

    assert word_to_pdf.convert_word_to_pdf(source, output) == output.resolve()
    assert output.read_bytes().startswith(b"%PDF")


def test_convert_word_to_pdf_rejects_unsupported_input(tmp_path):
    source = tmp_path / "notes.txt"
    source.write_text("hello", encoding="utf-8")

    with pytest.raises(ValueError, match=r"\.doc"):
        word_to_pdf.convert_word_to_pdf(source, tmp_path / "notes.pdf")


def test_convert_word_to_pdf_reports_all_unavailable_backends(tmp_path, monkeypatch):
    source = tmp_path / "sample.doc"
    source.write_bytes(b"word")

    def unavailable(_source, _output):
        raise word_to_pdf.BackendUnavailable("not available")

    monkeypatch.setattr(word_to_pdf, "_convert_with_microsoft_word", unavailable)
    monkeypatch.setattr(word_to_pdf, "_convert_with_libreoffice", unavailable)

    with pytest.raises(word_to_pdf.WordToPdfError, match="Microsoft Word or LibreOffice"):
        word_to_pdf.convert_word_to_pdf(source, tmp_path / "sample.pdf")
