"""SQLite journal and process lock (T3.5)."""

from __future__ import annotations

import sqlite3

import pytest

from krabiki.journal import Journal, JournalLock, JournalLockError, new_run_id


def make_journal(tmp_path):
    return Journal(tmp_path / "journal" / "write.sqlite")


def test_run_and_item_lifecycle(tmp_path):
    j = make_journal(tmp_path)
    try:
        j.set_meta("account_id", "acct-1")
        assert j.get_meta("account_id") == "acct-1"
        j.create_run("merge-1", "merge", account_id="acct-1", params={"limit": 8})
        before = {"exists": True, "material_id": 10, "meaning_synonyms": ["a"], "meaning_note": "n", "reading_note": "", "data_updated_at": "t0"}
        j.add_item("merge-1", 5, op="update", before=before, target=["a", "b"], desired=["b"])
        item = j.get_item("merge-1", 5)
        assert item["status"] == "pending"
        assert item["material_id"] == 10
        assert item["before"]["meaning_synonyms"] == ["a"]
        assert item["target"] == ["a", "b"]
        assert j.increment_attempts("merge-1", 5) == 1

        j.mark_applied("merge-1", 5, after={"material_id": 10, "meaning_synonyms": ["a", "b"]}, after_updated_at="t1")
        item = j.get_item("merge-1", 5)
        assert item["status"] == "applied"
        assert item["after"]["meaning_synonyms"] == ["a", "b"]
        assert item["after_updated_at"] == "t1"
        assert item["attempts"] == 1
        j.finish_run("merge-1", "completed", {"applied": 1})
        run = j.get_run("merge-1")
        assert run["status"] == "completed"
        assert run["summary"] == {"applied": 1}
        assert run["finished_at"]
        assert [r["run_id"] for r in j.list_runs()] == ["merge-1"]
    finally:
        j.close()


def test_persistence_across_reopen(tmp_path):
    path = tmp_path / "write.sqlite"
    j = Journal(path)
    j.create_run("r1", "wipe")
    j.add_item("r1", 7, op="update", before={"exists": True, "meaning_synonyms": ["x"]}, target=[])
    j.close()

    j2 = Journal(path)
    try:
        items = j2.list_items("r1")
        assert len(items) == 1 and items[0]["subject_id"] == 7
        assert items[0]["target"] == []
        assert j2.get_run("r1")["mode"] == "wipe"
    finally:
        j2.close()


def test_status_transitions_and_filters(tmp_path):
    j = make_journal(tmp_path)
    try:
        j.create_run("r", "merge")
        for sid in (1, 2, 3, 4):
            j.add_item("r", sid, op="update", before={"exists": True}, target=["t"])
        j.mark_applied("r", 1, after={"meaning_synonyms": ["t"]})
        j.mark_error("r", 2, error="422 rejected", http_status=422)
        j.mark_conflict("r", 3, error="changed externally", after={"meaning_synonyms": ["z"]})
        assert [it["subject_id"] for it in j.list_items("r", status="pending")] == [4]
        assert [it["subject_id"] for it in j.list_items("r", status="applied")] == [1]
        err = j.get_item("r", 2)
        assert err["status"] == "error" and err["http_status"] == 422
        j.set_pending("r", 1, error="simulated crash")
        assert j.get_item("r", 1)["status"] == "pending"
        assert j.get_item("r", 1)["error"] == "simulated crash"
        j.mark_pending_error("r", 4, error="timeout; safe to retry")
        assert j.get_item("r", 4)["status"] == "pending"
        assert {it["subject_id"] for it in j.pending_items("r")} == {1, 4}
        j.mark_skipped("r", 4, error="already_empty")
        assert j.get_item("r", 4)["status"] == "skipped"
    finally:
        j.close()


def test_lock_blocks_second_holder_and_releases(tmp_path):
    lock_path = tmp_path / "write.lock"
    first = JournalLock(lock_path).acquire()
    try:
        with pytest.raises(JournalLockError):
            JournalLock(lock_path).acquire()
    finally:
        first.release()
    second = JournalLock(lock_path).acquire()
    second.release()


def test_journal_is_not_world_readable(tmp_path):
    path = tmp_path / "write.sqlite"
    Journal(path).close()
    mode = path.stat().st_mode & 0o777
    assert mode & 0o077 == 0


def test_new_run_id_has_mode_prefix():
    assert new_run_id("merge").startswith("merge-")


def test_unknown_run_returns_none(tmp_path):
    j = make_journal(tmp_path)
    try:
        assert j.get_run("missing") is None
        assert j.get_item("missing", 1) is None
    finally:
        j.close()
