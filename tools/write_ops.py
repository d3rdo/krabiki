#!/usr/bin/env python3
"""Write operations for study materials: dry-run, apply, resume, rollback, restore, status.

Safety rules (Phase 3):
* ``dry-run``, ``verify``, ``status`` and ``plan-show`` are read-only / local.
* ``apply``, ``resume``, ``rollback`` and ``restore`` refuse to do anything
  without an explicit ``--execute`` flag.
* A local ``flock`` lock prevents parallel writers for one journal.
* The journal and dry-run plans live in ``journal/`` (git-ignored) and never
  contain the API token.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from krabiki.api import DEFAULT_WRITE_TOKEN_PATH, WaniKaniClient, load_write_token  # noqa: E402
from krabiki.journal import Journal, JournalLock, JournalLockError  # noqa: E402
from krabiki.writer import (  # noqa: E402
    apply_plan,
    build_merge_plan,
    build_replace_plan,
    build_wipe_plan,
    fetch_all_study_materials,
    hidden_subject_ids,
    load_answers,
    load_snapshot_materials,
    load_subject_meta,
    resume_run,
    restore_from_snapshot,
    rollback_run,
    verify_applied,
)

DEFAULT_JOURNAL = ROOT / "journal" / "write-journal.sqlite"
DEFAULT_DRY_RUN_DIR = ROOT / "journal" / "dry-runs"

_BEARER_RE = re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]+")
_ACCOUNT_KEYS = ("account_id", "previous_account_id")


def _redact(value: Any) -> Any:
    """Mirror ``krabiki.cli._redact``: never print account ids or Bearer secrets."""
    if isinstance(value, dict):
        return {
            key: (
                "[local]" if key in _ACCOUNT_KEYS and item is not None else _redact(item)
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact(item) for item in value]
    if isinstance(value, str):
        return _BEARER_RE.sub("Bearer [REDACTED]", value)
    return value


def _parse_ids(value: str | None) -> list[int] | None:
    if not value:
        return None
    return [int(x) for x in value.replace(" ", "").split(",") if x]


def _latest_regular_snapshot() -> Path | None:
    snaps = ROOT / "snapshots"
    if not snaps.exists():
        return None
    candidates = [
        p
        for p in snaps.iterdir()
        if p.is_dir() and not p.name.endswith("-prewipe") and (p / "subjects.normalized.jsonl").exists()
    ]
    candidates.sort(key=lambda p: p.name)
    return candidates[-1] if candidates else None


def _subject_meta(snapshot_dir: str | None) -> tuple[dict[int, dict[str, Any]], set[int]]:
    if not snapshot_dir:
        return {}, set()
    path = Path(snapshot_dir)
    if not path.is_absolute():
        path = ROOT / path
    if not (path / "subjects.normalized.jsonl").exists():
        return {}, set()
    meta = load_subject_meta(path)
    return meta, hidden_subject_ids(meta)


def _json_dump(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass


def _make_client(args: argparse.Namespace) -> WaniKaniClient:
    token = load_write_token(args.token_file.expanduser() if args.token_file else None)
    return WaniKaniClient(token)


def _print_json(payload: Any) -> None:
    print(json.dumps(_redact(payload), ensure_ascii=False, indent=2))


def _require_execute(args: argparse.Namespace) -> bool:
    if not getattr(args, "execute", False):
        print(
            "REFUSED: this command writes to the WaniKani account; pass --execute after the owner's explicit yes",
            file=sys.stderr,
        )
        return False
    return True


def _acquire_lock(journal_path: Path) -> JournalLock | None:
    lock = JournalLock(journal_path.parent / (journal_path.name + ".lock"))
    try:
        lock.acquire()
    except JournalLockError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return None
    return lock


# -- subcommands ------------------------------------------------------------------


def cmd_dry_run(args: argparse.Namespace) -> int:
    mode = args.mode
    snapshot_dir = Path(args.snapshot_dir) if args.snapshot_dir else _latest_regular_snapshot()
    if snapshot_dir is not None and not snapshot_dir.is_absolute():
        snapshot_dir = ROOT / snapshot_dir
    subject_meta, hidden_ids = _subject_meta(str(snapshot_dir) if snapshot_dir else None)
    subject_ids = _parse_ids(args.subject_ids)

    with _make_client(args) as client:
        materials = fetch_all_study_materials(client)
    materials_by_subject = {m.subject_id: m for m in materials}

    if mode == "wipe":
        plan = build_wipe_plan(
            materials,
            hidden_policy=args.hidden_policy or "skip",
            hidden_subject_ids=hidden_ids,
            subject_meta=subject_meta,
            include_subject_ids=subject_ids,
        )
    else:
        if not args.answers:
            print("ERROR: --answers is required for merge/replace", file=sys.stderr)
            return 2
        answers_path = Path(args.answers)
        if not answers_path.is_absolute():
            answers_path = ROOT / answers_path
        desired = load_answers(answers_path)
        if mode == "merge":
            plan = build_merge_plan(
                materials_by_subject,
                desired,
                subject_meta=subject_meta,
                hidden_subject_ids=hidden_ids,
                hidden_policy=args.hidden_policy or "skip",
                limit=args.limit,
                subject_ids=subject_ids,
            )
        else:
            plan = build_replace_plan(
                materials_by_subject,
                desired,
                subject_meta=subject_meta,
                hidden_subject_ids=hidden_ids,
                hidden_policy=args.hidden_policy or "skip",
                limit=args.limit,
                subject_ids=subject_ids,
            )

    plan["source"] = {
        "snapshot_dir": str(snapshot_dir) if snapshot_dir else None,
        "answers": str(args.answers) if getattr(args, "answers", None) else None,
    }
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = args.out or (DEFAULT_DRY_RUN_DIR / f"{mode}-{args.label + '-' if args.label else ''}{stamp}.json")
    out = Path(out)
    if not out.is_absolute():
        out = ROOT / out
    _json_dump(out, plan)
    print(f"plan written: {out}")
    _print_json(
        {
            "mode": plan["mode"],
            "generated_at": plan["generated_at"],
            "params": plan["params"],
            "summary": plan["summary"],
        }
    )
    if args.print_items:
        for it in plan["items"]:
            if it["op"] == "skip" and not args.all_items:
                continue
            print(
                f"  {it['subject_id']:>6} {str(it.get('characters') or ''):<6} "
                f"lvl={str(it.get('level')):<4} {it['op']:<7} "
                f"before={it['before']['meaning_synonyms']} target={it['target']} "
                f"reasons={it['reasons']}"
            )
    return 0


def cmd_apply(args: argparse.Namespace) -> int:
    if not _require_execute(args):
        return 2
    plan_path = Path(args.plan)
    if not plan_path.is_absolute():
        plan_path = ROOT / plan_path
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    journal_path = Path(args.journal).expanduser()
    lock = _acquire_lock(journal_path)
    if lock is None:
        return 3
    try:
        with Journal(journal_path) as journal, _make_client(args) as client:
            try:
                summary = apply_plan(
                    client,
                    journal,
                    plan,
                    verify_get=args.verify_get,
                    precheck=args.precheck,
                    dataset_version=args.dataset_version,
                )
            except ValueError as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                return 2
    finally:
        lock.release()
    _print_json(summary)
    return 0 if summary["status"] in ("completed",) else 1


def cmd_resume(args: argparse.Namespace) -> int:
    if not _require_execute(args):
        return 2
    journal_path = Path(args.journal).expanduser()
    lock = _acquire_lock(journal_path)
    if lock is None:
        return 3
    try:
        with Journal(journal_path) as journal, _make_client(args) as client:
            summary = resume_run(client, journal, args.run_id, verify_get=args.verify_get)
    finally:
        lock.release()
    _print_json(summary)
    return 0 if summary["status"] == "completed" else 1


def cmd_rollback(args: argparse.Namespace) -> int:
    if not _require_execute(args):
        return 2
    journal_path = Path(args.journal).expanduser()
    lock = _acquire_lock(journal_path)
    if lock is None:
        return 3
    try:
        with Journal(journal_path) as journal, _make_client(args) as client:
            summary = rollback_run(
                client, journal, args.run_id, partial=args.partial, verify_get=args.verify_get
            )
    finally:
        lock.release()
    _print_json(summary)
    return 0 if summary["status"] == "completed" else 1


def cmd_restore(args: argparse.Namespace) -> int:
    if not _require_execute(args):
        return 2
    if not args.snapshot_dir or not args.subject_ids:
        print("ERROR: --snapshot-dir and --subject-ids are required", file=sys.stderr)
        return 2
    snapshot_dir = Path(args.snapshot_dir)
    if not snapshot_dir.is_absolute():
        snapshot_dir = ROOT / snapshot_dir
    snapshot = load_snapshot_materials(snapshot_dir)
    subject_ids = _parse_ids(args.subject_ids)
    assert subject_ids is not None
    subject_meta, _ = _subject_meta(str(snapshot_dir))
    journal_path = Path(args.journal).expanduser()
    lock = _acquire_lock(journal_path)
    if lock is None:
        return 3
    try:
        with Journal(journal_path) as journal, _make_client(args) as client:
            summary = restore_from_snapshot(
                client, journal, snapshot, subject_ids,
                subject_meta=subject_meta, verify_get=args.verify_get,
            )
    finally:
        lock.release()
    _print_json(summary)
    return 0 if summary["status"] == "completed" else 1


def cmd_verify(args: argparse.Namespace) -> int:
    journal_path = Path(args.journal).expanduser()
    with Journal(journal_path) as journal, _make_client(args) as client:
        report = verify_applied(client, journal, args.run_id)
    _print_json(report)
    return 0 if report["ok"] else 1


def cmd_status(args: argparse.Namespace) -> int:
    journal_path = Path(args.journal).expanduser()
    with Journal(journal_path) as journal:
        if args.run_id:
            run = journal.get_run(args.run_id)
            if run is None:
                print(f"run not found: {args.run_id}", file=sys.stderr)
                return 1
            items = journal.list_items(args.run_id)
            counts: dict[str, int] = {}
            for it in items:
                counts[it["status"]] = counts.get(it["status"], 0) + 1
            payload = {"run": run, "statuses": counts}
            if args.items:
                payload["items"] = [
                    {
                        "subject_id": it["subject_id"],
                        "material_id": it["material_id"],
                        "op": it["op"],
                        "status": it["status"],
                        "before": (it["before"] or {}).get("meaning_synonyms"),
                        "target": it["target"],
                        "after": (it["after"] or {}).get("meaning_synonyms"),
                        "error": it["error"],
                        "attempts": it["attempts"],
                    }
                    for it in items
                ]
            _print_json(payload)
        else:
            runs = journal.list_runs()
            _print_json(
                [
                    {
                        "run_id": r["run_id"],
                        "mode": r["mode"],
                        "status": r["status"],
                        "created_at": r["created_at"],
                        "finished_at": r["finished_at"],
                        "summary": r["summary"],
                    }
                    for r in runs
                ]
            )
    return 0


def cmd_plan_show(args: argparse.Namespace) -> int:
    path = Path(args.plan)
    if not path.is_absolute():
        path = ROOT / path
    plan = json.loads(path.read_text(encoding="utf-8"))
    payload: dict[str, Any] = {
        "mode": plan["mode"],
        "generated_at": plan["generated_at"],
        "params": plan.get("params"),
        "summary": plan.get("summary"),
    }
    if args.items:
        payload["items"] = plan.get("items")
    _print_json(payload)
    return 0


# -- CLI --------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    def add_common(p: argparse.ArgumentParser, *, journal: bool = False) -> None:
        p.add_argument("--token-file", type=Path, default=DEFAULT_WRITE_TOKEN_PATH)
        if journal:
            p.add_argument("--journal", type=Path, default=DEFAULT_JOURNAL)

    p = sub.add_parser("dry-run", help="read-only: build a merge/replace/wipe plan and save it as JSON")
    p.add_argument("--mode", choices=["merge", "replace", "wipe"], required=True)
    p.add_argument("--answers", help="JSONL/JSON with subject_id + answer_ru")
    p.add_argument("--subject-ids", help="comma-separated subject ids to restrict the plan")
    p.add_argument("--limit", type=int, default=None, help="synonym ceiling per material (e.g. 8)")
    p.add_argument("--hidden-policy", choices=["skip", "include", "wipe"], default=None)
    p.add_argument("--snapshot-dir", default=None, help="snapshot for subject meta (default: latest regular)")
    p.add_argument("--out", default=None)
    p.add_argument("--label", default="")
    p.add_argument("--print-items", action="store_true")
    p.add_argument("--all-items", action="store_true", help="with --print-items also show skipped items")
    add_common(p)
    p.set_defaults(func=cmd_dry_run)

    p = sub.add_parser("apply", help="apply a saved dry-run plan (requires --execute)")
    p.add_argument("--plan", required=True)
    p.add_argument("--execute", action="store_true")
    p.add_argument("--verify-get", action="store_true", help="GET each material after write")
    p.add_argument("--precheck", action="store_true", help="fresh GET before each write; conflict on change")
    p.add_argument("--dataset-version", default=None)
    add_common(p, journal=True)
    p.set_defaults(func=cmd_apply)

    p = sub.add_parser("resume", help="reconcile pending items of a run (requires --execute)")
    p.add_argument("--run-id", required=True)
    p.add_argument("--execute", action="store_true")
    p.add_argument("--verify-get", action="store_true")
    add_common(p, journal=True)
    p.set_defaults(func=cmd_resume)

    p = sub.add_parser("rollback", help="roll back an applied run (requires --execute)")
    p.add_argument("--run-id", required=True)
    p.add_argument("--execute", action="store_true")
    p.add_argument("--partial", action="store_true", help="remove only project-added values from changed live arrays")
    p.add_argument("--verify-get", action="store_true")
    add_common(p, journal=True)
    p.set_defaults(func=cmd_rollback)

    p = sub.add_parser("restore", help="restore subjects to a pre-write snapshot (requires --execute)")
    p.add_argument("--snapshot-dir", required=True)
    p.add_argument("--subject-ids", required=True)
    p.add_argument("--execute", action="store_true")
    p.add_argument("--verify-get", action="store_true")
    add_common(p, journal=True)
    p.set_defaults(func=cmd_restore)

    p = sub.add_parser("verify", help="read-only: fresh GET for every applied item of a run")
    p.add_argument("--run-id", required=True)
    add_common(p, journal=True)
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("status", help="local only: list runs or inspect one run")
    p.add_argument("--run-id", default=None)
    p.add_argument("--items", action="store_true")
    add_common(p, journal=True)
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("plan-show", help="local only: show a saved plan summary")
    p.add_argument("--plan", required=True)
    p.add_argument("--items", action="store_true")
    p.set_defaults(func=cmd_plan_show)

    return parser


def main(argv: Iterable[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
