"""Extra writer scenarios required by test-strategy.md §4.7 (409, verify mismatch, restore, errors)."""

from __future__ import annotations

import httpx

from conftest import FakeWaniKani, make_client, material_resource
from krabiki.journal import Journal
from krabiki.writer import (
    apply_plan,
    build_replace_plan,
    build_restore_plan,
    fetch_all_study_materials,
    material_from_normalized,
    verify_applied,
)


def env(tmp_path, materials, **kwargs):
    fake = FakeWaniKani(materials, **kwargs)
    client = make_client(fake.handler)
    journal = Journal(tmp_path / "journal" / "write.sqlite")
    return fake, client, journal


def materials_map(client):
    return {m.subject_id: m for m in fetch_all_study_materials(client)}


def test_409_reconciles_when_server_applied_target(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a"]}])
    try:
        plan = build_replace_plan(materials_map(client), {1: ["b"]})

        def intercept(fake_obj, method, mid, body):
            fake_obj.materials[mid]["data"]["meaning_synonyms"] = ["b"]
            return httpx.Response(409, json={"error": "conflict"})

        fake.intercept("PUT", 10, intercept)
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "completed"
        assert summary["counts"] == {"applied": 1}
        item = journal.get_item(summary["run_id"], 1)
        assert item["status"] == "applied"
        assert "409" in (item["error"] or "")
        assert fake.synonyms(1) == ["b"]
        assert fake.count("PUT") == 1
    finally:
        journal.close()


def test_409_conflict_when_target_not_reached(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a"]}])
    try:
        plan = build_replace_plan(materials_map(client), {1: ["b"]})
        fake.intercept(
            "PUT", 10, lambda fake_obj, method, mid, body: httpx.Response(409, json={"error": "conflict"})
        )
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "aborted"
        assert summary["counts"] == {"conflict": 1}
        item = journal.get_item(summary["run_id"], 1)
        assert item["status"] == "conflict" and item["http_status"] == 409
        assert fake.synonyms(1) == ["a"]
    finally:
        journal.close()


def test_verify_get_mismatch_marks_error(tmp_path):
    fake = FakeWaniKani([{"id": 10, "subject_id": 1, "synonyms": ["a"]}])
    state = {"after_put": False}

    def handler(request: httpx.Request) -> httpx.Response:
        if (
            request.method == "GET"
            and request.url.path == "/v2/study_materials/10"
            and state["after_put"]
        ):
            state["after_put"] = False
            return httpx.Response(
                200,
                json=material_resource(10, 1, ["не то"], updated="2026-12-30T00:00:05.000000Z"),
            )
        if request.method == "PUT":
            state["after_put"] = True
        return fake.handler(request)

    client = make_client(handler)
    journal = Journal(tmp_path / "journal" / "write.sqlite")
    try:
        plan = build_replace_plan(materials_map(client), {1: ["b"]})
        summary = apply_plan(client, journal, plan, verify_get=True)
        assert summary["status"] == "aborted"
        item = journal.get_item(summary["run_id"], 1)
        assert item["status"] == "error"
        assert "verify GET mismatch" in item["error"]
    finally:
        client.close()
        journal.close()


def test_restore_plan_missing_live_material_conflict():
    snapshot = {
        1: material_from_normalized(
            {"id": 10, "subject_id": 1, "meaning_synonyms": ["a"], "meaning_note": "", "reading_note": ""}
        ),
        2: material_from_normalized(
            {"id": 11, "subject_id": 2, "meaning_synonyms": ["b"], "meaning_note": "", "reading_note": ""}
        ),
        3: material_from_normalized(
            {"id": 12, "subject_id": 3, "meaning_synonyms": ["c"], "meaning_note": "", "reading_note": ""}
        ),
    }
    live = {
        1: material_from_normalized(
            {"id": 10, "subject_id": 1, "meaning_synonyms": ["a"], "meaning_note": "", "reading_note": ""}
        ),
        2: None,
        3: material_from_normalized(
            {"id": 12, "subject_id": 3, "meaning_synonyms": ["x"], "meaning_note": "", "reading_note": ""}
        ),
    }
    plan = build_restore_plan(snapshot, live, [1, 2, 3])
    by_id = {it["subject_id"]: it for it in plan["items"]}
    assert by_id[1]["op"] == "skip" and "already_restored" in by_id[1]["reasons"]
    assert by_id[2]["op"] == "conflict" and "missing_live_material" in by_id[2]["reasons"]
    assert by_id[3]["op"] == "update" and by_id[3]["target"] == ["c"]
    assert plan["summary"]["put"] == 1 and plan["summary"]["conflict"] == 1


def test_apply_404_continues_and_completed_with_errors(tmp_path):
    fake, client, journal = env(
        tmp_path,
        [
            {"id": 10, "subject_id": 1, "synonyms": ["a"]},
            {"id": 11, "subject_id": 2, "synonyms": ["a"]},
            {"id": 12, "subject_id": 3, "synonyms": ["a"]},
        ],
    )
    try:
        plan = build_replace_plan(materials_map(client), {1: ["b"], 2: ["b"], 3: ["b"]})
        fake.intercept(
            "PUT", 11, lambda fake_obj, method, mid, body: httpx.Response(404, json={"error": "missing"})
        )
        summary = apply_plan(client, journal, plan)
        assert summary["status"] == "completed_with_errors"
        assert summary["counts"] == {"applied": 2, "error": 1}
        assert journal.get_item(summary["run_id"], 2)["http_status"] == 404
        assert fake.synonyms(1) == ["b"] and fake.synonyms(3) == ["b"]
    finally:
        journal.close()


def test_verify_applied_detects_mismatch_and_ok(tmp_path):
    fake, client, journal = env(tmp_path, [{"id": 10, "subject_id": 1, "synonyms": ["a"]}])
    try:
        plan = build_replace_plan(materials_map(client), {1: ["b"]})
        summary = apply_plan(client, journal, plan)
        report = verify_applied(client, journal, summary["run_id"])
        assert report["ok"] is True and report["matched"] == 1
        fake.materials[10]["data"]["meaning_synonyms"] = ["c"]
        report2 = verify_applied(client, journal, summary["run_id"])
        assert report2["ok"] is False
        assert report2["mismatches"][0]["problems"] == ["meaning_synonyms differ from target"]
    finally:
        journal.close()


def test_plan_summary_has_eta_and_skip_reasons(tmp_path):
    fake, client, journal = env(
        tmp_path,
        [
            {"id": 10, "subject_id": 1, "synonyms": ["a"]},
            {"id": 11, "subject_id": 2, "synonyms": ["b"]},
        ],
    )
    try:
        materials = materials_map(client)
        meta = {
            1: {"level": 1, "hidden_at": None, "object": "vocabulary"},
            2: {"level": 1, "hidden_at": "2026-12-30T00:00:00Z", "object": "vocabulary"},
            3: {"level": 1, "hidden_at": None, "object": "vocabulary"},
        }
        plan = build_replace_plan(
            {k: v for k, v in materials.items()},
            {1: ["a"], 2: ["b"], 3: ["c"]},
            subject_meta=meta,
        )
        s = plan["summary"]
        assert s["skip_reasons"]["already_matches"] == 1
        assert s["skip_reasons"]["hidden_subject"] == 1
        assert s["put"] == 0 and s["post"] == 1
        assert "estimated_seconds_at_48rpm" in s and "estimated_human_at_48rpm" in s
    finally:
        journal.close()
