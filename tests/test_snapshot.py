"""Tests for snapshot normalization and statistics (T1.2–T1.4)."""

from __future__ import annotations

import json

import pytest

from krabiki.snapshot import (
    assert_no_token,
    build_subjects_stats,
    normalize_study_material,
    normalize_subject,
    rate_limit_headers,
    write_jsonl,
)


def raw_subject(sid: int, obj: str, level: int, *, hidden: bool = False, characters="犬", readings=None):
    data = {
        "created_at": "2012-01-01T00:00:00Z",
        "level": level,
        "slug": "dog",
        "hidden_at": "2026-01-01T00:00:00Z" if hidden else None,
        "document_url": "https://www.wanikani.com/vocabulary/dog",
        "characters": characters,
        "meanings": [
            {"meaning": "Dog", "primary": True, "accepted_answer": True},
            {"meaning": "Pooch", "primary": False, "accepted_answer": False},
        ],
        "auxiliary_meanings": [{"meaning": "doggo", "type": "whitelist"}],
        "readings": readings if readings is not None else [
            {"reading": "いぬ", "primary": True, "accepted_answer": True, "type": None}
        ],
        "parts_of_speech": ["noun"],
        "meaning_mnemonic": "SECRET MNEMONIC",
        "reading_mnemonic": "SECRET READING MNEMONIC",
        "character_images": [{"url": "https://files.wanikani.com/secret"}],
    }
    return {"id": sid, "object": obj, "url": f"https://api.wanikani.com/v2/subjects/{sid}",
            "data_updated_at": "2026-12-01T00:00:00Z", "data": data}


def test_normalize_subject_keeps_minimal_fields_only():
    subject = normalize_subject(raw_subject(1, "vocabulary", 1))
    assert subject["id"] == 1
    assert subject["object"] == "vocabulary"
    assert subject["characters"] == "犬"
    assert subject["level"] == 1
    assert subject["hidden_at"] is None
    assert subject["meanings"][0] == {"meaning": "Dog", "primary": True, "accepted_answer": True}
    assert subject["auxiliary_meanings"] == [{"meaning": "doggo", "type": "whitelist"}]
    assert subject["readings"][0]["reading"] == "いぬ"
    assert subject["parts_of_speech"] == ["noun"]
    # No mnemonics, URLs, images or audio leak into the normalized record.
    text = json.dumps(subject, ensure_ascii=False)
    for forbidden in ("MNEMONIC", "document_url", "character_images", "files.wanikani.com", "meaning_mnemonic"):
        assert forbidden not in text


def test_normalize_study_material():
    item = {
        "id": 42,
        "object": "study_material",
        "data_updated_at": "2026-12-30T00:00:00Z",
        "data": {
            "subject_id": 7,
            "meaning_note": "заметка",
            "reading_note": None,
            "meaning_synonyms": ["пёс", "собака"],
            "created_at": "2025-01-01T00:00:00Z",
            "hidden": False,
        },
    }
    out = normalize_study_material(item)
    assert out["id"] == 42
    assert out["subject_id"] == 7
    assert out["meaning_synonyms"] == ["пёс", "собака"]
    assert out["meaning_note"] == "заметка"
    assert out["reading_note"] is None
    assert out["hidden"] is False


def test_build_subjects_stats_counts_and_reconciliation():
    subjects = [
        normalize_subject(raw_subject(1, "radical", 1, characters="一")),
        normalize_subject(raw_subject(2, "kanji", 1, characters="犬")),
        normalize_subject(raw_subject(3, "vocabulary", 1)),
        normalize_subject(raw_subject(4, "kana_vocabulary", 1, characters="いぬ", readings=[])),
        normalize_subject(raw_subject(5, "vocabulary", 2, characters="猫", hidden=True)),
    ]
    stats = build_subjects_stats(
        subjects,
        total_count=5,
        data_updated_at="2026-12-28T02:32:28.410411Z",
        page_count=1,
        rate_limit_seen={},
    )
    assert stats["fetched"] == 5
    assert stats["counts_match"] is True
    counts = stats["counts"]
    assert counts["by_object"]["visible"] == {"radical": 1, "kanji": 1, "vocabulary": 1, "kana_vocabulary": 1}
    assert counts["by_object"]["hidden"] == {"radical": 0, "kanji": 0, "vocabulary": 1, "kana_vocabulary": 0}
    assert counts["visible_total"] == 4
    assert counts["hidden_total"] == 1
    assert counts["visible_by_level"]["1"]["total"] == 4
    assert counts["visible_by_level"]["2"]["total"] == 0
    assert counts["hidden_by_level"]["2"]["total"] == 1
    assert counts["characters_null_visible"] == {"radical": 0, "kanji": 0, "vocabulary": 0, "kana_vocabulary": 0}
    assert counts["kana_vocabulary_without_readings"] == 1
    rec = stats["reconciliation"]
    assert rec["api_visible"]["total"] == 4
    assert rec["public_pages_report_2026_12_30"]["total"] == 9431
    assert rec["what_you_get"] == {
        "radicals": 491, "kanji": 2103, "vocabulary": 6831,
        "kana_vocabulary": None, "vocabulary_plus_kana": 6831, "total": 9425,
    }
    assert rec["diff_vs_what_you_get"]["kanji"] == rec["api_visible"]["kanji"] - 2103
    assert rec["diff_vs_what_you_get"]["vocabulary_plus_kana"] == rec["api_visible"]["vocabulary_plus_kana"] - 6831
    assert len(rec["per_level_mismatches_vs_report"]) == 60  # tiny snapshot differs everywhere


def test_rate_limit_headers_filtering():
    headers = {"content-type": "application/json", "RateLimit-Limit": "60", "ratelimit-reset": "123"}
    assert rate_limit_headers(headers) == {"RateLimit-Limit": "60", "ratelimit-reset": "123"}


def test_write_jsonl_and_token_guard(tmp_path):
    path = tmp_path / "rows.jsonl"
    count = write_jsonl(path, [{"a": "犬"}, {"b": 1}])
    assert count == 2
    assert path.read_text(encoding="utf-8").splitlines() == ['{"a":"犬"}', '{"b":1}']

    assert_no_token(tmp_path, "secret-token")  # no token in files -> ok

    (tmp_path / "leak.txt").write_text("oops secret-token", encoding="utf-8")
    with pytest.raises(RuntimeError):
        assert_no_token(tmp_path, "secret-token")


def _fake_snapshot_client(monkeypatch):
    from conftest import TOKEN, FakeWaniKani, make_client
    from krabiki import snapshot as snapshot_mod

    fake = FakeWaniKani(
        [{"id": 10, "subject_id": 1, "synonyms": ["пёс"], "meaning_note": "секретная заметка"}],
        subjects=[
            {
                "id": 1,
                "object": "vocabulary",
                "characters": "犬",
                "level": 1,
                "meanings": [{"meaning": "Dog", "primary": True, "accepted_answer": True}],
                "readings": [{"reading": "いぬ", "primary": True, "accepted_answer": True}],
            }
        ],
    )
    monkeypatch.setattr(snapshot_mod, "WaniKaniClient", lambda token: make_client(fake.handler))
    return fake, snapshot_mod, TOKEN


def test_fetch_snapshot_refuses_existing_non_empty_dir(tmp_path, monkeypatch):
    fake, snapshot_mod, token = _fake_snapshot_client(monkeypatch)
    out = tmp_path / "snap"
    out.mkdir()
    (out / "old.jsonl").write_text("stale", encoding="utf-8")
    with pytest.raises(FileExistsError, match="already exists"):
        snapshot_mod.fetch_snapshot(out, token=token)
    # Nothing is overwritten and no API request is made.
    assert (out / "old.jsonl").read_text(encoding="utf-8") == "stale"
    assert fake.requests == []


def test_fetch_snapshot_writes_fresh_dir(tmp_path, monkeypatch):
    fake, snapshot_mod, token = _fake_snapshot_client(monkeypatch)
    out = tmp_path / "snap"
    meta = snapshot_mod.fetch_snapshot(out, token=token)
    assert meta["user"]["id"] == fake.account_id
    assert (out / "meta.json").exists()
    assert (out / "study_materials.normalized.jsonl").exists()
    assert (out.stat().st_mode & 0o777) == 0o700
    assert token not in (out / "meta.json").read_text(encoding="utf-8")
