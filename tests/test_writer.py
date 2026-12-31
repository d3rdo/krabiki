"""Write layer: merge/wipe/replace/rollback/resume with httpx.MockTransport."""

from __future__ import annotations

import copy
import logging

import httpx
import pytest

from conftest import FakeWaniKani, make_client
from krabiki.api import WaniKaniError
from krabiki.journal import Journal
from krabiki.writer import (
    AccountMismatchError,
    Material,
    apply_plan,
    build_merge_plan,
    build_replace_plan,
    build_restore_plan,
    build_wipe_plan,
    fetch_all_study_materials,
    material_from_normalized,
    material_from_resource,
    resume_run,
    restore_from_snapshot,
    rollback_run,
    verify_applied,
)

TOKEN = "test-token-0123456789abcdef"


def env(tmp_path, materials, **kwargs):
    fake = FakeWaniKani(materials, **kwargs)
    client = make_client(fake.handler)
    journal = Journal(tmp_path / "journal" / "write.sqlite")
    return fake, client, journal


def materials_map(client):
    return {m.subject_id: m for m in fetch_all_study_materials(client)}


# -- merge: dry-run, apply, idempotency, notes -----------------------------------


def test_merge_dry_run_apply_and_idempotent_rerun(tmp_path):
    fake, client, journal = env(
        tmp_path,
        [
            {"id": 10, "subject_id": 1, "synonyms": ["a"]},
            {"id": 11, "subject_id": 2, "synonyms": ["x", "y"]},
        ],
    )
    try:
        desired = {1: ["a", "b"], 2: ["x"], 3: ["новый"]}
        plan = build_merge_plan(materials_map(client), desired)
        s = plan["summary"]
        assert (s["writes"], s["put"], s["post"], s["skip"]) == (2, 1, 1, 1)
        by_id = {it["subject_id"]: it for it in plan["items"]}
        assert by_id[1]["op"] == "update" and by_id[1]["target"] == ["a", "b"]
        assert by_id[1]["added"] == ["b"]
        assert by_id[2]["op"] == "skip" and "added_empty" in by_id[2]["reasons"]
        assert by_id[3]["op"] == "create" and by_id[3]["target"] == ["новый"]
        assert fake.writes() == 0  # dry-run never writes

        summary = apply_plan(client, journal, plan, verify_get=True)
        assert summary["status"] == "completed"
        assert summary["counts"] == {"applied": 2}
        assert fake.synonyms(1) == ["a", "b"]
        assert fake.synonyms(2) == ["x", "y"]
        assert fake.synonyms(3) == ["новый"]
        assert fake.count("PUT") == 1 and fake.count("POST") == 1

        applied = journal.list_items(summary["run_id"], status="applied")
        assert sorted(it["subject_id"] for it in applied) == [1, 3]
        created = journal.get_item(summary["run_id"], 3)
        assert created["op"] == "create" and created["material_id"] == fake.material_id(3)
        assert created["after"]["meaning_synonyms"] == ["новый"]

        # Second dry-run from fresh state: 0 writes.
        writes_before = fake.writes()
        plan2 = build_merge_plan(materials_map(client), desired)
        assert plan2["summary"]["writes"] == 0
        summary2 = apply_plan(client, journal, plan2)
        assert summary2["run_id"] != summary["run_id"]
        assert summary2["planned_writes"] == 0
        assert fake.writes() == writes_before
        assert verify_applied(client, journal, summary["run_id"])["ok"] is True
    finally:
        journal.close()


def test_merge_preserves_notes_and_sends_only_synonyms(tmp_path):
    fake, client, journal = env(
        tmp_path,
        [{"id": 10, "subject_id": 1, "synonyms": ["a"], "meaning_note": "важная заметка", "reading_note": "r"}],
    )
    try:
        plan = build_merge_plan(materials_map(client), {1: ["b"]})
        apply_plan(client, journal, plan, verify_get=True)
        assert fake.synonyms(1) == ["a", "b"]
        assert fake.notes(1) == ("важная заметка", "r")
        put = [r for r in fake.requests if r["method"] == "PUT"][0]
        assert put["body"] == {"study_material": {"meaning_synonyms": ["a", "b"]}}
    finally:
        journal.close()


def test_apply_422_stops_and_leaves_account_unchanged(tmp_path):
    fake, client, journal = env(
        tmp_path,
        [
            {"id": 10, "subject_id": 1, "synonyms": ["a"]},
            {"id": 11, "subject_id": 2, "synonyms": ["a"]},
            {"id": 12, "subject_id": 3, "synonyms": ["a"]},
        ],
        max_synonyms=8,
        reject_duplicates=True,
    )
    try:
        desired = {
            1: ["a", "b"],
            2: ["a"] + [f"t{i}" for i in range(1, 10)],  # 10 items > limit 8
            3: ["a", "c"],
        }
        plan = build_merge_plan(materials_map(client), desired)
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "incomplete"
        assert summary["aborted"] is True
        assert summary["counts"]["applied"] == 1
        assert summary["counts"]["aborted"] == 1
        assert summary["not_attempted"] == 1
        item2 = journal.get_item(summary["run_id"], 2)
        assert item2["status"] == "error" and item2["http_status"] == 422
        assert "at most 8" in item2["error"]
        assert fake.synonyms(1) == ["a", "b"]
        assert fake.synonyms(2) == ["a"]
        assert fake.synonyms(3) == ["a"]  # never attempted
        # The untouched item is journaled as pending, so resume can finish it.
        assert journal.get_item(summary["run_id"], 3)["status"] == "pending"
    finally:
        journal.close()


def test_apply_422_on_duplicate_target(tmp_path):
    fake, client, journal = env(
        tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a"]}], reject_duplicates=True
    )
    try:
        plan = build_merge_plan(materials_map(client), {1: ["b"]})
        plan["items"][0]["target"] = ["a", "b", "b"]  # hand-made invalid payload
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "aborted"
        item = journal.get_item(summary["run_id"], 1)
        assert item["status"] == "error" and item["http_status"] == 422
        assert "duplicates" in item["error"]
        assert fake.synonyms(1) == ["a"]
    finally:
        journal.close()


# -- wipe -------------------------------------------------------------------------


def test_wipe_dry_run_and_apply_with_bulk_preflight(tmp_path):
    fake, client, journal = env(
        tmp_path,
        [
            {"id": 1, "subject_id": 101, "synonyms": ["a", "b"], "meaning_note": "n", "reading_note": "r"},
            {"id": 2, "subject_id": 102, "synonyms": ["c"]},
            {"id": 3, "subject_id": 103, "synonyms": []},
            {"id": 4, "subject_id": 104, "synonyms": ["h"], "hidden": True},
            {"id": 5, "subject_id": 105, "synonyms": ["h2"]},
        ],
        page_size=2,
    )
    try:
        mats = fetch_all_study_materials(client)  # exercises pagination
        assert len(mats) == 5
        plan = build_wipe_plan(mats, hidden_policy="skip", hidden_subject_ids={105})
        s = plan["summary"]
        assert (s["writes"], s["put"], s["post"], s["skip"]) == (2, 2, 0, 3)
        assert s["writes_with_notes"] == 1
        assert s["writes_on_hidden_subjects"] == 0
        assert s["skip_reasons"] == {"already_empty": 1, "hidden_subject": 2}
        by_id = {it["subject_id"]: it for it in plan["items"]}
        assert by_id[101]["target"] == [] and by_id[101]["notes_present"] is True
        assert by_id[104]["op"] == "skip" and "hidden_subject" in by_id[104]["reasons"]
        assert fake.writes() == 0

        plan_wipe_hidden = build_wipe_plan(mats, hidden_policy="wipe", hidden_subject_ids={105})
        assert plan_wipe_hidden["summary"]["writes"] == 4

        before_requests = len(fake.requests)
        summary = apply_plan(client, journal, plan, verify_get=True)
        new_requests = fake.requests[before_requests:]
        assert summary["status"] == "completed"
        assert summary["counts"] == {"applied": 2}
        assert fake.count("PUT") == 2
        # One bulk preflight of the whole collection (5 materials, page_size=2
        # -> 3 pages at per_page=500, without subject_ids), then no per-item
        # GET before PUT; verify_get adds one GET after each PUT.
        assert new_requests[0]["method"] == "GET" and new_requests[0]["path"] == "/v2/user"
        after_user = new_requests[1:]
        assert [r["method"] for r in after_user] == ["GET", "GET", "GET", "PUT", "GET", "PUT", "GET"]
        collection_gets = [
            r for r in after_user
            if r["method"] == "GET" and r["path"] == "/v2/study_materials"
        ]
        assert len(collection_gets) == 3
        assert all(r["params"].get("per_page") == "500" for r in collection_gets)
        assert all("subject_ids" not in r["params"] for r in collection_gets)
        # The only /study_materials/{id} GETs are verify_get after each PUT.
        item_gets = [
            r for r in after_user
            if r["method"] == "GET" and r["path"].startswith("/v2/study_materials/")
        ]
        assert [r["path"] for r in item_gets] == ["/v2/study_materials/1", "/v2/study_materials/2"]
        assert [r["path"] for r in after_user[3:]] == [
            "/v2/study_materials/1", "/v2/study_materials/1",
            "/v2/study_materials/2", "/v2/study_materials/2",
        ]
        put_order = [r["path"] for r in new_requests if r["method"] == "PUT"]
        assert put_order == ["/v2/study_materials/1", "/v2/study_materials/2"]

        assert fake.synonyms(101) == [] and fake.notes(101) == ("n", "r")
        assert fake.synonyms(102) == []
        assert fake.synonyms(103) == []
        assert fake.synonyms(104) == ["h"]  # hidden skipped
        assert fake.synonyms(105) == ["h2"]  # hidden by subject set
        # Already-empty material and hidden material were not PUT.
        puts = [r["path"] for r in fake.requests if r["method"] == "PUT"]
        assert puts == ["/v2/study_materials/1", "/v2/study_materials/2"]

        # Re-plan from fresh state is 0 writes.
        plan_again = build_wipe_plan(
            fetch_all_study_materials(client), hidden_policy="skip", hidden_subject_ids={105}
        )
        assert plan_again["summary"]["writes"] == 0
    finally:
        journal.close()


def test_wipe_404_is_recorded_and_skipped(tmp_path):
    fake, client, journal = env(
        tmp_path,
        [
            {"id": 1, "subject_id": 101, "synonyms": ["a"]},
            {"id": 2, "subject_id": 102, "synonyms": ["b"]},
        ],
    )
    try:
        plan = build_wipe_plan(fetch_all_study_materials(client), hidden_policy="wipe")
        fake.intercept("PUT", 1, lambda fake_, method, key, body: httpx.Response(404, json={"error": "gone"}))
        summary = apply_plan(client, journal, plan)
        # 404 is recorded and skipped; the run continues with the second material.
        assert summary["status"] == "completed_with_errors"
        assert journal.get_item(summary["run_id"], 101)["http_status"] == 404
        assert journal.get_item(summary["run_id"], 102)["status"] == "applied"
        assert fake.synonyms(102) == []
    finally:
        journal.close()


# -- resume / reconcile -----------------------------------------------------------


def test_timeout_after_server_applied_is_reconciled_without_retry(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a"]}])
    try:
        def applied_then_timeout(fake_, method, key, body):
            fake_.materials[key]["data"]["meaning_synonyms"] = list(body["study_material"]["meaning_synonyms"])
            fake_._touch(key)
            raise httpx.ReadTimeout("timed out after apply")

        fake.intercept("PUT", 10, applied_then_timeout)
        plan = build_merge_plan(materials_map(client), {1: ["b"]})
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "completed"
        assert summary["counts"] == {"applied": 1}
        item = journal.get_item(summary["run_id"], 1)
        assert item["status"] == "applied"
        assert item["after"]["meaning_synonyms"] == ["a", "b"]
        assert "reconciled" in (item["error"] or "")
        assert fake.count("PUT") == 1  # no blind retry after timeout
        assert fake.synonyms(1) == ["a", "b"]
        # The unknown outcome is resolved by a reconcile GET after the PUT.
        put_index = next(i for i, r in enumerate(fake.requests) if r["method"] == "PUT")
        reconcile_gets = [
            r for r in fake.requests[put_index + 1:]
            if r["method"] == "GET" and r["path"] == "/v2/study_materials/10"
        ]
        assert len(reconcile_gets) == 1
    finally:
        journal.close()


def test_timeout_without_apply_stays_pending_then_resume_completes(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a"]}])
    try:
        fake.intercept("PUT", 10, lambda fake_, method, key, body: (_ for _ in ()).throw(httpx.ReadTimeout("net")))
        plan = build_merge_plan(materials_map(client), {1: ["b"]})
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "incomplete"
        assert "safe to resume" in summary["abort_reason"]
        item = journal.get_item(summary["run_id"], 1)
        assert item["status"] == "pending" and "safe to retry" in item["error"]
        assert fake.count("PUT") == 1 and fake.synonyms(1) == ["a"]

        resumed = resume_run(client, journal, summary["run_id"])
        assert resumed["status"] == "completed"
        assert resumed["counts"] == {"applied": 1}
        item = journal.get_item(summary["run_id"], 1)
        assert item["status"] == "applied"
        assert fake.synonyms(1) == ["a", "b"]
        assert fake.count("PUT") == 2
        # Reconcile and resume both confirm state with a fresh GET by id before retrying.
        gets = [r for r in fake.requests if r["method"] == "GET" and r["path"] == "/v2/study_materials/10"]
        assert len(gets) >= 2
    finally:
        journal.close()


def test_5xx_without_apply_stays_pending_then_resume_completes(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a"]}])
    try:
        fake.intercept("PUT", 10, lambda fake_, method, key, body: httpx.Response(500, text="boom"))
        plan = build_merge_plan(materials_map(client), {1: ["b"]})
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "incomplete"
        assert journal.get_item(summary["run_id"], 1)["status"] == "pending"
        assert fake.count("PUT") == 1

        resumed = resume_run(client, journal, summary["run_id"])
        assert resumed["status"] == "completed"
        assert fake.synonyms(1) == ["a", "b"]
        assert fake.count("PUT") == 2
    finally:
        journal.close()


def test_resume_reconciles_item_already_at_target_without_new_write(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a"]}])
    try:
        fake.intercept("PUT", 10, lambda fake_, method, key, body: (_ for _ in ()).throw(httpx.ReadTimeout("net")))
        plan = build_merge_plan(materials_map(client), {1: ["b"]})
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "incomplete"
        # Server state reaches target out-of-band before resume.
        fake.materials[10]["data"]["meaning_synonyms"] = ["a", "b"]
        resumed = resume_run(client, journal, summary["run_id"])
        assert resumed["status"] == "completed"
        assert resumed["counts"] == {"applied": 1}
        assert journal.get_item(summary["run_id"], 1)["status"] == "applied"
        assert fake.count("PUT") == 1  # no extra write
    finally:
        journal.close()


def test_resume_marks_conflict_on_external_edit(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a"]}])
    try:
        fake.intercept("PUT", 10, lambda fake_, method, key, body: (_ for _ in ()).throw(httpx.ReadTimeout("net")))
        plan = build_merge_plan(materials_map(client), {1: ["b"]})
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "incomplete"
        # Simulated external edit (e.g. the user in the web UI) before resume.
        fake.materials[10]["data"]["meaning_synonyms"] = ["a", "чужое"]
        resumed = resume_run(client, journal, summary["run_id"])
        assert resumed["status"] == "completed_with_errors"
        assert resumed["counts"] == {"conflict": 1}
        item = journal.get_item(summary["run_id"], 1)
        assert item["status"] == "conflict"
        assert item["after"]["meaning_synonyms"] == ["a", "чужое"]
        assert fake.synonyms(1) == ["a", "чужое"]
        assert fake.count("PUT") == 1
    finally:
        journal.close()


def test_resume_uses_per_item_gets_for_pending_tail(tmp_path):
    fake, client, journal = env(
        tmp_path,
        [
            {"id": 10, "subject_id": 1, "synonyms": ["a"]},
            {"id": 11, "subject_id": 2, "synonyms": ["b"]},
            {"id": 12, "subject_id": 3, "synonyms": ["c"]},
        ],
    )
    try:
        fake.intercept("PUT", 11, lambda *_: (_ for _ in ()).throw(httpx.ReadTimeout("net")))
        plan = build_replace_plan(materials_map(client), {1: ["x"], 2: ["y"], 3: ["z"]})
        memo_apply = len(fake.requests)
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "incomplete"
        assert journal.get_item(summary["run_id"], 1)["status"] == "applied"
        assert journal.get_item(summary["run_id"], 2)["status"] == "pending"
        assert journal.get_item(summary["run_id"], 3)["status"] == "pending"

        # apply did one bulk collection pass (3 materials, page_size=2 -> 2
        # pages without subject_ids) before its first PUT; the only per-item
        # GET is the reconcile after the PUT timeout.
        apply_requests = fake.requests[memo_apply:]
        first_put = next(i for i, r in enumerate(apply_requests) if r["method"] == "PUT")
        pre_put_gets = [r for r in apply_requests[:first_put] if r["method"] == "GET"]
        assert [r["path"] for r in pre_put_gets] == [
            "/v2/user",
            "/v2/study_materials",
            "/v2/study_materials",
        ]
        assert all("subject_ids" not in r["params"] for r in pre_put_gets[1:])
        assert any(
            r["method"] == "GET" and r["path"] == "/v2/study_materials/11"
            for r in apply_requests[first_put + 1:]
        )

        memo_resume = len(fake.requests)
        resumed = resume_run(client, journal, summary["run_id"])
        assert resumed["status"] == "completed"
        resume_requests = fake.requests[memo_resume:]
        # resume keeps its per-item GET for each pending item (by material id).
        resume_gets = [r["path"] for r in resume_requests if r["method"] == "GET"]
        assert resume_gets == [
            "/v2/user",
            "/v2/study_materials/11",
            "/v2/study_materials/12",
        ]
        assert all(r["path"] != "/v2/study_materials" for r in resume_requests)
        assert [r["path"] for r in resume_requests if r["method"] == "PUT"] == [
            "/v2/study_materials/11",
            "/v2/study_materials/12",
        ]
        assert fake.synonyms(2) == ["y"] and fake.synonyms(3) == ["z"]
    finally:
        journal.close()


def test_precheck_conflict_does_not_write(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a"]}])
    try:
        plan = build_merge_plan(materials_map(client), {1: ["b"]})
        fake.materials[10]["data"]["meaning_synonyms"] = ["a", "чужое"]
        summary = apply_plan(client, journal, plan, precheck=True)
        assert summary["counts"] == {"conflict": 1}
        assert fake.count("PUT") == 0
        assert journal.get_item(summary["run_id"], 1)["status"] == "conflict"
        assert fake.synonyms(1) == ["a", "чужое"]
    finally:
        journal.close()


# -- stale plan guard: fresh live check before PUT --------------------------------


def test_apply_merge_preserves_synonym_added_between_dry_run_and_apply(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a"]}])
    try:
        plan = build_merge_plan(materials_map(client), {1: ["b"]})
        assert plan["items"][0]["target"] == ["a", "b"]
        # User adds a synonym after dry-run and before apply.
        fake.materials[10]["data"]["meaning_synonyms"] = ["a", "моё"]
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "completed"
        assert summary["counts"] == {"applied": 1}
        assert fake.synonyms(1) == ["a", "моё", "b"]
        assert fake.count("PUT") == 1
        put = [r for r in fake.requests if r["method"] == "PUT"][0]
        assert put["body"] == {"study_material": {"meaning_synonyms": ["a", "моё", "b"]}}
        item = journal.get_item(summary["run_id"], 1)
        assert item["status"] == "applied"
        assert item["before"]["meaning_synonyms"] == ["a", "моё"]
        assert item["target"] == ["a", "моё", "b"]
        # verify sees the recalculated target; rollback restores the live
        # state from just before our write (keeping the user's addition).
        assert verify_applied(client, journal, summary["run_id"])["ok"] is True
        rb = rollback_run(client, journal, summary["run_id"])
        assert rb["status"] == "completed"
        assert fake.synonyms(1) == ["a", "моё"]
    finally:
        journal.close()


def test_merge_recalculated_target_survives_timeout_and_resume(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a"]}])
    try:
        plan = build_merge_plan(materials_map(client), {1: ["b"]})
        fake.materials[10]["data"]["meaning_synonyms"] = ["a", "моё"]
        fake.intercept("PUT", 10, lambda *_: (_ for _ in ()).throw(httpx.ReadTimeout("net")))
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "incomplete"
        item = journal.get_item(summary["run_id"], 1)
        assert item["status"] == "pending"
        assert item["before"]["meaning_synonyms"] == ["a", "моё"]
        assert item["target"] == ["a", "моё", "b"]
        assert fake.count("PUT") == 1

        resumed = resume_run(client, journal, summary["run_id"])
        assert resumed["status"] == "completed"
        assert resumed["counts"] == {"applied": 1}
        assert fake.synonyms(1) == ["a", "моё", "b"]
        assert verify_applied(client, journal, summary["run_id"])["ok"] is True
        rb = rollback_run(client, journal, summary["run_id"])
        assert rb["status"] == "completed"
        assert fake.synonyms(1) == ["a", "моё"]
    finally:
        journal.close()


@pytest.mark.parametrize(
    "live",
    [["a"], ["a", "чужое"], []],
    ids=["removed", "changed", "emptied"],
)
def test_apply_merge_conflict_when_user_removed_or_changed_synonyms(tmp_path, live):
    fake, client, journal = env(
        tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a", "b"]}]
    )
    try:
        plan = build_merge_plan(materials_map(client), {1: ["c"]})
        assert plan["items"][0]["op"] == "update"
        fake.materials[10]["data"]["meaning_synonyms"] = list(live)
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "completed_with_errors"
        assert summary["counts"] == {"conflict": 1}
        assert fake.count("PUT") == 0
        assert fake.synonyms(1) == live
        item = journal.get_item(summary["run_id"], 1)
        assert item["status"] == "conflict"
        assert item["after"]["meaning_synonyms"] == live
        assert "merge" in item["error"]
    finally:
        journal.close()


def test_apply_replace_conflict_when_live_changed_after_dry_run(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a"]}])
    try:
        plan = build_replace_plan(materials_map(client), {1: ["b"]})
        fake.materials[10]["data"]["meaning_synonyms"] = ["a", "моё"]
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "completed_with_errors"
        assert summary["counts"] == {"conflict": 1}
        assert fake.count("PUT") == 0
        assert fake.synonyms(1) == ["a", "моё"]
        item = journal.get_item(summary["run_id"], 1)
        assert item["status"] == "conflict"
        assert item["after"]["meaning_synonyms"] == ["a", "моё"]
    finally:
        journal.close()


def test_apply_wipe_conflict_when_live_changed_after_dry_run(tmp_path):
    fake, client, journal = env(
        tmp_path, [{"id": 1, "subject_id": 101, "synonyms": ["a", "b"]}]
    )
    try:
        plan = build_wipe_plan(fetch_all_study_materials(client))
        fake.materials[1]["data"]["meaning_synonyms"] = ["a", "b", "моё"]
        summary = apply_plan(client, journal, plan)
        assert summary["counts"] == {"conflict": 1}
        assert fake.count("PUT") == 0
        assert fake.synonyms(101) == ["a", "b", "моё"]
        assert journal.get_item(summary["run_id"], 101)["status"] == "conflict"
    finally:
        journal.close()


def test_apply_replace_live_already_target_is_applied_noop(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a"]}])
    try:
        plan = build_replace_plan(materials_map(client), {1: ["b"]})
        fake.materials[10]["data"]["meaning_synonyms"] = ["b"]
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "completed"
        assert summary["counts"] == {"applied": 1}
        assert fake.count("PUT") == 0
        assert verify_applied(client, journal, summary["run_id"])["ok"] is True
    finally:
        journal.close()


def test_apply_conflict_when_notes_changed_after_dry_run(tmp_path):
    fake, client, journal = env(
        tmp_path,
        [{"id": 10, "subject_id": 1, "synonyms": ["a"], "meaning_note": "заметка"}],
    )
    try:
        plan = build_merge_plan(materials_map(client), {1: ["b"]})
        fake.materials[10]["data"]["meaning_note"] = "правка пользователя"
        summary = apply_plan(client, journal, plan)
        assert summary["counts"] == {"conflict": 1}
        assert fake.count("PUT") == 0
        assert fake.synonyms(1) == ["a"]
        assert fake.notes(1) == ("правка пользователя", "")
        item = journal.get_item(summary["run_id"], 1)
        assert item["status"] == "conflict" and "notes" in item["error"]
    finally:
        journal.close()


def test_precheck_merge_added_synonym_is_conflict_not_overwritten(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a"]}])
    try:
        plan = build_merge_plan(materials_map(client), {1: ["b"]})
        fake.materials[10]["data"]["meaning_synonyms"] = ["a", "моё"]
        summary = apply_plan(client, journal, plan, precheck=True)
        assert summary["counts"] == {"conflict": 1}
        assert fake.count("PUT") == 0
        assert fake.synonyms(1) == ["a", "моё"]
    finally:
        journal.close()


def test_precheck_create_existing_equal_target_is_applied_noop(tmp_path):
    fake, client, journal = env(
        tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["цель"]}]
    )
    try:
        plan = build_replace_plan({}, {1: ["цель"]})
        assert plan["items"][0]["op"] == "create"
        summary = apply_plan(client, journal, plan, precheck=True)
        assert summary["status"] == "completed"
        assert summary["counts"] == {"applied": 1}
        assert fake.count("POST") == 0 and fake.writes() == 0
        item = journal.get_item(summary["run_id"], 1)
        assert item["status"] == "applied"
        assert item["material_id"] == 10
        assert verify_applied(client, journal, summary["run_id"])["ok"] is True
        # Rollback of a no-op create must not wipe the existing material.
        rb = rollback_run(client, journal, summary["run_id"])
        assert fake.synonyms(1) == ["цель"]
    finally:
        journal.close()


def test_precheck_create_existing_different_synonyms_is_conflict(tmp_path):
    fake, client, journal = env(
        tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["чужое"]}]
    )
    try:
        plan = build_replace_plan({}, {1: ["цель"]})
        summary = apply_plan(client, journal, plan, precheck=True)
        assert summary["status"] == "completed_with_errors"
        assert summary["counts"] == {"conflict": 1}
        assert fake.count("POST") == 0
        assert fake.synonyms(1) == ["чужое"]
    finally:
        journal.close()


def test_precheck_data_updated_at_change_is_conflict(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a"]}])
    try:
        plan = build_replace_plan(materials_map(client), {1: ["b"]})
        # Synonyms and notes unchanged, only data_updated_at changed.
        fake.materials[10]["data_updated_at"] = "2026-12-31T00:00:00.000000Z"
        summary = apply_plan(client, journal, plan, precheck=True)
        assert summary["status"] == "completed_with_errors"
        assert summary["counts"] == {"conflict": 1}
        assert fake.count("PUT") == 0
        assert fake.synonyms(1) == ["a"]
        item = journal.get_item(summary["run_id"], 1)
        assert item["status"] == "conflict"
        assert "precheck: live state changed before write" in item["error"]
    finally:
        journal.close()


def test_apply_without_precheck_ignores_data_updated_at_only_change(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a"]}])
    try:
        plan = build_replace_plan(materials_map(client), {1: ["b"]})
        fake.materials[10]["data_updated_at"] = "2026-12-31T00:00:00.000000Z"
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "completed"
        assert summary["counts"] == {"applied": 1}
        assert fake.count("PUT") == 1
        assert fake.synonyms(1) == ["b"]
    finally:
        journal.close()


def test_create_existing_equal_target_is_applied_noop_without_precheck(tmp_path):
    fake, client, journal = env(
        tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["цель"]}]
    )
    try:
        plan = build_replace_plan({}, {1: ["цель"]})
        assert plan["items"][0]["op"] == "create"
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "completed"
        assert summary["counts"] == {"applied": 1}
        assert fake.count("POST") == 0 and fake.writes() == 0
        item = journal.get_item(summary["run_id"], 1)
        assert item["status"] == "applied"
        assert item["material_id"] == 10
        # The live state is recorded as ``before`` so rollback of the no-op
        # does not wipe the pre-existing material.
        assert item["before"]["meaning_synonyms"] == ["цель"]
        assert item["target"] == ["цель"]
        assert verify_applied(client, journal, summary["run_id"])["ok"] is True
        rb = rollback_run(client, journal, summary["run_id"])
        assert rb["status"] == "completed"
        assert fake.synonyms(1) == ["цель"]
    finally:
        journal.close()


def test_create_existing_different_synonyms_is_conflict_without_precheck(tmp_path):
    fake, client, journal = env(
        tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["чужое"]}]
    )
    try:
        plan = build_replace_plan({}, {1: ["цель"]})
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "completed_with_errors"
        assert summary["counts"] == {"conflict": 1}
        assert fake.count("POST") == 0
        assert fake.synonyms(1) == ["чужое"]
        item = journal.get_item(summary["run_id"], 1)
        assert item["status"] == "conflict"
        assert "material already exists with different synonyms" in item["error"]
    finally:
        journal.close()


@pytest.mark.parametrize("precheck", [False, True], ids=["normal", "precheck"])
def test_apply_bulk_preflight_makes_no_per_item_gets(tmp_path, precheck):
    fake, client, journal = env(
        tmp_path,
        [
            {"id": 1, "subject_id": 1, "synonyms": ["old1"]},
            {"id": 2, "subject_id": 2, "synonyms": ["old2"]},
            {"id": 3, "subject_id": 3, "synonyms": ["old3"]},
            {"id": 4, "subject_id": 4, "synonyms": ["old4"]},
        ],
        page_size=2,
    )
    try:
        plan = build_replace_plan(
            materials_map(client),
            {1: ["new1"], 2: ["new2"], 3: ["new3"], 4: ["new4"], 5: ["new5"]},
        )
        assert plan["summary"]["writes"] == 5
        memo = len(fake.requests)
        summary = apply_plan(client, journal, plan, precheck=precheck)
        requests = fake.requests[memo:]
        assert summary["status"] == "completed"
        assert summary["counts"] == {"applied": 5}
        assert fake.count("POST") == 1 and fake.count("PUT") == 4

        # Exactly one bulk collection pass: 4 existing materials at
        # page_size=2 -> 2 pages; GET /user + collection pages only.  No
        # GET /study_materials?subject_ids=... and no per-item GET by id.
        gets = [r for r in requests if r["method"] == "GET"]
        assert [r["path"] for r in gets] == [
            "/v2/user",
            "/v2/study_materials",
            "/v2/study_materials",
        ]
        assert all("subject_ids" not in r["params"] for r in gets[1:])
        assert all(r["params"].get("per_page") == "500" for r in gets[1:])
        # No GET at all after the preflight: all writes go directly as PUT/POST.
        first_write = next(i for i, r in enumerate(requests) if r["method"] in ("PUT", "POST"))
        assert all(r["method"] in ("PUT", "POST") for r in requests[first_write:])
        assert fake.synonyms(1) == ["new1"]
        assert fake.synonyms(4) == ["new4"]
        assert fake.synonyms(5) == ["new5"]
    finally:
        journal.close()


def test_preflight_collection_get_failure_writes_nothing_and_closes_run(tmp_path):
    fake = FakeWaniKani([{"id": 10, "subject_id": 1, "synonyms": ["a"]}])

    def handler(request):
        if request.method == "GET" and request.url.path == "/v2/study_materials":
            return httpx.Response(500, text="boom")
        return fake.handler(request)

    client = make_client(handler, max_retries=0)
    journal = Journal(tmp_path / "journal" / "write.sqlite")
    try:
        plan = build_replace_plan({1: Material(10, 1, ["a"])}, {1: ["b"]})
        with pytest.raises(WaniKaniError, match="preflight"):
            apply_plan(client, journal, plan)
        assert fake.writes() == 0
        assert fake.synonyms(1) == ["a"]
        runs = journal.list_runs()
        assert len(runs) == 1
        assert runs[0]["status"] == "incomplete"
        item = journal.get_item(runs[0]["run_id"], 1)
        assert item["status"] == "pending"
        assert item["attempts"] == 0
        summary = runs[0]["summary"]
        assert summary["status"] == "incomplete"
        assert summary["aborted"] is True
        assert summary["processed"] == 0
        assert summary["not_attempted"] == 1
        assert "preflight" in summary["abort_reason"]
        assert "nothing was written" in summary["abort_reason"]
    finally:
        client.close()
        journal.close()


# -- plan validation ---------------------------------------------------------------


def test_apply_rejects_bad_plan_version_before_any_request(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a"]}])
    try:
        plan = build_merge_plan(materials_map(client), {1: ["b"]})
        requests_before = len(fake.requests)
        plan["plan_version"] = 2
        with pytest.raises(ValueError, match="plan_version"):
            apply_plan(client, journal, plan)
        assert len(fake.requests) == requests_before
        assert fake.writes() == 0
        assert journal.list_runs() == []
        assert journal.list_items("anything") == []
    finally:
        journal.close()


def test_apply_validates_plan_structure_before_anything(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a"]}])
    try:
        base = build_merge_plan(materials_map(client), {1: ["b"]})
        create_base = build_merge_plan({}, {3: ["новый"]})
        requests_before = len(fake.requests)

        def expect_invalid(plan, match):
            with pytest.raises(ValueError, match=match):
                apply_plan(client, journal, plan)
            assert len(fake.requests) == requests_before
            assert fake.writes() == 0
            assert journal.list_runs() == []

        p = copy.deepcopy(base); del p["plan_version"]
        expect_invalid(p, "plan_version")
        p = copy.deepcopy(base); p["plan_version"] = 2
        expect_invalid(p, "plan_version")
        p = copy.deepcopy(base); p["mode"] = None
        expect_invalid(p, "mode")
        p = copy.deepcopy(base); p["mode"] = "  "
        expect_invalid(p, "mode")
        p = copy.deepcopy(base); p["items"] = {"subject_id": 1}
        expect_invalid(p, "items")
        p = copy.deepcopy(base); p["items"][0] = "not-an-object"
        expect_invalid(p, "object")
        p = copy.deepcopy(base); del p["items"][0]["subject_id"]
        expect_invalid(p, "subject_id")
        p = copy.deepcopy(base); p["items"][0]["subject_id"] = "1"
        expect_invalid(p, "subject_id")
        p = copy.deepcopy(base); p["items"][0]["op"] = "delete"
        expect_invalid(p, "op")
        p = copy.deepcopy(base); p["items"][0]["target"] = "a,b"
        expect_invalid(p, "target")
        p = copy.deepcopy(base); p["items"][0]["target"] = ["a", 1]
        expect_invalid(p, "target")
        p = copy.deepcopy(base); p["items"][0]["material_id"] = None
        p["items"][0]["before"]["material_id"] = None
        expect_invalid(p, "material_id")
        p = copy.deepcopy(base); p["items"][0]["before"] = "nope"
        expect_invalid(p, "before")
        p = copy.deepcopy(base); p["items"][0]["before"]["meaning_synonyms"] = "a"
        expect_invalid(p, "meaning_synonyms")
        p = copy.deepcopy(create_base); p["items"][0]["material_id"] = 10
        expect_invalid(p, "material_id")
        p = copy.deepcopy(base); p["items"].append(copy.deepcopy(p["items"][0]))
        expect_invalid(p, "duplicate")
    finally:
        journal.close()


def test_apply_invalid_second_item_does_not_half_apply(tmp_path):
    fake, client, journal = env(
        tmp_path,
        [
            {"id": 10, "subject_id": 1, "synonyms": ["a"]},
            {"id": 11, "subject_id": 2, "synonyms": ["x"]},
        ],
    )
    try:
        plan = build_merge_plan(materials_map(client), {1: ["b"], 2: ["y"]})
        assert [it["op"] for it in plan["items"]] == ["update", "update"]
        plan["items"][1]["target"] = "not-a-list"
        requests_before = len(fake.requests)
        with pytest.raises(ValueError, match="target"):
            apply_plan(client, journal, plan)
        assert len(fake.requests) == requests_before
        assert fake.writes() == 0
        assert fake.synonyms(1) == ["a"] and fake.synonyms(2) == ["x"]
        assert journal.list_runs() == []
    finally:
        journal.close()


def test_post_timeout_server_applied_reconciled(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 1, "subject_id": 1, "synonyms": ["a"]}])
    try:
        def create_then_timeout(fake_, method, key, body):
            fake_._handle_post(body)
            raise httpx.ReadTimeout("timeout after create")

        fake.intercept("POST", 3, create_then_timeout)
        plan = build_merge_plan(materials_map(client), {3: ["новый"]})
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "completed"
        assert summary["counts"] == {"applied": 1}
        item = journal.get_item(summary["run_id"], 3)
        assert item["status"] == "applied"
        assert item["material_id"] == fake.material_id(3)
        assert fake.synonyms(3) == ["новый"]
        assert fake.count("POST") == 1  # no blind retry
    finally:
        journal.close()


def test_post_timeout_not_created_then_resume_creates(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 1, "subject_id": 1, "synonyms": ["a"]}])
    try:
        fake.intercept("POST", 3, lambda fake_, method, key, body: (_ for _ in ()).throw(httpx.ReadTimeout("net")))
        plan = build_merge_plan(materials_map(client), {3: ["новый"]})
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "incomplete"
        assert journal.get_item(summary["run_id"], 3)["status"] == "pending"
        assert fake.synonyms(3) is None
        resumed = resume_run(client, journal, summary["run_id"])
        assert resumed["status"] == "completed"
        assert fake.synonyms(3) == ["новый"]
        assert fake.count("POST") == 2
        assert journal.get_item(summary["run_id"], 3)["status"] == "applied"
    finally:
        journal.close()


def test_aborted_run_resume_completes_remaining_items(tmp_path):
    """A 429 abort leaves the rest of the plan pending; resume finishes all of it."""
    fake = FakeWaniKani(
        [
            {"id": 10, "subject_id": 1, "synonyms": ["a"]},
            {"id": 11, "subject_id": 2, "synonyms": ["b"]},
            {"id": 12, "subject_id": 3, "synonyms": ["c"]},
        ]
    )
    state = {"fail": True}

    def handler(request):
        if state["fail"] and request.method == "PUT" and request.url.path.endswith("/11"):
            return httpx.Response(429, headers={"RateLimit-Reset": "0"}, json={"error": "slow"})
        return fake.handler(request)

    client = make_client(handler, max_retries=0)
    journal = Journal(tmp_path / "journal" / "write.sqlite")
    try:
        plan = build_replace_plan(materials_map(client), {1: ["новое1"], 2: ["новое2"], 3: ["новое3"]})
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "incomplete"
        assert summary["processed"] == 2 and summary["not_attempted"] == 1
        assert fake.synonyms(1) == ["новое1"]
        assert fake.synonyms(2) == ["b"] and fake.synonyms(3) == ["c"]  # not written yet
        assert journal.get_item(summary["run_id"], 2)["status"] == "pending"
        assert journal.get_item(summary["run_id"], 3)["status"] == "pending"

        state["fail"] = False
        resumed = resume_run(client, journal, summary["run_id"])
        assert resumed["status"] == "completed"
        assert resumed["resumed_items"] == 2
        assert fake.synonyms(2) == ["новое2"] and fake.synonyms(3) == ["новое3"]
        report = verify_applied(client, journal, summary["run_id"])
        assert report["ok"] is True and report["checked"] == 3
    finally:
        client.close()
        journal.close()


def test_resume_after_422_applies_the_untouched_tail(tmp_path):
    """After a 422 abort the remaining pending items are still applied on resume."""
    fake = FakeWaniKani(
        [
            {"id": 10, "subject_id": 1, "synonyms": ["a"]},
            {"id": 11, "subject_id": 2, "synonyms": ["b"]},
            {"id": 12, "subject_id": 3, "synonyms": ["c"]},
        ],
        max_synonyms=8,
    )
    client = make_client(fake.handler)
    journal = Journal(tmp_path / "journal" / "write.sqlite")
    try:
        plan = build_replace_plan(
            materials_map(client),
            {1: ["x"], 2: ["y"] + [f"t{i}" for i in range(1, 10)], 3: ["z"]},
        )
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "incomplete"
        assert journal.get_item(summary["run_id"], 2)["status"] == "error"
        assert journal.get_item(summary["run_id"], 3)["status"] == "pending"
        assert fake.synonyms(3) == ["c"]

        resumed = resume_run(client, journal, summary["run_id"])
        # item 2 keeps its error and is not retried; the untouched item 3 is applied
        assert resumed["status"] == "completed_with_errors"
        assert journal.get_item(summary["run_id"], 3)["status"] == "applied"
        assert fake.synonyms(3) == ["z"]
        assert fake.count("PUT") == 3  # 1 + 2 (item 2 only once)
    finally:
        journal.close()


def test_resume_create_conflict_when_material_exists_with_other_synonyms(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 1, "subject_id": 1, "synonyms": ["a"]}])
    try:
        fake.intercept("POST", 3, lambda *_: (_ for _ in ()).throw(httpx.ReadTimeout("net")))
        plan = build_merge_plan(materials_map(client), {3: ["новый"]})
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "incomplete"
        assert journal.get_item(summary["run_id"], 3)["status"] == "pending"
        # somebody else creates the material for subject 3 before resume
        fake.add_material({"id": 77, "subject_id": 3, "synonyms": ["чужое"]})
        memo = len(fake.requests)
        resumed = resume_run(client, journal, summary["run_id"])
        assert resumed["status"] == "completed_with_errors"
        item = journal.get_item(summary["run_id"], 3)
        assert item["status"] == "conflict"
        assert fake.synonyms(3) == ["чужое"]
        assert fake.count("POST") == 1  # no second POST attempt
        # resume checks the pending create with a per-item filtered GET.
        resume_gets = [r for r in fake.requests[memo:] if r["method"] == "GET"]
        assert any(
            r["path"] == "/v2/study_materials" and r["params"].get("subject_ids") == "3"
            for r in resume_gets
        )
        assert all(
            not (r["path"] == "/v2/study_materials" and "subject_ids" not in r["params"])
            for r in resume_gets
        )
    finally:
        journal.close()


def test_apply_crash_marks_run_interrupted_and_resume_continues(tmp_path):
    fake, client, journal = env(
        tmp_path,
        [
            {"id": 10, "subject_id": 1, "synonyms": ["a"]},
            {"id": 11, "subject_id": 2, "synonyms": ["b"]},
        ],
    )
    try:
        plan = build_replace_plan(materials_map(client), {1: ["x"], 2: ["y"]})
        calls = {"n": 0}

        def progress(done, total, info):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("boom")

        with pytest.raises(RuntimeError):
            apply_plan(client, journal, plan, progress=progress)
        runs = journal.list_runs()
        run_id = runs[-1]["run_id"]
        assert runs[-1]["status"] == "interrupted"
        assert journal.get_item(run_id, 1)["status"] == "applied"
        assert journal.get_item(run_id, 2)["status"] == "pending"
        resumed = resume_run(client, journal, run_id)
        assert resumed["status"] == "completed"
        assert fake.synonyms(1) == ["x"] and fake.synonyms(2) == ["y"]
    finally:
        journal.close()


# -- rollback ---------------------------------------------------------------------


def test_rollback_merge_restores_before_and_empties_created(tmp_path):
    fake, client, journal = env(
        tmp_path,
        [
            {"id": 10, "subject_id": 1, "synonyms": ["a"], "meaning_note": "n"},
            {"id": 11, "subject_id": 2, "synonyms": ["x"]},
        ],
    )
    try:
        plan = build_merge_plan(materials_map(client), {1: ["b"], 2: ["y"], 3: ["новый"]})
        applied = apply_plan(client, journal, plan, verify_get=True)
        assert applied["status"] == "completed"
        assert fake.synonyms(1) == ["a", "b"] and fake.synonyms(3) == ["новый"]

        rb = rollback_run(client, journal, applied["run_id"], verify_get=True)
        assert rb["status"] == "completed"
        assert rb["counts"] == {"applied": 3}
        assert (journal.get_run(rb["run_id"]).get("params") or {}).get("planned_items") == 3
        assert fake.synonyms(1) == ["a"] and fake.notes(1) == ("n", "")
        assert fake.synonyms(2) == ["x"]
        assert fake.synonyms(3) == []  # no DELETE: functional restore to []
        assert fake.material_id(3) is not None  # the record itself remains
        assert fake.notes(1) == ("n", "")
    finally:
        journal.close()


def test_rollback_after_user_edit_is_conflict_then_partial_removes_only_project_values(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a"]}])
    try:
        plan = build_merge_plan(materials_map(client), {1: ["b"]})
        applied = apply_plan(client, journal, plan)
        assert fake.synonyms(1) == ["a", "b"]
        # User adds own synonym after the import.
        fake.materials[10]["data"]["meaning_synonyms"] = ["a", "b", "c"]

        rb = rollback_run(client, journal, applied["run_id"])
        assert rb["counts"] == {"conflict": 1}
        assert "live state changed after apply" in journal.get_item(rb["run_id"], 1)["error"]
        assert fake.synonyms(1) == ["a", "b", "c"]  # user edits preserved

        rb_partial = rollback_run(client, journal, applied["run_id"], partial=True)
        assert rb_partial["counts"] == {"applied": 1}
        assert fake.synonyms(1) == ["a", "c"]
        assert journal.get_item(rb_partial["run_id"], 1)["target"] == ["a", "c"]
    finally:
        journal.close()


def test_rollback_created_material_with_user_additions_is_conflict(tmp_path):
    fake, client, journal = env(tmp_path, [])
    try:
        applied = apply_plan(client, journal, build_merge_plan({}, {3: ["новый"]}))
        mid = fake.material_id(3)
        fake.materials[mid]["data"]["meaning_synonyms"] = ["новый", "пользовательский"]
        rb = rollback_run(client, journal, applied["run_id"])
        assert rb["counts"] == {"conflict": 1}
        assert fake.synonyms(3) == ["новый", "пользовательский"]
    finally:
        journal.close()


def test_rollback_wipe_restores_before_and_conflicts_if_user_added(tmp_path):
    fake, client, journal = env(
        tmp_path,
        [{"id": 1, "subject_id": 101, "synonyms": ["a", "b"], "meaning_note": "n"}],
    )
    try:
        wipe = apply_plan(client, journal, build_wipe_plan(fetch_all_study_materials(client)))
        assert fake.synonyms(101) == [] and fake.notes(101) == ("n", "")
        rb = rollback_run(client, journal, wipe["run_id"], verify_get=True)
        assert rb["counts"] == {"applied": 1}
        assert fake.synonyms(101) == ["a", "b"] and fake.notes(101) == ("n", "")

        # Wipe again, then the user adds a synonym -> rollback must not overwrite.
        wipe2 = apply_plan(client, journal, build_wipe_plan(fetch_all_study_materials(client)))
        assert fake.synonyms(101) == []
        fake.materials[1]["data"]["meaning_synonyms"] = ["моё"]
        rb2 = rollback_run(client, journal, wipe2["run_id"])
        assert rb2["counts"] == {"conflict": 1}
        assert fake.synonyms(101) == ["моё"]
    finally:
        journal.close()


# -- replace ----------------------------------------------------------------------


def test_replace_plan_apply_and_idempotency(tmp_path):
    fake, client, journal = env(
        tmp_path,
        [
            {"id": 10, "subject_id": 1, "synonyms": ["старое", "old"], "meaning_note": "n"},
            {"id": 11, "subject_id": 2, "synonyms": ["наше"]},
            {"id": 12, "subject_id": 4, "synonyms": ["keep"]},
        ],
    )
    try:
        desired = {1: ["новое", "другое"], 2: ["наше"], 3: ["создать"]}
        plan = build_replace_plan(materials_map(client), desired)
        by_id = {it["subject_id"]: it for it in plan["items"]}
        assert by_id[1]["op"] == "update" and by_id[1]["target"] == ["новое", "другое"]
        assert by_id[1]["removed"] == ["старое", "old"]
        assert by_id[1]["notes_present"] is True
        assert by_id[2]["op"] == "skip" and "already_matches" in by_id[2]["reasons"]
        assert by_id[3]["op"] == "create"
        assert plan["summary"]["writes"] == 2
        assert plan["summary"]["subjects_without_answers_untouched"] == 1

        summary = apply_plan(client, journal, plan, verify_get=True)
        assert summary["counts"] == {"applied": 2}
        assert fake.synonyms(1) == ["новое", "другое"] and fake.notes(1) == ("n", "")
        assert fake.synonyms(2) == ["наше"]
        assert fake.synonyms(3) == ["создать"]
        assert fake.synonyms(4) == ["keep"]  # no answer -> untouched
        put = [r for r in fake.requests if r["method"] == "PUT"][0]
        assert put["body"] == {"study_material": {"meaning_synonyms": ["новое", "другое"]}}

        plan2 = build_replace_plan(materials_map(client), desired)
        assert plan2["summary"]["writes"] == 0
    finally:
        journal.close()


# -- restore from snapshot --------------------------------------------------------


def test_restore_from_snapshot(tmp_path):
    fake, client, journal = env(
        tmp_path,
        [
            {"id": 10, "subject_id": 1, "synonyms": ["изменено"], "meaning_note": "n"},
            {"id": 11, "subject_id": 2, "synonyms": ["c"]},
            {"id": 99, "subject_id": 3, "synonyms": ["новое"]},  # created after snapshot
        ],
    )
    try:
        snapshot = {
            1: Material(10, 1, ["a", "b"], meaning_note="n"),
            2: Material(11, 2, ["c"]),
        }
        plan = build_restore_plan(snapshot, {1: Material(10, 1, ["изменено"]), 2: Material(11, 2, ["c"]), 3: Material(99, 3, ["новое"])}, [1, 2, 3])
        by_id = {it["subject_id"]: it for it in plan["items"]}
        assert by_id[1]["op"] == "update" and by_id[1]["target"] == ["a", "b"]
        assert by_id[2]["op"] == "skip" and "already_restored" in by_id[2]["reasons"]
        assert by_id[3]["op"] == "update" and by_id[3]["target"] == []

        summary = restore_from_snapshot(client, journal, snapshot, [1, 2, 3], verify_get=True)
        assert summary["counts"] == {"applied": 2}
        assert fake.synonyms(1) == ["a", "b"]
        assert fake.synonyms(2) == ["c"]
        assert fake.synonyms(3) == []
        assert fake.notes(1) == ("n", "")  # notes are never overwritten by restore
    finally:
        journal.close()


# -- safety -----------------------------------------------------------------------


def test_account_mismatch_blocks_writes(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a"]}])
    try:
        journal.set_meta("account_id", "someone-else")
        plan = build_merge_plan(materials_map(client), {1: ["b"]})
        with pytest.raises(AccountMismatchError):
            apply_plan(client, journal, plan)
        assert fake.writes() == 0
        assert fake.synonyms(1) == ["a"]
    finally:
        journal.close()


def test_account_mismatch_blocks_resume_and_rollback(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a"]}])
    try:
        plan = build_merge_plan(materials_map(client), {1: ["b"]})
        summary = apply_plan(client, journal, plan)
        fake.account_id = "another-account"
        with pytest.raises(AccountMismatchError):
            rollback_run(client, journal, summary["run_id"])
        with pytest.raises(AccountMismatchError):
            resume_run(client, journal, summary["run_id"])
    finally:
        journal.close()


def test_token_is_not_persisted_in_journal_or_logs(tmp_path, caplog):
    fake, client, journal = env(tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a"]}])
    journal_path = journal.path
    try:
        leak = httpx.Response(422, text=f"rejected; Authorization: Bearer {TOKEN}")
        fake.intercept("PUT", 10, lambda fake_, method, key, body: leak)
        plan = build_merge_plan(materials_map(client), {1: ["b"]})
        with caplog.at_level(logging.DEBUG):
            summary = apply_plan(client, journal, plan)
        assert summary["status"] == "aborted"
        item = journal.get_item(summary["run_id"], 1)
        assert item["status"] == "error"
        assert TOKEN not in (item["error"] or "")
        assert "[REDACTED]" in (item["error"] or "")
        journal.close()
        raw = journal_path.read_bytes()
        assert TOKEN.encode() not in raw
        assert TOKEN not in caplog.text
    finally:
        try:
            journal.close()
        except Exception:
            pass


def test_material_from_resource_roundtrip():
    resource = {
        "id": 5,
        "object": "study_material",
        "data_updated_at": "t",
        "data": {
            "subject_id": 42,
            "subject_type": "kanji",
            "meaning_synonyms": ["x"],
            "meaning_note": "mn",
            "reading_note": "rn",
            "hidden": False,
        },
    }
    m = material_from_resource(resource)
    assert (m.material_id, m.subject_id, m.synonyms, m.meaning_note, m.reading_note, m.subject_type) == (
        5, 42, ["x"], "mn", "rn", "kanji"
    )
    n = material_from_normalized(
        {"id": 5, "subject_id": 42, "meaning_synonyms": ["x"], "meaning_note": "mn", "reading_note": "rn", "hidden": False}
    )
    assert n.synonyms == ["x"] and n.material_id == 5


@pytest.mark.parametrize("status", [401, 403])
def test_apply_auth_error_aborts_without_touching_other_items(tmp_path, status):
    fake, client, journal = env(
        tmp_path,
        [
            {"id": 10, "subject_id": 1, "synonyms": ["a"]},
            {"id": 11, "subject_id": 2, "synonyms": ["b"]},
        ],
    )
    try:
        fake.intercept("PUT", 10, lambda fake_, method, key, body: httpx.Response(status, json={"error": "no"}))
        plan = build_merge_plan(materials_map(client), {1: ["x"], 2: ["y"]})
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "incomplete"
        assert summary["aborted"] is True
        assert fake.count("PUT") == 1
        assert fake.synonyms(1) == ["a"] and fake.synonyms(2) == ["b"]
        assert journal.get_item(summary["run_id"], 1)["status"] == "error"
        assert journal.get_item(summary["run_id"], 2)["status"] == "pending"
    finally:
        journal.close()


def test_wipe_estimate_for_5338_puts_is_about_1h51m():
    materials = [Material(material_id=i + 1, subject_id=i + 1, synonyms=["x"]) for i in range(5338)]
    plan = build_wipe_plan(materials, hidden_policy="wipe")
    assert plan["summary"]["writes"] == 5338
    assert plan["summary"]["estimated_human_at_48rpm"] == "1 ч 51 мин"
