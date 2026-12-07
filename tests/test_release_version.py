from pathlib import Path
import re

from nexora import __version__


def test_release_version_is_synchronized_across_project_markers():
    root = Path(__file__).resolve().parents[1]
    readme = (root / "README.md").read_text(encoding="utf-8")
    project = (root / "pyproject.toml").read_text(encoding="utf-8")

    readme_match = re.search(r"Product version: \*\*([0-9]+\.[0-9]+\.[0-9]+)\*\*", readme)
    project_match = re.search(r'^version = "([0-9]+\.[0-9]+\.[0-9]+)"$', project, re.MULTILINE)

    assert readme_match is not None
    assert project_match is not None
    assert readme_match.group(1) == project_match.group(1) == __version__
