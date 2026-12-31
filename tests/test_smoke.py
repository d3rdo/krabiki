from __future__ import annotations

import re
from pathlib import Path

from krabiki import __version__

ROOT = Path(__file__).resolve().parents[1]


def test_version():
    assert __version__
    assert re.fullmatch(r"\d+\.\d+\.\d+", __version__)


def test_package_version_matches_pyproject():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version = "([^"]+)"', text, re.M)
    assert match is not None
    assert match.group(1) == __version__


def test_dataset_version_is_separate_from_package_version():
    """manifest.dataset_version is the data version; it is not the package version."""
    import json

    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    assert re.fullmatch(r"\d+\.\d+\.\d+", manifest["dataset_version"])
    readme_path = ROOT / "README.md"
    if readme_path.exists():  # the README is not part of the published tree yet
        readme = readme_path.read_text(encoding="utf-8")
        assert "dataset_version" in readme and "__version__" in readme
