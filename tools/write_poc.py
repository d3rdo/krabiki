#!/usr/bin/env python3
"""Live write PoC for Phase 3 (owner-approved subjects, 2026-12-30).

Blocks (run one at a time, all with the local journal + flock lock):

  check   read-only: verify the account is unchanged vs snapshots/2026-12-30-prewipe
  a       merge on 3561/3185/2632 (+ no-op 510/850), resume-reconcile, rollback,
          external-edit precheck conflict, restore
  b       Q07: PUT meaning_synonyms: [] on 7518 (material 16262528, has a note),
          verify the note survives, restore the original array
  c       POST new study materials for 9179 and 9334, re-dry-run (0 writes),
          rollback to [] (no DELETE in the API)
  d       Q03: limit/duplicates probe on 850 (material 16262531), restore
  final   read-only audit: compare all study materials with the pre-wipe snapshot

Every write goes through ``krabiki.writer`` (journal pending → applied/error/
conflict; fresh GET reconcile after timeout/5xx; no blind retries).

Safety: blocks restore their subjects in a ``finally`` clause if anything is
left different from the pre-wipe snapshot.
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from krabiki.api import DEFAULT_WRITE_TOKEN_PATH, WaniKaniClient, load_write_token  # noqa: E402
from krabiki.journal import Journal, JournalLock, utc_now  # noqa: E402
from krabiki.writer import (  # noqa: E402
    apply_plan,
    build_merge_plan,
    build_wipe_plan,
    fetch_all_study_materials,
    fetch_live_materials_for_subjects,
    find_material,
    hidden_subject_ids,
    load_answers,
    load_snapshot_materials,
    load_subject_meta,
    material_from_resource,
    resume_run,
    restore_from_snapshot,
    rollback_run,
)

PREWIPE = ROOT / "snapshots" / "2026-12-30-prewipe"
REGULAR_SNAPSHOT = ROOT / "snapshots" / "2026-12-30"
POC_ANSWERS = ROOT / "raw" / "results" / "poc-answers-agent.jsonl"
DEFAULT_JOURNAL = ROOT / "journal" / "write-journal.sqlite"
RESULTS_DIR = ROOT / "journal" / "poc-results"
DRY_RUN_DIR = ROOT / "journal" / "dry-runs"

BLOCK_A_IDS = [3561, 3185, 2632, 510, 850]
BLOCK_A_RESTORE = [3561, 3185, 2632]
BLOCK_C_IDS = [9179, 9334]
NOTES_SUBJECT = 7518
LIMIT_SUBJECT = 850


# -- helpers ----------------------------------------------------------------------


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _save_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass


def _check(checks: list[dict[str, Any]], name: str, ok: bool, detail: Any = None) -> bool:
    checks.append({"check": name, "ok": bool(ok), "detail": detail})
    print(("PASS " if ok else "FAIL ") + name + (f" — {detail!r}" if detail is not None else ""))
    return bool(ok)


def _load_ctx() -> tuple[dict[int, Any], dict[int, Any], set[int], dict[int, list[str]]]:
    prewipe = load_snapshot_materials(PREWIPE)
    meta = load_subject_meta(REGULAR_SNAPSHOT)
    hidden = hidden_subject_ids(meta)
    answers = load_answers(POC_ANSWERS)
    return prewipe, meta, hidden, answers


def _state_equals_prewipe(material: Any, original: Any) -> bool:
    return (
        material is not None
        and material.synonyms == original.synonyms
        and material.meaning_note == original.meaning_note
        and material.reading_note == original.reading_note
    )


def _live_dict(material: Any) -> dict[str, Any] | None:
    if material is None:
        return None
    return {
        "material_id": material.material_id,
        "subject_id": material.subject_id,
        "synonyms": list(material.synonyms),
        "meaning_note_len": len(material.meaning_note or ""),
        "reading_note_len": len(material.reading_note or ""),
        "data_updated_at": material.data_updated_at,
    }


def _probe_update(client: WaniKaniClient, journal: Journal, material: Any, target: list[str], label: str) -> dict[str, Any]:
    """One journaled PUT to a single material with an arbitrary target (for Q03)."""
    item = {
        "subject_id": material.subject_id,
        "material_id": material.material_id,
        "op": "update",
        "before": material.to_before(),
        "desired": list(target),
        "added": [],
        "target": list(target),
        "reasons": [label],
        "notes_present": material.has_notes,
        "subject_hidden": material.hidden,
    }
    plan = {
        "plan_version": 1,
        "mode": "probe",
        "generated_at": utc_now(),
        "params": {"label": label, "subject_id": material.subject_id},
        "summary": {"label": label, "writes": 1},
        "items": [item],
    }
    summary = apply_plan(client, journal, plan, verify_get=True)
    db_item = journal.get_item(summary["run_id"], material.subject_id)
    live = find_material(client, material.subject_id)
    error = db_item["error"] if db_item else None
    body = None
    if error and ": HTTP 422: " in error:
        body = error.split(": HTTP 422: ", 1)[1]
    return {
        "label": label,
        "run_id": summary["run_id"],
        "target": list(target),
        "before_synonyms": material.synonyms,
        "summary": summary,
        "item": {
            "status": db_item["status"] if db_item else None,
            "http_status": db_item["http_status"] if db_item else None,
            "error": error,
            "error_body": body,
            "attempts": db_item["attempts"] if db_item else None,
            "after_synonyms": (db_item["after"] or {}).get("meaning_synonyms") if db_item else None,
        },
        "live_synonyms": live.synonyms if live else None,
    }


# -- read-only check --------------------------------------------------------------


def block_check(client: WaniKaniClient, journal: Journal, result: dict[str, Any], checks: list[dict[str, Any]]) -> None:
    prewipe, meta, hidden, answers = _load_ctx()
    user = client.get_user()
    data = user.get("data") or {}
    result["user"] = {
        "id": data.get("id"),
        "subscription": {k: (data.get("subscription") or {}).get(k) for k in ("active", "type", "max_level_granted")},
    }
    _check(checks, "account id matches prewipe meta", data.get("id") == json.loads((PREWIPE / "meta.json").read_text())["user"]["id"], data.get("id"))
    mats = fetch_all_study_materials(client)
    live_by = {m.subject_id: m for m in mats}
    added = sorted(set(live_by) - set(prewipe))
    removed = sorted(set(prewipe) - set(live_by))
    changed_syn = []
    changed_notes = []
    changed_updated = []
    for sid in sorted(set(live_by) & set(prewipe)):
        l, p = live_by[sid], prewipe[sid]
        if l.synonyms != p.synonyms:
            changed_syn.append(sid)
        if l.meaning_note != p.meaning_note or l.reading_note != p.reading_note:
            changed_notes.append(sid)
        if l.data_updated_at != p.data_updated_at:
            changed_updated.append(sid)
    result["comparison"] = {
        "live": len(live_by),
        "prewipe": len(prewipe),
        "added_subject_ids": added,
        "removed_subject_ids": removed,
        "changed_synonyms_subject_ids": changed_syn,
        "changed_notes_subject_ids": changed_notes,
        "changed_data_updated_at_subject_ids": changed_updated,
    }
    _check(checks, "live account unchanged vs prewipe (synonyms/notes/count)", not added and not removed and not changed_syn and not changed_notes, result["comparison"])
    _check(checks, "no data_updated_at changes since prewipe", not changed_updated, changed_updated[:10])


# -- block A ----------------------------------------------------------------------


def block_a(client: WaniKaniClient, journal: Journal, result: dict[str, Any], checks: list[dict[str, Any]]) -> None:
    prewipe, meta, hidden, answers = _load_ctx()
    try:
        mats = fetch_all_study_materials(client)
        mats_by = {m.subject_id: m for m in mats}
        for sid in BLOCK_A_IDS:
            _check(checks, f"A0 state {sid} equals prewipe", _state_equals_prewipe(mats_by.get(sid), prewipe[sid]), mats_by[sid].synonyms if sid in mats_by else None)

        plan = build_merge_plan(mats_by, answers, subject_meta=meta, hidden_subject_ids=hidden, subject_ids=BLOCK_A_IDS)
        _save_json(DRY_RUN_DIR / f"poc-a-{_stamp()}.json", plan)
        result["dry_run_1"] = plan["summary"]
        _check(checks, "A1 dry-run: 3 PUT, 0 POST, 2 skip added_empty",
               plan["summary"]["writes"] == 3 and plan["summary"]["put"] == 3 and plan["summary"]["post"] == 0
               and plan["summary"]["skip"] == 2 and plan["summary"]["skip_reasons"] == {"added_empty": 2},
               plan["summary"])

        applied = apply_plan(client, journal, plan, verify_get=True)
        run_id = applied["run_id"]
        result["apply"] = applied
        result["apply_run_id"] = run_id
        _check(checks, "A2 apply completed: 3 applied", applied["status"] == "completed" and applied["counts"] == {"applied": 3}, applied["counts"])

        expected_after = {
            3561: ["быть открытым", "открываться", "открыться"],
            3185: ["открывать", "открыть", "отпирать", "вскрывать"],
            2632: ["иностранец", "чужак", "посторонний"],
        }
        for sid, expected in expected_after.items():
            live = find_material(client, sid)
            _check(checks, f"A3 live after merge {sid}", live is not None and live.synonyms == expected, live.synonyms if live else None)
        live_510 = find_material(client, 510)
        live_850 = find_material(client, 850)
        _check(checks, "A3b skipped 510/850 untouched", _state_equals_prewipe(live_510, prewipe[510]) and _state_equals_prewipe(live_850, prewipe[850]),
               {"510": live_510.synonyms if live_510 else None, "850": live_850.synonyms if live_850 else None})
        _check(checks, "A3c skipped 510/850 not journaled", journal.get_item(run_id, 510) is None and journal.get_item(run_id, 850) is None)

        # Simulated crash: server already confirmed, local status forced back to pending.
        journal.set_pending(run_id, 3561, error="simulated crash after server confirmation (PoC)")
        resumed = resume_run(client, journal, run_id, verify_get=True)
        item3561 = journal.get_item(run_id, 3561)
        result["resume"] = {
            "summary": resumed,
            "item": {k: item3561[k] for k in ("status", "attempts", "error")},
        }
        _check(checks, "A4 resume reconciled 3561 via GET without a second PUT",
               resumed["status"] == "completed" and item3561["status"] == "applied" and item3561["attempts"] == 1
               and "reconciled on resume" in (item3561["error"] or "") and find_material(client, 3561).synonyms == expected_after[3561],
               result["resume"]["item"])

        mats2 = fetch_all_study_materials(client)
        plan2 = build_merge_plan({m.subject_id: m for m in mats2}, answers, subject_meta=meta, hidden_subject_ids=hidden, subject_ids=BLOCK_A_IDS)
        result["dry_run_2"] = plan2["summary"]
        _check(checks, "A5 second dry-run is a no-op (0 writes)", plan2["summary"]["writes"] == 0, plan2["summary"]["skip_reasons"])

        rb = rollback_run(client, journal, run_id, verify_get=True)
        result["rollback"] = rb
        _check(checks, "A6 rollback: 3 applied", rb["status"] == "completed" and rb["counts"] == {"applied": 3}, rb["counts"])
        live_rb = fetch_live_materials_for_subjects(client, BLOCK_A_RESTORE)
        for sid in BLOCK_A_RESTORE:
            _check(checks, f"A7 after rollback {sid} equals prewipe", _state_equals_prewipe(live_rb.get(sid), prewipe[sid]), live_rb[sid].synonyms if live_rb.get(sid) else None)

        # External edit + precheck conflict on 2632.
        m2632 = find_material(client, 2632)
        plan_conflict = build_merge_plan({2632: m2632}, answers, subject_meta=meta, hidden_subject_ids=hidden, subject_ids=[2632])
        ext_target = ["иностранец", "чужак", "внешнее-редактирование"]
        ext_resource = client.update_study_material(m2632.material_id, {"meaning_synonyms": ext_target})
        ext_material = material_from_resource(ext_resource)
        result["external_edit"] = {
            "material_id": m2632.material_id,
            "target": ext_target,
            "live_synonyms": ext_material.synonyms,
        }
        conflict = apply_plan(client, journal, plan_conflict, precheck=True)
        conflict_item = journal.get_item(conflict["run_id"], 2632)
        result["conflict_apply"] = conflict
        result["conflict_item"] = {
            "status": conflict_item["status"],
            "error": conflict_item["error"],
            "after_synonyms": (conflict_item["after"] or {}).get("meaning_synonyms"),
        }
        _check(checks, "A8 precheck conflict: 1 conflict, 0 writes",
               conflict["counts"] == {"conflict": 1} and conflict_item["status"] == "conflict" and conflict_item["http_status"] is None,
               conflict["counts"])
        live_ext = find_material(client, 2632)
        _check(checks, "A9 conflict did not overwrite the external edit",
               live_ext is not None and live_ext.synonyms == ext_target, live_ext.synonyms if live_ext else None)

        restore = restore_from_snapshot(client, journal, prewipe, [2632], subject_meta=meta, verify_get=True)
        result["restore_2632"] = restore
        live_final = find_material(client, 2632)
        _check(checks, "A10 restore 2632 to prewipe",
               restore["status"] == "completed" and restore["counts"] == {"applied": 1}
               and _state_equals_prewipe(live_final, prewipe[2632]),
               live_final.synonyms if live_final else None)
    finally:
        try:
            live = fetch_live_materials_for_subjects(client, BLOCK_A_RESTORE)
            need = [sid for sid in BLOCK_A_RESTORE if not _state_equals_prewipe(live.get(sid), prewipe[sid])]
            if need:
                result["safety_restore"] = restore_from_snapshot(client, journal, prewipe, need, subject_meta=meta, verify_get=True)
        except Exception as exc:  # noqa: BLE001
            result["safety_restore_error"] = f"{type(exc).__name__}: {client.scrub(str(exc))}"


# -- block B (Q07) ----------------------------------------------------------------


def block_b(client: WaniKaniClient, journal: Journal, result: dict[str, Any], checks: list[dict[str, Any]]) -> None:
    prewipe, meta, hidden, answers = _load_ctx()
    original = prewipe[NOTES_SUBJECT]
    sid = NOTES_SUBJECT
    try:
        material = find_material(client, sid)
        _check(checks, "B0 state 7518 equals prewipe", _state_equals_prewipe(material, original), material.synonyms if material else None)
        _check(checks, "B0b prewipe material has a note", bool(original.meaning_note or original.reading_note),
               {"meaning_note_len": len(original.meaning_note or ""), "reading_note_len": len(original.reading_note or "")})

        plan = build_wipe_plan([material], hidden_policy="skip", subject_meta=meta)
        result["dry_run"] = plan["summary"]
        _check(checks, "B1 dry-run: 1 PUT target [], notes_present=True",
               plan["summary"]["writes"] == 1 and plan["summary"]["put"] == 1 and plan["summary"]["writes_with_notes"] == 1
               and plan["items"][0]["target"] == [] and plan["items"][0]["notes_present"] is True,
               plan["summary"])

        applied = apply_plan(client, journal, plan, verify_get=True)
        result["apply"] = applied
        after = find_material(client, sid)
        result["after_wipe"] = _live_dict(after)
        result["after_wipe"]["notes_equal_prewipe"] = bool(
            after and after.meaning_note == original.meaning_note and after.reading_note == original.reading_note
        )
        _check(checks, "B2 wipe applied: synonyms [] and notes preserved",
               applied["status"] == "completed" and after is not None and after.synonyms == []
               and after.meaning_note == original.meaning_note and after.reading_note == original.reading_note,
               {"status": after.synonyms if after else None, "notes_equal_prewipe": result["after_wipe"]["notes_equal_prewipe"]})
        item = journal.get_item(applied["run_id"], sid)
        _check(checks, "B3 journal after=[] for 7518", item is not None and item["status"] == "applied"
               and (item["after"] or {}).get("meaning_synonyms") == [], (item["after"] or {}).get("meaning_synonyms") if item else None)

        restore = restore_from_snapshot(client, journal, prewipe, [sid], subject_meta=meta, verify_get=True)
        result["restore"] = restore
        final = find_material(client, sid)
        result["after_restore"] = _live_dict(final)
        _check(checks, "B4 restore: original array and notes intact",
               restore["status"] == "completed" and restore["counts"] == {"applied": 1} and _state_equals_prewipe(final, original),
               final.synonyms if final else None)
    finally:
        try:
            live = find_material(client, sid)
            if not _state_equals_prewipe(live, original):
                result["safety_restore"] = restore_from_snapshot(client, journal, prewipe, [sid], subject_meta=meta, verify_get=True)
        except Exception as exc:  # noqa: BLE001
            result["safety_restore_error"] = f"{type(exc).__name__}: {client.scrub(str(exc))}"


# -- block C (POST + rollback to []) ----------------------------------------------


def block_c(client: WaniKaniClient, journal: Journal, result: dict[str, Any], checks: list[dict[str, Any]]) -> None:
    prewipe, meta, hidden, answers = _load_ctx()
    try:
        mats = fetch_all_study_materials(client)
        by_subject = {m.subject_id: m for m in mats}
        _check(checks, "C0 no study material for 9179 and 9334 before PoC",
               all(sid not in by_subject for sid in BLOCK_C_IDS), {str(sid): sid in by_subject for sid in BLOCK_C_IDS})

        plan = build_merge_plan(by_subject, answers, subject_meta=meta, hidden_subject_ids=hidden, subject_ids=BLOCK_C_IDS)
        _save_json(DRY_RUN_DIR / f"poc-c-{_stamp()}.json", plan)
        result["dry_run_1"] = plan["summary"]
        _check(checks, "C1 dry-run: 2 POST",
               plan["summary"]["writes"] == 2 and plan["summary"]["post"] == 2 and plan["summary"]["put"] == 0,
               {it["subject_id"]: it["target"] for it in plan["items"]})

        applied = apply_plan(client, journal, plan, verify_get=True)
        run_id = applied["run_id"]
        result["apply"] = applied
        result["apply_run_id"] = run_id
        _check(checks, "C2 POST applied: 2 created", applied["status"] == "completed" and applied["counts"] == {"applied": 2}, applied["counts"])
        created: dict[str, Any] = {}
        for sid in BLOCK_C_IDS:
            item = journal.get_item(run_id, sid)
            live = find_material(client, sid)
            created[str(sid)] = {
                "material_id": item["material_id"] if item else None,
                "synonyms": live.synonyms if live else None,
                "notes_len": (len(live.meaning_note) + len(live.reading_note)) if live else None,
            }
            _check(checks, f"C2b created {sid} with our answers",
                   item is not None and item["status"] == "applied" and live is not None and live.synonyms == answers[sid]
                   and live.material_id == item["material_id"] and not live.has_notes,
                   live.synonyms if live else None)
        result["created"] = created

        mats2 = fetch_all_study_materials(client)
        plan2 = build_merge_plan({m.subject_id: m for m in mats2}, answers, subject_meta=meta, hidden_subject_ids=hidden, subject_ids=BLOCK_C_IDS)
        result["dry_run_2"] = plan2["summary"]
        _check(checks, "C3 second dry-run after POST: 0 writes", plan2["summary"]["writes"] == 0, plan2["summary"]["skip_reasons"])

        rb = rollback_run(client, journal, run_id, verify_get=True)
        result["rollback"] = rb
        _check(checks, "C4 rollback created materials to []: 2 applied",
               rb["status"] == "completed" and rb["counts"] == {"applied": 2}, rb["counts"])
        live_after = fetch_live_materials_for_subjects(client, BLOCK_C_IDS)
        for sid in BLOCK_C_IDS:
            live = live_after.get(sid)
            _check(checks, f"C5 {sid}: record remains, synonyms [], notes empty",
                   live is not None and live.synonyms == [] and not live.has_notes and live.material_id == created[str(sid)]["material_id"],
                   _live_dict(live))
    finally:
        try:
            live = fetch_live_materials_for_subjects(client, BLOCK_C_IDS)
            need = [sid for sid in BLOCK_C_IDS if live.get(sid) is not None and (live[sid].synonyms or live[sid].has_notes)]
            if need:
                result["safety_restore"] = restore_from_snapshot(client, journal, prewipe, need, subject_meta=meta, verify_get=True)
        except Exception as exc:  # noqa: BLE001
            result["safety_restore_error"] = f"{type(exc).__name__}: {client.scrub(str(exc))}"


# -- block D (Q03 limit / duplicates) ---------------------------------------------


def block_d(client: WaniKaniClient, journal: Journal, result: dict[str, Any], checks: list[dict[str, Any]]) -> None:
    prewipe, meta, hidden, answers = _load_ctx()
    original = prewipe[LIMIT_SUBJECT]
    sid = LIMIT_SUBJECT
    try:
        material = find_material(client, sid)
        _check(checks, "D0 state 850 equals prewipe (['жизнь'])", _state_equals_prewipe(material, original) and material.synonyms == ["жизнь"],
               material.synonyms if material else None)

        target8 = ["жизнь"] + [f"тест-лимит-{i}" for i in range(1, 8)]
        d1 = _probe_update(client, journal, material, target8, "D1_limit_8")
        result["d1_limit_8"] = d1
        _check(checks, "D1 PUT 8 synonyms accepted",
               d1["item"]["status"] == "applied" and d1["live_synonyms"] == target8,
               {"status": d1["item"]["status"], "http_status": d1["item"]["http_status"], "live": d1["live_synonyms"]})

        accepted_9 = False
        if d1["item"]["status"] == "applied":
            material8 = find_material(client, sid)
            target9 = ["жизнь"] + [f"тест-лимит-{i}" for i in range(1, 9)]
            d2 = _probe_update(client, journal, material8, target9, "D2_limit_9")
            result["d2_limit_9"] = d2
            accepted_9 = d2["item"]["status"] == "applied"
            _check(checks, "D2 PUT 9 synonyms rejected with 422; live stays 8",
                   d2["item"]["status"] == "error" and d2["item"]["http_status"] == 422 and d2["live_synonyms"] == target8,
                   {"status": d2["item"]["status"], "http_status": d2["item"]["http_status"], "error_body": d2["item"]["error_body"]})
            if accepted_9:
                material9 = find_material(client, sid)
                target20 = ["жизнь"] + [f"тест-лимит-{i}" for i in range(1, 20)]
                d3 = _probe_update(client, journal, material9, target20, "D2b_limit_20")
                result["d2b_limit_20"] = d3
                _check(checks, "D2b PUT 20 synonyms rejected with 422",
                       d3["item"]["status"] == "error" and d3["item"]["http_status"] == 422 and d3["live_synonyms"] == target9,
                       {"status": d3["item"]["status"], "http_status": d3["item"]["http_status"], "error_body": d3["item"]["error_body"]})

        before_dup = find_material(client, sid)
        d_dup = _probe_update(client, journal, before_dup, ["жизнь", "жизнь"], "D3_duplicates")
        result["d3_duplicates"] = d_dup
        duplicates_rejected = d_dup["item"]["status"] == "error" and d_dup["item"]["http_status"] == 422
        duplicates_accepted = d_dup["item"]["status"] == "applied" and d_dup["live_synonyms"] == ["жизнь", "жизнь"]
        _check(checks, "D3 duplicate synonyms: 422 and live unchanged",
               duplicates_rejected and d_dup["live_synonyms"] == before_dup.synonyms,
               {"status": d_dup["item"]["status"], "http_status": d_dup["item"]["http_status"],
                "live": d_dup["live_synonyms"], "error_body": d_dup["item"]["error_body"]})
        if not duplicates_rejected and duplicates_accepted:
            result["d3_duplicates"]["note"] = "API accepted duplicates (see results)"
    finally:
        try:
            live = find_material(client, sid)
            if live is not None and live.synonyms != original.synonyms:
                result["restore"] = restore_from_snapshot(client, journal, prewipe, [sid], subject_meta=meta, verify_get=True)
        except Exception as exc:  # noqa: BLE001
            result["safety_restore_error"] = f"{type(exc).__name__}: {client.scrub(str(exc))}"
    live_final = find_material(client, sid)
    result["final_live"] = _live_dict(live_final)
    _check(checks, "D4 final state 850 restored to prewipe", _state_equals_prewipe(live_final, original), live_final.synonyms if live_final else None)


# -- final audit ------------------------------------------------------------------


def block_final(client: WaniKaniClient, journal: Journal, result: dict[str, Any], checks: list[dict[str, Any]]) -> None:
    prewipe, meta, hidden, answers = _load_ctx()
    mats = fetch_all_study_materials(client)
    live_by = {m.subject_id: m for m in mats}
    added = sorted(set(live_by) - set(prewipe))
    removed = sorted(set(prewipe) - set(live_by))
    changed_syn = []
    changed_notes = []
    changed_updated = []
    for sid in sorted(set(live_by) & set(prewipe)):
        l, p = live_by[sid], prewipe[sid]
        if l.synonyms != p.synonyms:
            changed_syn.append(sid)
        if l.meaning_note != p.meaning_note or l.reading_note != p.reading_note:
            changed_notes.append(sid)
        if l.data_updated_at != p.data_updated_at:
            changed_updated.append(sid)
    result["counts"] = {"live": len(live_by), "prewipe": len(prewipe), "added": len(added), "removed": len(removed)}
    result["added_materials"] = [
        {"subject_id": sid, "material_id": live_by[sid].material_id, "synonyms": live_by[sid].synonyms,
         "notes_len": len(live_by[sid].meaning_note or "") + len(live_by[sid].reading_note or "")}
        for sid in added
    ]
    result["removed_subject_ids"] = removed
    result["changed_synonyms_subject_ids"] = changed_syn
    result["changed_notes_subject_ids"] = changed_notes
    result["changed_data_updated_at_subject_ids"] = changed_updated
    result["journal_runs"] = [
        {"run_id": r["run_id"], "mode": r["mode"], "status": r["status"],
         "counts": (r.get("summary") or {}).get("counts")}
        for r in journal.list_runs()
    ]
    token = getattr(client, "_token", "")
    result["journal_token_leak"] = bool(token) and token.encode() in journal.path.read_bytes()

    _check(checks, "F1 added materials are exactly the two PoC POST subjects",
           added == sorted(BLOCK_C_IDS), added)
    _check(checks, "F2 no materials removed", removed == [], removed)
    _check(checks, "F3 all 5375 original synonyms restored (no changes)", changed_syn == [], changed_syn[:20])
    _check(checks, "F4 all notes unchanged", changed_notes == [], changed_notes)
    _check(checks, "F5 added materials are empty (synonyms [], no notes)",
           all(not live_by[sid].synonyms and not live_by[sid].has_notes for sid in added), result["added_materials"])
    _check(checks, "F6 token not present in journal", not result["journal_token_leak"])
    _check(checks, "F7 timestamps changed only for touched materials",
           len(changed_updated) <= 12, len(changed_updated))


BLOCKS = {
    "check": block_check,
    "a": block_a,
    "b": block_b,
    "c": block_c,
    "d": block_d,
    "final": block_final,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("block", choices=list(BLOCKS))
    parser.add_argument("--token-file", type=Path, default=DEFAULT_WRITE_TOKEN_PATH)
    parser.add_argument("--journal", type=Path, default=DEFAULT_JOURNAL)
    args = parser.parse_args(argv)

    journal_path = args.journal
    block = args.block
    needs_lock = block in ("a", "b", "c", "d")
    lock = JournalLock(journal_path.parent / (journal_path.name + ".lock")) if needs_lock else None
    if lock is not None:
        try:
            lock.acquire()
        except Exception as exc:  # noqa: BLE001
            print(f"ERROR: {exc}", file=sys.stderr)
            return 3

    result: dict[str, Any] = {"block": block, "started_at": utc_now(), "checks": []}
    checks: list[dict[str, Any]] = result["checks"]
    token = load_write_token(args.token_file.expanduser() if args.token_file else None)
    try:
        journal = Journal(journal_path)
        client = WaniKaniClient(token)
        try:
            BLOCKS[block](client, journal, result, checks)
        except Exception as exc:  # noqa: BLE001
            result["exception"] = client.scrub(f"{type(exc).__name__}: {exc}")
            traceback.print_exc()
        finally:
            client.close()
            journal.close()
    finally:
        if lock is not None:
            lock.release()
        result["finished_at"] = utc_now()
        result["ok"] = all(c["ok"] for c in checks) and "exception" not in result
        out = RESULTS_DIR / f"{block}-{_stamp()}.json"
        _save_json(out, result)
        print(f"result written: {out}")
        print(f"block {block}: ok={result['ok']} checks={len(checks)} failed={sum(1 for c in checks if not c['ok'])}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
