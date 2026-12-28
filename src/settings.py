"""Choices and recent files that the application remembers between launches."""

import json
import os
from pathlib import Path
import tempfile


MAX_RECENT = 5
DEFAULTS = {
    "theme": "System",
    "side_panel": True,
    "thumbnails": True,
    "maximized": True,
    "window": None,  # [width, height, x, y]
    "printer": "",  # The one used last
    "recent": [],
}


def settings_path():
    base = os.environ.get("APPDATA") or Path.home() / ".config"
    return Path(base) / "PDF Studio" / "settings.json"


def is_valid(key, value):
    if key == "theme":
        return value in ("System", "Light", "Dark")
    if key == "window":
        return value is None or (
            isinstance(value, list) and len(value) == 4 and all(type(part) is int for part in value)
        )
    if key == "printer":
        return isinstance(value, str)
    if key == "recent":
        return isinstance(value, list) and all(isinstance(path, str) for path in value)
    return isinstance(value, bool)


class Settings:
    """Values kept in a small file. A missing or damaged file means the defaults."""

    def __init__(self, path=None):
        self.path = Path(path) if path else settings_path()
        self.values = dict(DEFAULTS, recent=[])
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(stored, dict):
            self.values.update(
                (key, stored[key]) for key in DEFAULTS
                if key in stored and is_valid(key, stored[key])
            )

    def __getitem__(self, key):
        return self.values[key]

    def update(self, **changes):
        """Change some values and write them. Failing to write never stops the app."""
        if all(self.values[key] == value for key, value in changes.items()):
            return
        self.values.update(changes)
        temporary = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            handle, temporary = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                json.dump(self.values, file, ensure_ascii=False, indent=2)
            os.replace(temporary, self.path)
        except OSError:
            if temporary is not None:
                Path(temporary).unlink(missing_ok=True)

    def add_recent(self, path):
        path = str(Path(path).resolve())
        self.update(recent=[path, *self._without(path)][:MAX_RECENT])

    def remove_recent(self, path):
        self.update(recent=self._without(str(path)))

    def _without(self, path):
        return [other for other in self["recent"] if os.path.normcase(other) != os.path.normcase(path)]
