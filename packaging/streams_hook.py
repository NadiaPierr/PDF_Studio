"""A windowed program has no console; keep its error messages in a file instead."""

import os
from pathlib import Path
import sys


def open_log():
    try:
        folder = Path(os.environ["APPDATA"]) / "PDF Studio"
        folder.mkdir(parents=True, exist_ok=True)
        return open(folder / "errors.log", "w", encoding="utf-8", errors="replace", buffering=1)
    except (KeyError, OSError):
        return open(os.devnull, "w", encoding="utf-8")


if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open_log()
