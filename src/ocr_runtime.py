"""Find the Python that runs OCR.

From source it is the current one. The installed application does not include the
very large OCR libraries; ``setup_ocr.ps1`` installs them separately and records
where in a small text file.
"""

from contextlib import contextmanager
import ctypes
import os
from pathlib import Path
import subprocess
import sys


WORKER = "ocr_to_word_worker.py"
LINES_WORKER = "ocr_lines_worker.py"
# Set by the packaged application for its own libraries; they would confuse another Python.
PRIVATE_VARIABLES = ("TCL_LIBRARY", "TK_LIBRARY", "PYTHONHOME", "PYTHONPATH")


def is_packaged():
    return getattr(sys, "frozen", False)


def bundled_path(name):
    """Return a file next to the source code, also inside the packaged application."""
    return Path(__file__).resolve().parent / name


def ocr_pointer():
    base = os.environ.get("LOCALAPPDATA") or Path.home()
    return Path(base) / "PDF Studio" / "ocr-python.txt"


def ocr_command(script=WORKER):
    """Return the start of the OCR command line, or None when OCR is not set up."""
    if not is_packaged():
        return [sys.executable, str(Path(__file__).with_name(script))]
    try:
        python = Path(ocr_pointer().read_text(encoding="utf-8-sig").strip())
    except (OSError, UnicodeDecodeError):
        return None
    worker = bundled_path("ocr") / script
    return [str(python), str(worker)] if python.is_file() and worker.is_file() else None


def ocr_environment(**extra):
    environment = {**os.environ, **extra}
    if is_packaged():
        for name in PRIVATE_VARIABLES:
            environment.pop(name, None)
    return environment


@contextmanager
def without_private_libraries():
    """Start another program without passing on the application's own DLL folder.

    Windows hands that folder to child processes, where its libraries could be loaded
    in place of the ones the other Python needs.
    """
    if not is_packaged() or sys.platform != "win32":
        yield
        return
    set_folder = ctypes.windll.kernel32.SetDllDirectoryW
    set_folder(None)
    try:
        yield
    finally:
        set_folder(ctypes.c_wchar_p(sys._MEIPASS))


def open_ocr_setup():
    """Start the setup in its own window, where its progress can be followed."""
    with without_private_libraries():
        subprocess.Popen(
            [
                "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                str(bundled_path("ocr") / "setup_ocr.ps1"),
            ],
            env=ocr_environment(),
            creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
        )
