# PyInstaller recipe; build.ps1 runs it.
from pathlib import Path
import sys

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
)

ROOT = Path(SPECPATH).parent
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))
from version import __version__

numbers = tuple(int(part) for part in __version__.split(".")) + (0,)
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("FileDescription", "PDF Studio"),
            StringStruct("ProductName", "PDF Studio"),
            StringStruct("FileVersion", __version__),
            StringStruct("ProductVersion", __version__),
        ])]),
        VarFileInfo([VarStruct("Translation", [1033, 1200])]),
    ],
)

analysis = Analysis(
    [str(SRC / "main.py")],
    pathex=[str(SRC)],
    datas=[
        (str(SRC / "app_icon.ico"), "."),
        # OCR runs in another Python, so it needs the files themselves.
        *((str(SRC / name), "ocr") for name in (
            "ocr_to_word_worker.py", "ocr_lines_worker.py", "ocr_lines.py", "ocr_typography.py",
            "ocr_homoglyphs.py",
        )),
        (str(ROOT / "packaging" / "setup_ocr.ps1"), "ocr"),
        (str(ROOT / "requirements-ocr.txt"), "ocr"),
    ],
    hiddenimports=["pythoncom", "win32com.client", "win32print", "win32gui", "win32con", "fontTools.fontBuilder"],
    runtime_hooks=[str(ROOT / "packaging" / "streams_hook.py")],
    excludes=["paddle", "paddleocr", "paddlex", "torch", "matplotlib", "pytest", "IPython"],
)
# Video support of OpenCV: large and never used.
analysis.binaries = [entry for entry in analysis.binaries if "videoio_ffmpeg" not in entry[0]]
archive = PYZ(analysis.pure)
program = EXE(
    archive, analysis.scripts, exclude_binaries=True, name="PDF Studio", console=False,
    icon=str(SRC / "app_icon.ico"), version=version_info, upx=False,
)
COLLECT(program, analysis.binaries, analysis.datas, name="PDF Studio", upx=False)
