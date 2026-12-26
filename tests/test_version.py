"""Keep the application version and the README changelog in step."""

from pathlib import Path
import re

from src.version import __version__


README = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")


def test_readme_header_matches_application_version():
    header = re.search(r"^Version (\S+) \(\d{4}-\d{2}-\d{2}\)$", README, re.MULTILINE)
    assert header and header.group(1) == __version__


def test_changelog_starts_with_current_version_and_descends():
    versions = re.findall(r"^- (\d+\.\d+\.\d+): ", README, re.MULTILINE)
    assert versions[0] == __version__
    numbers = [tuple(map(int, version.split("."))) for version in versions]
    assert numbers == sorted(set(numbers), reverse=True)
