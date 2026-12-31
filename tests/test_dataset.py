"""Dataset/manifest canonical serialization and release validation (T5.4)."""

from __future__ import annotations

import json

import pytest

from krabiki.dataset import (
    DatasetError,
    build_manifest,
    canonical_dataset_bytes,
    load_dataset_file,
    load_release,
    manifest_sources_from_lock,
    sha256_hex,
    validate_dataset_records,
    validate_manifest,
    validate_release,
    write_dataset,
    write_manifest,
)

SOURCES = [
    {
        "name": "Колобок 400k",
        "role": "dictionary",
        "edition": "Rich (Yomitan)",
        "version": "v1.0.1",
        "url": "https://github.com/ganqqwerty/jp-ru-kolobok-dictionary/releases/tag/v1.0.1",
        "license": "CC-BY-SA-4.0",
        "sha256": "f0e8a6d8823398401994d0c7738aee4dca83b225bf276f9b08282cafbbac68b7",
    },
    {
        "name": "Jitendex",
        "role": "upstream",
        "version": "as included in Колобок 400k v1.0.1",
        "url": "https://jitendex.org/",
        "license": "CC-BY-SA-4.0",
    },
    {
        "name": "EDRDG JMdict",
        "role": "upstream",
        "version": "created 2026-12-30",
        "url": "https://www.edrdg.org/pub/Nihongo/JMdict_e.gz",
        "license": "EDRDG general dictionary licence / CC-BY-SA-4.0 (designated components)",
        "sha256": "2c0cb0f0deaae6dd70afb8d16f78ed105350ca6604f90ec35831e760372b1198",
    },
    {
        "name": "EDRDG KANJIDIC2",
        "role": "dictionary",
        "version": "file_version 4, database_version 2026-364",
        "url": "https://www.edrdg.org/kanjidic/kanjidic2.xml.gz",
        "license": "EDRDG general dictionary licence / CC-BY-SA-4.0 (designated components)",
        "sha256": "5a9e462c2f4ea3509ce43571b26b1a24a3afb364e91191a5ba86d8c38a290e47",
    },
]


def make_release(tmp_path, records=None, *, version="1.0.0"):
    records = records or [
        {"subject_id": 2, "meaning_synonyms": ["два"]},
        {"subject_id": 1, "meaning_synonyms": ["один", "единица"]},
    ]
    data = canonical_dataset_bytes(records)
    manifest = build_manifest(
        data,
        subject_count=len(records),
        dataset_version=version,
        generated_at="2026-12-31T00:00:00Z",
        source_snapshot_at="2026-12-30T12:20:41Z",
        sources=SOURCES,
        changelog="Первый релиз",
    )
    ds = tmp_path / "dataset.json"
    mf = tmp_path / "manifest.json"
    ds.write_bytes(data)
    write_manifest(mf, manifest)
    return ds, mf, records, manifest, data


def test_canonical_dataset_bytes_deterministic_and_sorted(tmp_path):
    records = [
        {"meaning_synonyms": ["два"], "subject_id": 2},
        {"subject_id": 1, "meaning_synonyms": ["один", "единица"]},
    ]
    data = canonical_dataset_bytes(records)
    expected = (
        '[{"subject_id":1,"meaning_synonyms":["один","единица"]},'
        '{"subject_id":2,"meaning_synonyms":["два"]}]\n'
    ).encode("utf-8")
    assert data == expected
    assert canonical_dataset_bytes(list(reversed(records))) == data
    assert sha256_hex(data) == sha256_hex(expected)
    info = write_dataset(tmp_path / "dataset.json", records)
    assert info["sha256"] == sha256_hex(expected)
    assert (tmp_path / "dataset.json").read_bytes() == data


def test_validate_dataset_records_rules():
    good = [
        {"subject_id": 1, "meaning_synonyms": ["один"]},
        {"subject_id": 2, "meaning_synonyms": ["два", "двойка"]},
    ]
    report = validate_dataset_records(good, expected_count=2, expected_ids=[1, 2])
    assert report["valid"] is True
    assert report["by_answer_count"] == {"1": 1, "2": 1}

    bad_unsorted = [
        {"subject_id": 2, "meaning_synonyms": ["два"]},
        {"subject_id": 1, "meaning_synonyms": ["один"]},
    ]
    assert not validate_dataset_records(bad_unsorted)["valid"]
    codes = {e["code"] for e in validate_dataset_records(bad_unsorted)["errors"]}
    assert "not_sorted" in codes

    extra_key = [{"subject_id": 1, "meaning_synonyms": ["один"], "meaning_note": "x"}]
    assert not validate_dataset_records(extra_key)["valid"]

    bool_id = [{"subject_id": True, "meaning_synonyms": ["один"]}]
    assert not validate_dataset_records(bool_id)["valid"]

    dup = [
        {"subject_id": 1, "meaning_synonyms": ["один"]},
        {"subject_id": 1, "meaning_synonyms": ["два"]},
    ]
    assert "duplicate_subject_id" in {e["code"] for e in validate_dataset_records(dup)["errors"]}

    dup_answer = [{"subject_id": 1, "meaning_synonyms": ["всё", "все"]}]
    assert "duplicate_answer" in {
        e["code"] for e in validate_dataset_records(dup_answer)["errors"]
    }

    html = [{"subject_id": 1, "meaning_synonyms": ["<b>один</b>"]}]
    assert "contains_html" in {e["code"] for e in validate_dataset_records(html)["errors"]}

    latin = [{"subject_id": 1, "meaning_synonyms": ["one"]}]
    assert "no_cyrillic" in {e["code"] for e in validate_dataset_records(latin)["errors"]}

    too_many = [{"subject_id": 1, "meaning_synonyms": ["а", "б", "в", "г", "д"]}]
    assert "too_many_answers" in {
        e["code"] for e in validate_dataset_records(too_many)["errors"]
    }

    assert validate_dataset_records(good, expected_ids=[1, 2, 3])["errors"][0]["code"] == "missing_subjects"


def test_manifest_validation_and_load_roundtrip(tmp_path):
    ds, mf, records, manifest, data = make_release(tmp_path)
    loaded = load_release(ds, mf)
    assert loaded["valid"] is True
    assert loaded["sha256"] == sha256_hex(data)
    assert loaded["manifest"]["dataset_version"] == "1.0.0"
    assert loaded["records"][0]["subject_id"] == 1

    # Tampered sha is rejected.
    bad_manifest = dict(manifest)
    bad_manifest["sha256"] = "0" * 64
    assert not validate_manifest(bad_manifest, dataset_bytes=data, dataset_len=2)["valid"]
    codes = {e["code"] for e in validate_manifest(bad_manifest, dataset_bytes=data)["errors"]}
    assert "sha256_mismatch" in codes

    # Missing fields / license / schema / sources.
    for field in ("schema_version", "dataset_version", "license", "sources", "subject_count"):
        m = dict(manifest)
        m.pop(field)
        assert not validate_manifest(m)["valid"]
    m = {**manifest, "license": "MIT"}
    assert "bad_license" in {e["code"] for e in validate_manifest(m)["errors"]}
    m = {**manifest, "schema_version": 2}
    assert "unsupported_schema_version" in {e["code"] for e in validate_manifest(m)["errors"]}
    m = {**manifest, "subject_count": 99}
    assert "count_mismatch" in {
        e["code"] for e in validate_manifest(m, dataset_bytes=data, dataset_len=2)["errors"]
    }
    m = {**manifest, "sources": SOURCES[:3]}
    assert "missing_required_source" in {e["code"] for e in validate_manifest(m)["errors"]}
    m = {**manifest, "sources": SOURCES + [{"name": "Warodai", "role": "reference", "version": "x", "url": "u", "license": "CC"}]}
    assert "forbidden_source" in {e["code"] for e in validate_manifest(m)["errors"]}
    m = {**manifest, "changelog": "snapshots/2026-12-30 raw/journal"}
    assert "forbidden_content" in {e["code"] for e in validate_manifest(m)["errors"]}
    m = {**manifest, "dataset_version": "TBD"}
    assert not validate_manifest(m)["valid"]

    # Manifest sha mismatch on load is a hard error.
    ds2 = tmp_path / "dataset2.json"
    ds2.write_text(ds.read_text(encoding="utf-8").replace("один", "одна"), encoding="utf-8")
    with pytest.raises(DatasetError):
        load_release(ds2, mf)


def test_load_release_requires_manifest(tmp_path):
    """load_release rejects a dataset without manifest.json: sha256 would go unchecked."""
    ds, mf, records, manifest, data = make_release(tmp_path)
    mf.unlink()
    with pytest.raises(DatasetError, match="manifest.json is required"):
        load_release(ds)
    with pytest.raises(DatasetError, match="manifest.json is required"):
        load_release(ds, tmp_path / "missing-manifest.json")


def test_load_release_finds_manifest_next_to_dataset(tmp_path):
    ds, mf, records, manifest, data = make_release(tmp_path)
    loaded = load_release(ds)  # no explicit manifest_path: sibling manifest.json is verified
    assert loaded["valid"] is True
    assert loaded["manifest"]["dataset_version"] == "1.0.0"


def test_validate_release_full_checks(tmp_path):
    ds, mf, records, manifest, data = make_release(tmp_path)
    report = validate_release(ds, mf, expected_count=2)
    assert report["valid"] is True
    assert report["errors"] == []
    assert report["subject_count"] == 2
    assert report["sha256"] == sha256_hex(data)

    # Non-canonical bytes (pretty printed) are rejected.
    pretty = json.dumps(records, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
    ds_bad = tmp_path / "pretty.json"
    ds_bad.write_bytes(pretty)
    man_bad = build_manifest(
        pretty,
        subject_count=2,
        dataset_version="1.0.0",
        generated_at="2026-12-31T00:00:00Z",
        source_snapshot_at="2026-12-30T12:20:41Z",
        sources=SOURCES,
    )
    mf_bad = tmp_path / "manifest_bad.json"
    write_manifest(mf_bad, man_bad)
    report_bad = validate_release(ds_bad, mf_bad, expected_count=2)
    assert not report_bad["valid"]
    assert "not_canonical" in {e["code"] for e in report_bad["errors"]}

    # Overrides file validation: unknown subject / forbidden note.
    ov = tmp_path / "overrides.jsonl"
    ov.write_text(
        json.dumps(
            {
                "subject_id": 1,
                "meaning_synonyms": ["один"],
                "reason_code": "preferred_variant",
                "note": "ok",
                "author": "maintainer",
                "created_at": "2026-12-31T00:00:00Z",
                "supersedes": None,
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    assert validate_release(ds, mf, overrides_path=ov, expected_count=2)["valid"] is True

    ov_bad = tmp_path / "overrides_bad.jsonl"
    ov_bad.write_text(
        json.dumps(
            {
                "subject_id": 999,
                "meaning_synonyms": ["один"],
                "reason_code": "preferred_variant",
                "note": "ok",
                "author": "maintainer",
                "created_at": "2026-12-31T00:00:00Z",
                "supersedes": None,
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    r = validate_release(ds, mf, overrides_path=ov_bad, expected_count=2)
    assert not r["valid"]
    assert "override_unknown_subject" in {e["code"] for e in r["errors"]}


def test_manifest_sources_from_repo_lock():
    sources = manifest_sources_from_lock("sources.lock.json")
    names = [s["name"] for s in sources]
    assert names == ["Колобок 400k", "Jitendex", "EDRDG JMdict", "EDRDG KANJIDIC2"]
    assert sources[0]["sha256"] == "f0e8a6d8823398401994d0c7738aee4dca83b225bf276f9b08282cafbbac68b7"
    assert all("warodai" not in n.lower() for n in names)
