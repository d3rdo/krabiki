"""Release artifact, licensing, attribution and branding checks (T5.7)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from krabiki.dataset import validate_release

ROOT = Path(__file__).resolve().parents[1]


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_required_release_files_and_license_attribution():
    for rel in (
        "dataset.json",
        "manifest.json",
        "SHA256SUMS",
        "CHANGELOG.md",
        "LICENSE",
        "DATA_LICENSE.md",
        "NOTICE",
        "THIRD_PARTY_NOTICES.md",
        "data/overrides.jsonl",
    ):
        assert (ROOT / rel).exists(), rel

    license_text = read("LICENSE")
    assert "MIT License" in license_text
    assert "Copyright (c) 2026 krabiki contributors" in license_text

    data_license = read("DATA_LICENSE.md")
    assert "CC BY-SA 4.0" in data_license
    assert "creativecommons.org/licenses/by-sa/4.0" in data_license
    assert "krabiki contributors" in data_license

    notice = read("NOTICE")
    for needle in (
        "krabiki contributors",
        "unofficial",
        "not affiliated",
        "Tofugu",
        "Колобок 400k",
        "v1.0.1",
        "MIT",
        "CC BY-SA 4.0",
    ):
        assert needle.lower() in notice.lower(), needle

    third = read("THIRD_PARTY_NOTICES.md")
    for needle in (
        "Колобок 400k",
        "f0e8a6d8823398401994d0c7738aee4dca83b225bf276f9b08282cafbbac68b7",
        "Jitendex",
        "JMdict",
        "2c0cb0f0deaae6dd70afb8d16f78ed105350ca6604f90ec35831e760372b1198",
        "KANJIDIC2",
        "5a9e462c2f4ea3509ce43571b26b1a24a3afb364e91191a5ba86d8c38a290e47",
        "Tatoeba",
        "Warodai",
        "CC BY-NC-ND 3.0",
        "WaniKani / Tofugu",
    ):
        assert needle in third, needle


def test_readme_disclaimers_branding_and_pyproject():
    # Product/package/CLI name has no WaniKani in it.
    pyproject = read("pyproject.toml")
    assert 'name = "krabiki"' in pyproject
    assert 'krabiki = "krabiki.cli:main"' in pyproject
    assert 'krabiki contributors' in pyproject
    assert 'name = "WaniKani' not in pyproject
    changelog = read("CHANGELOG.md")
    assert "1.0.0" in changelog and "9 431" in changelog

    readme_path = ROOT / "README.md"
    if not readme_path.exists():
        import pytest

        pytest.skip("README.md is not part of the published repository yet")
    readme = readme_path.read_text(encoding="utf-8")
    lowered = " ".join(readme.lower().split())
    for needle in (
        "неофициальн",
        "не связан",
        "tofugu",
        "некоммерческ",
        "personal api token",
        "персональный api-токен",
        "subject_id",
        "контент",
        "wanikani",
        "max_level_granted",
        "48",
        "cc by-sa 4.0",
        "mit",
        "krabiki contributors",
        "hidden",
    ):
        assert needle in lowered, needle


def test_actual_release_passes_validator_and_sha256sums():
    report = validate_release(
        ROOT / "dataset.json",
        ROOT / "manifest.json",
        overrides_path=ROOT / "data" / "overrides.jsonl",
        expected_count=9431,
    )
    assert report["valid"] is True, report["errors"][:5]
    assert report["errors"] == []
    assert report["subject_count"] == 9431
    assert report["license"] == "CC-BY-SA-4.0"
    assert report["dataset_version"] == "1.1.0"

    dataset = json.loads(read("dataset.json"))
    assert len(dataset) == 9431
    assert all(set(r) == {"subject_id", "meaning_synonyms"} for r in dataset)
    assert all(1 <= len(r["meaning_synonyms"]) <= 4 for r in dataset)
    ids = [r["subject_id"] for r in dataset]
    assert ids == sorted(ids) and len(set(ids)) == 9431

    manifest = json.loads(read("manifest.json"))
    assert manifest["subject_count"] == 9431
    assert manifest["schema_version"] == 1
    assert manifest["language"] == "ru"
    assert manifest["dataset_file"] == "dataset.json"
    assert manifest["sha256"] == hashlib.sha256((ROOT / "dataset.json").read_bytes()).hexdigest()
    names = " | ".join(s["name"] for s in manifest["sources"]).lower()
    assert "колобок" in names and "jitendex" in names and "jmdict" in names and "kanjidic2" in names
    assert "warodai" not in names
    manifest_text = read("manifest.json")
    for bad in ("snapshots/", "raw/", "journal/", "meaning_note", "reading_note", "account_id", "token"):
        assert bad not in manifest_text

    sums = {}
    for line in read("SHA256SUMS").splitlines():
        digest, name = line.split("  ", 1)
        sums[name] = digest
    assert set(sums) == {"dataset.json", "manifest.json"}
    for name, digest in sums.items():
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest

    # Overrides are public-safe.
    overrides = [json.loads(line) for line in read("data/overrides.jsonl").splitlines() if line.strip()]
    assert len(overrides) == 66
    assert {8055, 9102, 9373} <= {ov["subject_id"] for ov in overrides}
    assert {ov["reason_code"] for ov in overrides} == {
        "missing_main_meaning",
        "wrong_name",
        "wrong_meaning",
    }
    for ov in overrides:
        assert set(ov) <= {
            "subject_id",
            "meaning_synonyms",
            "reason_code",
            "note",
            "author",
            "created_at",
            "supersedes",
        }
        assert not any(0x3040 <= ord(ch) <= 0x9FFF for ch in ov.get("note", ""))  # no CJK

    # QA report is aggregated and has no CJK content examples (present in the dev tree only).
    qa_report_path = ROOT / "docs" / "qa-report.md"
    if qa_report_path.exists():
        qa_report = read("docs/qa-report.md")
        assert "9 431" in qa_report
        assert "48 / 50" in qa_report and "4 %" in qa_report
        assert "100%" in qa_report
        assert not any(0x3040 <= ord(ch) <= 0x9FFF for ch in qa_report)


def test_no_secret_or_private_artifacts_in_root():
    for path in ROOT.iterdir():
        assert not path.name.endswith(".token")
        assert path.name not in (".env", "token.txt")
    # gitignore keeps private data out of git.
    ignore = read(".gitignore")
    for needle in ("/snapshots/", "/journal/", "/raw/", "*.sqlite", "*.token"):
        assert needle in ignore
