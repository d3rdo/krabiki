"""Editing records, source fingerprints, statuses and batch manifests (T5.4)."""

from __future__ import annotations

import json

import pytest

from krabiki.editing import (
    EditingError,
    batch_manifest,
    canonical_json,
    load_editing,
    make_editing_record,
    sha256_json,
    source_fingerprint,
    transition_status,
    validate_editing_record,
    write_editing,
)


def subject(**overrides):
    base = {
        "id": 100,
        "object": "vocabulary",
        "characters": "開く",
        "slug": "開く",
        "level": 5,
        "hidden_at": None,
        "data_updated_at": "2026-12-24T10:56:57Z",
        "meanings": [
            {"meaning": "To Open", "primary": True, "accepted_answer": True},
            {"meaning": "To Be Open", "primary": False, "accepted_answer": True},
        ],
        "auxiliary_meanings": [{"meaning": "open", "type": "whitelist"}],
        "readings": [
            {"reading": "あく", "primary": True, "accepted_answer": True, "type": "onyomi"},
            {"reading": "ひらく", "primary": False, "accepted_answer": False, "type": "kunyomi"},
        ],
        "parts_of_speech": ["intransitive verb", "godan verb"],
    }
    base.update(overrides)
    return base


def test_source_fingerprint_semantics():
    s = subject()
    fp1 = source_fingerprint(s)
    assert len(fp1) == 64
    # Key order and non-semantic fields do not matter.
    reordered = {k: s[k] for k in reversed(list(s))}
    reordered["level"] = 1
    reordered["hidden_at"] = "2026-12-30T00:00:00Z"
    reordered["data_updated_at"] = "2030-01-01T00:00:00Z"
    reordered["mnemonics"] = ["m"]
    reordered["examples"] = ["e"]
    reordered["audio"] = ["a"]
    reordered["images"] = ["i"]
    reordered["url"] = "https://example.invalid/x"
    assert source_fingerprint(reordered) == fp1

    # Semantic changes alter the fingerprint.
    assert source_fingerprint(subject(characters="開ける")) != fp1
    assert source_fingerprint(subject(parts_of_speech=["transitive verb"])) != fp1
    assert source_fingerprint(
        subject(meanings=[{"meaning": "To Open", "primary": True, "accepted_answer": True}])
    ) != fp1
    changed_readings = subject(
        readings=[
            {"reading": "あく", "primary": True, "accepted_answer": True},
            {"reading": "ひらく", "primary": False, "accepted_answer": True},
        ]
    )
    assert source_fingerprint(changed_readings) != fp1
    # katakana/hiragana reading normalization
    kata = subject(
        object="vocabulary",
        readings=[{"reading": "アケル", "primary": True, "accepted_answer": True}],
        characters="明ける",
    )
    hira = subject(
        object="vocabulary",
        readings=[{"reading": "あける", "primary": True, "accepted_answer": True}],
        characters="明ける",
    )
    assert source_fingerprint(kata) == source_fingerprint(hira)
    # Radical slug participates.
    r1 = subject(object="radical", characters="一", slug="ground", meanings=[{"meaning": "Ground", "accepted_answer": True}], readings=[], parts_of_speech=[])
    r2 = dict(r1, slug="one")
    assert source_fingerprint(r1) != source_fingerprint(r2)


def make_record(**overrides):
    fp = source_fingerprint(subject())
    record = make_editing_record(
        subject_id=100,
        subject_type="vocabulary",
        level=5,
        source_version="snapshot-2026-12-30+kolobok-v1.0.1",
        fingerprint=fp,
        provenance={
            "strategy": "dictionary_selection",
            "source": "kolobok",
            "dictionary_version": "Колобок 400k v1.0.1 Rich",
            "dictionary_sha256": "f0e8a6d8823398401994d0c7738aee4dca83b225bf276f9b08282cafbbac68b7",
            "candidate_sequence_ids": [1586270],
            "sense_refs": [{"sequence": 1586270, "sense_idx": 1}],
            "batch_id": "gen-001",
            "generated_by": "pi-agent",
            "generated_at": "2026-12-31T00:00:00Z",
            "prompt_versions": {"guidelines": "2.0", "generation": "2.0", "qa": "2.0"},
            "input_hash": sha256_json({"x": 1}),
            "output_hash": sha256_json({"y": 2}),
        },
        russian_synonyms=["открываться"],
        reasons=["смысл выбран по словарю"],
        status="generated",
        created_at="2026-12-31T00:00:00Z",
        updated_at="2026-12-31T00:00:00Z",
    )
    record.update(overrides)
    return record


def test_editing_record_validation_and_transitions():
    rec = make_record()
    assert validate_editing_record(rec) == []
    assert rec["manual_override"] is False and rec["overrides"] == []
    assert source_fingerprint(subject()) == rec["source_fingerprint"]

    bad = dict(rec, russian_synonyms=["открывать; открываться"])
    assert any(i["code"] == "list_in_one_answer" for i in validate_editing_record(bad))
    bad = dict(rec, subject_type="wrong")
    assert any(i["code"] == "bad_subject_type" for i in validate_editing_record(bad))
    bad = dict(rec, level=61)
    assert any(i["code"] == "bad_level" for i in validate_editing_record(bad))
    bad = dict(rec, provenance={"strategy": "nope"})
    assert any(i["code"] == "bad_provenance" or i["code"] == "bad_strategy" for i in validate_editing_record(bad))

    # Status transitions.
    r = make_record()
    transition_status(r, "auto_validated", at="2026-12-31T00:01:00Z")
    assert r["status"] == "auto_validated"
    transition_status(r, "qa_accept")
    transition_status(r, "approved")
    assert r["status"] == "approved" and r["reviewed_at"]
    with pytest.raises(EditingError):
        transition_status(r, "draft")
    with pytest.raises(EditingError):
        transition_status(r, "unknown")
    stale = dict(make_record(), status="stale")
    transition_status(stale, "generated")
    assert stale["status"] == "generated"


def test_editing_jsonl_roundtrip_and_batch_manifest(tmp_path):
    a = make_record()
    b = make_record(
        subject_id=50,
        russian_synonyms=["один"],
    )
    path = tmp_path / "editing.jsonl"
    assert write_editing(path, [b, a]) == 2
    rows = load_editing(path)
    assert [r["subject_id"] for r in rows] == [50, 100]
    assert rows[0]["russian_synonyms"] == ["один"]
    with pytest.raises(EditingError):
        write_editing(path, [a, dict(a)])

    man = batch_manifest(
        "gen-001", rows, prompt_versions={"guidelines": "2.0", "generation": "2.0", "qa": "2.0"}, subject_ids=[100, 50]
    )
    assert man["count"] == 2
    assert man["first_subject_id"] == 50 and man["last_subject_id"] == 100
    assert len(man["input_hash"]) == 64 and len(man["output_hash"]) == 64
    man2 = batch_manifest(
        "gen-001", list(reversed(rows)), prompt_versions={"guidelines": "2.0", "generation": "2.0", "qa": "2.0"}
    )
    assert man == man2
    assert canonical_json({"b": 1, "a": "ё"}) == '{"a":"ё","b":1}'
