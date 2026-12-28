"""Tests for the remembered settings and recent files."""

import json
from pathlib import Path
import sys

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from settings import DEFAULTS, MAX_RECENT, Settings


def test_settings_are_remembered(tmp_path):
    path = tmp_path / "folder" / "settings.json"
    Settings(path).update(theme="Dark", side_panel=False, window=[1000, 700, -20, 5])
    reopened = Settings(path)
    assert reopened["theme"] == "Dark"
    assert reopened["side_panel"] is False
    assert reopened["window"] == [1000, 700, -20, 5]
    assert reopened["thumbnails"] is True
    assert [file.name for file in path.parent.iterdir()] == ["settings.json"]


@pytest.mark.parametrize("content", ["", "{", "[]", "null", '{"theme": 5, "window": "x", "recent": [1]}'])
def test_a_damaged_file_means_the_defaults(tmp_path, content):
    path = tmp_path / "settings.json"
    path.write_text(content, encoding="utf-8")
    assert Settings(path).values == DEFAULTS


def test_one_bad_value_does_not_discard_the_others(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"theme": "Dark", "maximized": "yes"}), encoding="utf-8")
    settings = Settings(path)
    assert settings["theme"] == "Dark" and settings["maximized"] is True


def test_recent_files_are_ordered_unique_and_limited(tmp_path):
    settings = Settings(tmp_path / "settings.json")
    files = [tmp_path / f"αρχείο{number}.pdf" for number in range(MAX_RECENT + 2)]
    for file in files:
        settings.add_recent(file)
    settings.add_recent(files[3])
    names = [Path(path).name for path in Settings(settings.path)["recent"]]
    assert names == ["αρχείο3.pdf", "αρχείο6.pdf", "αρχείο5.pdf", "αρχείο4.pdf", "αρχείο2.pdf"]
    settings.remove_recent(settings["recent"][0])
    assert len(settings["recent"]) == MAX_RECENT - 1
    assert DEFAULTS["recent"] == []


def test_an_unwritable_place_is_ignored(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    settings = Settings(blocker / "settings.json")
    settings.update(theme="Light")
    assert settings["theme"] == "Light"
