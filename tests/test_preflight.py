"""Preflight: token file permissions and the pre-wipe snapshot (T3.0)."""

from __future__ import annotations

import json
import os

import pytest

from conftest import TOKEN, FakeWaniKani, make_client
from krabiki.preflight import (
    check_token_file,
    compare_materials,
    fetch_prewipe_snapshot,
)


def test_check_token_file_permissions(tmp_path):
    token_file = tmp_path / "rw.token"
    token_file.write_text("secret", encoding="utf-8")
    os.chmod(token_file, 0o600)
    info = check_token_file(token_file)
    assert info["exists"] is True and info["permissions_ok"] is True
    assert info["bytes"] == len("secret")
    assert "secret" not in json.dumps(info)

    os.chmod(token_file, 0o644)
    info = check_token_file(token_file)
    assert info["permissions_ok"] is False and info["warnings"]

    info = check_token_file(tmp_path / "missing.token")
    assert info["exists"] is False and info["permissions_ok"] is False


def test_compare_materials_detects_added_removed_changed():
    prev = {
        1: {"subject_id": 10, "meaning_synonyms": ["a"], "meaning_note": "", "reading_note": "", "data_updated_at": "t1"},
        2: {"subject_id": 20, "meaning_synonyms": ["b"], "meaning_note": "n", "reading_note": "", "data_updated_at": "t2"},
    }
    cur = {
        1: {"subject_id": 10, "meaning_synonyms": ["a", "new"], "meaning_note": "", "reading_note": "", "data_updated_at": "t3"},
        3: {"subject_id": 30, "meaning_synonyms": [], "meaning_note": "", "reading_note": "", "data_updated_at": "t4"},
    }
    diff = compare_materials(prev, cur)
    assert diff["added_ids"] == [3]
    assert diff["removed_ids"] == [2]
    assert diff["changed_ids"] == [1]
    assert diff["changed"][0]["fields"] == ["meaning_synonyms", "data_updated_at"]
    assert diff["unchanged"] is False
    assert compare_materials(prev, prev)["unchanged"] is True


def test_fetch_prewipe_snapshot_and_compare(tmp_path):
    fake = FakeWaniKani(
        [
            {"id": 1, "subject_id": 10, "synonyms": ["a", "b"]},
            {"id": 2, "subject_id": 20, "synonyms": ["c"], "meaning_note": "note"},
            {"id": 3, "subject_id": 30, "synonyms": []},
            {"id": 4, "subject_id": 40, "synonyms": ["h"], "hidden": True},
        ],
        page_size=2,
    )
    snaps = tmp_path / "snapshots"
    prev = snaps / "2026-12-30"
    pre = snaps / "2026-12-30-prewipe"
    with make_client(fake.handler) as client:
        meta_prev = fetch_prewipe_snapshot(client, prev, token=TOKEN)
        assert meta_prev["counts"]["fetched"] == 4
        assert meta_prev["counts"]["records_with_meaning_synonyms"] == 3
        assert meta_prev["counts"]["records_with_notes"] == 1
        assert meta_prev["counts"]["total_meaning_synonyms"] == 4
        assert meta_prev["counts"]["hidden_materials"] == 1
        assert meta_prev["comparison"]["unchanged"] is None

        meta_pre = fetch_prewipe_snapshot(client, pre, token=TOKEN)
        c = meta_pre["comparison"]
        assert c["same_account"] is True
        assert c["unchanged"] is True
        assert c["added_ids"] == [] and c["removed_ids"] == [] and c["changed_ids"] == []
        assert c["counts_current"] == c["counts_previous"]

        # Refuses to overwrite an existing pre-wipe snapshot.
        with pytest.raises(FileExistsError):
            fetch_prewipe_snapshot(client, pre, token=TOKEN)

        # Mutate the account: change synonyms + remove one record + add another.
        fake.materials[1]["data"]["meaning_synonyms"] = ["a", "b", "c"]
        fake.materials.pop(3)
        fake.by_subject.pop(30)
        fake.add_material({"id": 5, "subject_id": 50, "synonyms": ["new"]})
        pre2 = snaps / "2026-12-30-prewipe-2"
        meta2 = fetch_prewipe_snapshot(client, pre2, token=TOKEN, previous_dir=pre)
        c2 = meta2["comparison"]
        assert c2["unchanged"] is False
        assert c2["changed_ids"] == [1]
        assert c2["removed_ids"] == [3]
        assert c2["added_ids"] == [5]

    # Token never appears in any snapshot artifact.
    for path in (prev, pre, pre2):
        for f in path.rglob("*"):
            if f.is_file():
                assert TOKEN.encode() not in f.read_bytes()
    # Normalized rows carry the required fields in original order.
    rows = [json.loads(line) for line in (pre / "study_materials.normalized.jsonl").read_text().splitlines()]
    row1 = next(r for r in rows if r["id"] == 1)
    assert row1["meaning_synonyms"] == ["a", "b"]
    assert set(row1) >= {"id", "subject_id", "meaning_synonyms", "meaning_note", "reading_note", "data_updated_at"}
