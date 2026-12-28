"""Tests for finding the Python that runs OCR."""

from pathlib import Path
import sys

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import ocr_runtime


@pytest.fixture
def packaged(tmp_path, monkeypatch):
    """Pretend to be the installed application, with its OCR files in place."""
    worker = tmp_path / "app" / "ocr" / ocr_runtime.WORKER
    worker.parent.mkdir(parents=True)
    worker.write_text("")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(ocr_runtime, "bundled_path", lambda name: tmp_path / "app" / name)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    return tmp_path


def test_source_runs_the_worker_with_the_same_python():
    python, worker = ocr_runtime.ocr_command()
    assert python == sys.executable
    assert Path(worker).is_file()


def test_installed_app_without_setup_has_no_ocr(packaged):
    assert ocr_runtime.ocr_command() is None


@pytest.mark.parametrize("mark", ["", "\ufeff"])
def test_installed_app_uses_the_recorded_python(packaged, mark):
    python = packaged / "Ελληνικός φάκελος" / "python.exe"
    python.parent.mkdir()
    python.write_text("")
    pointer = ocr_runtime.ocr_pointer()
    pointer.parent.mkdir(parents=True)
    pointer.write_text(f"{mark}{python}\n", encoding="utf-8")
    assert ocr_runtime.ocr_command() == [
        str(python), str(packaged / "app" / "ocr" / ocr_runtime.WORKER)
    ]
    python.unlink()
    assert ocr_runtime.ocr_command() is None


def test_libraries_of_the_app_are_hidden_from_the_other_python(packaged, monkeypatch):
    monkeypatch.setenv("TCL_LIBRARY", "inside the app")
    environment = ocr_runtime.ocr_environment(PDF_STUDIO_PASSWORD="x")
    assert "TCL_LIBRARY" not in environment
    assert environment["PDF_STUDIO_PASSWORD"] == "x"
