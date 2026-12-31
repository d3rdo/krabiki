"""Public overrides schema, priority and needs_review behaviour (T5.4)."""

from __future__ import annotations

import json

import pytest

from krabiki.editing import (
    EditingError,
    active_overrides_map,
    apply_override_to_record,
    apply_overrides,
    load_overrides,
    validate_override_record,
    write_overrides,
)


def override(**kwargs):
    base = {
        "subject_id": 100,
        "meaning_synonyms": ["открываться", "открыться"],
        "reason_code": "preferred_variant",
        "note": "добавлена видовая пара",
        "author": "maintainer",
        "created_at": "2026-12-31T01:00:00Z",
        "supersedes": None,
    }
    base.update(kwargs)
    return base


def record(status="approved", answers=None, fp="a" * 64):
    return {
        "subject_id": 100,
        "subject_type": "vocabulary",
        "level": 5,
        "source_version": "snapshot-2026-12-30+kolobok-v1.0.1",
        "source_fingerprint": fp,
        "provenance": {"strategy": "dictionary_selection", "source": "kolobok"},
        "russian_synonyms": list(answers or ["открываться"]),
        "reasons": ["x"],
        "status": status,
        "review_reasons": ["exact"],
        "qa": {"agent": {"verdict": "accept", "acceptable": True, "issues": []}},
        "manual_override": False,
        "overrides": [],
        "created_at": "2026-12-31T00:00:00Z",
        "updated_at": "2026-12-31T00:00:00Z",
        "reviewed_at": None,
    }


def test_override_schema_and_public_safety():
    assert validate_override_record(override()) == []

    assert any(
        i["code"] == "bad_reason_code"
        for i in validate_override_record(override(reason_code="nope"))
    )
    assert any(
        i["code"] == "bad_subject_id" for i in validate_override_record(override(subject_id=0))
    )
    assert any(
        i["code"] == "bad_author" for i in validate_override_record(override(author=""))
    )
    assert any(
        i["code"] == "bad_timestamp"
        for i in validate_override_record(override(created_at="yesterday"))
    )
    assert any(
        i["code"] == "unknown_field"
        for i in validate_override_record(override(meaning_note="секрет"))
    )
    assert any(
        i["code"] == "list_in_one_answer"
        for i in validate_override_record(override(meaning_synonyms=["раз; два"]))
    )
    for note in ("<b>bad</b>", "Bearer abc", "https://example.invalid", "mnemonic token=1", "日本語"):
        issues = validate_override_record(override(note=note))
        assert any(i["code"] == "forbidden_note" for i in issues), note
    # Public schema must not require/allow WaniKani content fields.
    assert set(override()) == {
        "subject_id",
        "meaning_synonyms",
        "reason_code",
        "note",
        "author",
        "created_at",
        "supersedes",
    }


def test_overrides_io_sorted_and_latest_active(tmp_path):
    path = tmp_path / "overrides.jsonl"
    rows = [
        override(subject_id=200, created_at="2026-12-31T01:00:00Z"),
        override(subject_id=100, created_at="2026-12-31T02:00:00Z", meaning_synonyms=["раз"]),
        override(
            subject_id=100,
            created_at="2026-12-31T03:00:00Z",
            meaning_synonyms=["два"],
            supersedes="2026-12-31T02:00:00Z",
        ),
    ]
    assert write_overrides(path, rows) == 3
    loaded = load_overrides(path)
    assert [r["subject_id"] for r in loaded] == [100, 100, 200]
    active = active_overrides_map(loaded)
    assert set(active) == {100, 200}
    assert active[100]["meaning_synonyms"] == ["два"]
    assert active[100]["supersedes"] == "2026-12-31T02:00:00Z"

    bad_path = tmp_path / "bad.jsonl"
    bad_path.write_text(json.dumps(override(reason_code="bad"), ensure_ascii=False) + "\n", encoding="utf-8")
    with pytest.raises(EditingError):
        load_overrides(bad_path)


def test_apply_override_priority_and_needs_review_on_fingerprint_change():
    rec = record(status="qa_revise", answers=["старое"])
    ov = override()
    updated = apply_override_to_record(dict(rec), ov)
    assert updated["russian_synonyms"] == ["открываться", "открыться"]
    assert updated["status"] == "approved"
    assert updated["manual_override"] is True
    assert updated["overrides"][0]["previous_answers"] == ["старое"]
    assert updated["overrides"][0]["new_answers"] == ["открываться", "открыться"]
    assert updated["overrides"][0]["base_source_fingerprint"] == "a" * 64
    assert updated["qa"]["human"]["reviewed"] is True

    # Regenerated record with the same fingerprint keeps the override active.
    same = apply_override_to_record(dict(rec, source_fingerprint="a" * 64), ov)
    assert same["status"] == "approved"
    assert same["russian_synonyms"] == ["открываться", "открыться"]

    # A regenerated record with a new fingerprint gets needs_review/stale.
    regenerated = dict(rec, source_fingerprint="b" * 64, overrides=updated["overrides"])
    changed = apply_override_to_record(regenerated, ov)
    assert changed["status"] == "stale"
    assert "override_needs_review" in changed["review_reasons"]
    assert changed["manual_override"] is True

    # apply_overrides works on the whole collection and rejects unknown subjects.
    out = apply_overrides([dict(rec)], [ov])
    assert out[0]["status"] == "approved"
    with pytest.raises(EditingError):
        apply_overrides([dict(rec)], [override(subject_id=999)])
