"""End-user CLI ``krabiki``: safe, journaled import of the Russian synonym dataset.

Commands: ``dry-run``, ``apply``, ``resume``, ``rollback``, ``restore``,
``verify``, ``status``.  Any write command refuses to run without ``--execute``
(exit code 2); a busy journal lock returns exit code 3; all other failures
return 1.  Tokens come from a chmod-600 file or a masked prompt and are never
printed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterable

from . import dataset as dataset_mod
from .api import WaniKaniClient, WaniKaniError
from .importer import (
    SubscriptionError,
    TokenInputError,
    apply_import_plan,
    build_import_plan,
    check_account_subscription,
    make_progress_callback,
    parse_levels,
    parse_subject_ids,
    resolve_token,
    verify_run_collection,
    write_plan,
)
from .journal import Journal, JournalLock, JournalLockError
from .writer import (
    load_snapshot_materials,
    load_subject_meta,
    restore_from_snapshot,
    rollback_run,
    resume_run,
    validate_plan,
)

DEFAULT_JOURNAL = Path("journal") / "write-journal.sqlite"
DEFAULT_DRY_RUN_DIR = Path("journal") / "dry-runs"


def build_client(token: str, **kwargs: Any) -> WaniKaniClient:
    """Client factory (tests monkeypatch this to inject a MockTransport)."""
    return WaniKaniClient(token, **kwargs)


def _redact(value: Any) -> Any:
    """Never print account ids in CLI reports (stored only in the local journal)."""
    if isinstance(value, dict):
        return {
            key: ("[local]" if key == "account_id" and item is not None else _redact(item))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


def _print_json(payload: Any, *, stream: Any = None) -> None:
    out = stream if stream is not None else sys.stdout
    out.write(json.dumps(_redact(payload), ensure_ascii=False, indent=2) + "\n")


def _err(message: str) -> None:
    sys.stderr.write(f"ERROR: {message}\n")


def _resolve_journal(args: argparse.Namespace) -> Path:
    return Path(getattr(args, "journal", None) or DEFAULT_JOURNAL).expanduser()


def _pause_sentinel(journal_path: Path) -> Path:
    """Sentinel file created by ``krabiki pause``; polled between writes."""
    return journal_path.parent / "PAUSE"


def _acquire_lock(journal_path: Path) -> JournalLock | None:
    lock = JournalLock(journal_path.parent / (journal_path.name + ".lock"))
    try:
        lock.acquire()
    except JournalLockError as exc:
        _err(str(exc))
        return None
    return lock


def _check_execute(args: argparse.Namespace) -> bool:
    if not getattr(args, "execute", False):
        sys.stderr.write(
            "REFUSED: this command writes to your WaniKani account; "
            "pass --execute to confirm\n"
        )
        return False
    return True


def _client_token(args: argparse.Namespace) -> str:
    return resolve_token(getattr(args, "token_file", None))


# -- commands ---------------------------------------------------------------------


def cmd_dry_run(args: argparse.Namespace) -> int:
    try:
        levels = parse_levels(args.levels)
        subject_ids = parse_subject_ids(args.subject_ids)
        dataset_path = getattr(args, "dataset", None)
        records: list[dict[str, Any]] | None = None
        dataset_version: str | None = None
        dataset_sha: str | None = None
        if args.mode != "wipe":
            if not dataset_path:
                _err("--dataset is required for replace/merge")
                return 2
            loaded = dataset_mod.load_release(dataset_path, args.manifest)
            records = loaded["records"]
            dataset_version = (loaded["manifest"] or {}).get("dataset_version")
            dataset_sha = loaded["sha256"]
        token = _client_token(args)
    except (dataset_mod.DatasetError, TokenInputError, ValueError) as exc:
        _err(str(exc))
        return 2
    try:
        with build_client(token) as client:
            plan = build_import_plan(
                client,
                records,
                mode=args.mode,
                levels=levels,
                subject_ids=subject_ids,
                limit=args.limit,
                hidden_policy=args.hidden_policy,
                dataset_path=dataset_path,
                dataset_version=dataset_version,
                dataset_sha256=dataset_sha,
            )
    except (SubscriptionError, WaniKaniError, TokenInputError) as exc:
        _err(str(exc))
        return 1
    except ValueError as exc:
        # invalid options reachable at plan time (e.g. --hidden-policy wipe
        # for replace/merge): clear ERROR + exit 2, no traceback.
        _err(str(exc))
        return 2
    out = Path(args.out) if args.out else (
        DEFAULT_DRY_RUN_DIR
        / f"{args.mode}-{Path(dataset_path).stem if dataset_path else 'wipe'}.json"
    )
    path = write_plan(out, plan)
    summary_payload = {
        "plan": str(path),
        "mode": plan.get("mode"),
        "params": plan.get("params"),
        "summary": plan.get("summary"),
        "source": plan.get("source"),
    }
    _print_json(summary_payload)
    if getattr(args, "print_items", False):
        for item in plan.get("items") or []:
            if item.get("op") == "skip" and not getattr(args, "all_items", False):
                continue
            sys.stdout.write(
                f"  {item['subject_id']:>7} {item.get('op'):<7} "
                f"reasons={item.get('reasons')}\n"
            )
    return 0


def cmd_apply(args: argparse.Namespace) -> int:
    if not _check_execute(args):
        return 2
    plan_path = Path(args.plan)
    try:
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        _err(f"cannot read plan: {exc}")
        return 2
    try:
        validate_plan(plan)
    except ValueError as exc:
        _err(str(exc))
        return 2
    try:
        token = _client_token(args)
    except TokenInputError as exc:
        _err(str(exc))
        return 2
    journal_path = _resolve_journal(args)
    lock = _acquire_lock(journal_path)
    if lock is None:
        return 3
    try:
        with Journal(journal_path) as journal:
            with build_client(token) as client:
                try:
                    check_account_subscription(client)
                    summary = apply_import_plan(
                        client,
                        journal,
                        plan,
                        verify_get=args.verify_get,
                        precheck=args.precheck,
                        progress_stream=sys.stderr,
                        pause_check=lambda: _pause_sentinel(journal_path).exists(),
                    )
                except (SubscriptionError, WaniKaniError) as exc:
                    _err(str(exc))
                    return 1
                except ValueError as exc:
                    _err(str(exc))
                    return 2
            _print_json(summary)
            return 0 if summary.get("status") == "completed" else 1
    finally:
        lock.release()


def cmd_resume(args: argparse.Namespace) -> int:
    if not _check_execute(args):
        return 2
    try:
        token = _client_token(args)
    except TokenInputError as exc:
        _err(str(exc))
        return 2
    journal_path = _resolve_journal(args)
    lock = _acquire_lock(journal_path)
    if lock is None:
        return 3
    try:
        with Journal(journal_path) as journal:
            if journal.get_run(args.run_id) is None:
                _err(f"run not found: {args.run_id}")
                return 1
            pending = journal.list_items(args.run_id, status="pending")
            cb = make_progress_callback(len(pending), stream=sys.stderr) if pending else None
            with build_client(token) as client:
                try:
                    check_account_subscription(client)
                    summary = resume_run(
                        client,
                        journal,
                        args.run_id,
                        verify_get=args.verify_get,
                        progress=cb,
                        pause_check=lambda: _pause_sentinel(journal_path).exists(),
                    )
                except (SubscriptionError, WaniKaniError) as exc:
                    _err(str(exc))
                    return 1
            _print_json(summary)
            return 0 if summary.get("status") == "completed" else 1
    finally:
        lock.release()


def cmd_rollback(args: argparse.Namespace) -> int:
    if not _check_execute(args):
        return 2
    try:
        token = _client_token(args)
    except TokenInputError as exc:
        _err(str(exc))
        return 2
    journal_path = _resolve_journal(args)
    lock = _acquire_lock(journal_path)
    if lock is None:
        return 3
    try:
        with Journal(journal_path) as journal:
            if journal.get_run(args.run_id) is None:
                _err(f"run not found: {args.run_id}")
                return 1
            with build_client(token) as client:
                try:
                    check_account_subscription(client)
                    summary = rollback_run(
                        client,
                        journal,
                        args.run_id,
                        partial=args.partial,
                        verify_get=args.verify_get,
                    )
                except (SubscriptionError, WaniKaniError) as exc:
                    _err(str(exc))
                    return 1
            _print_json(summary)
            return 0 if summary.get("status") == "completed" else 1
    finally:
        lock.release()


def cmd_restore(args: argparse.Namespace) -> int:
    if not _check_execute(args):
        return 2
    if not args.snapshot_dir or not args.subject_ids:
        _err("--snapshot-dir and --subject-ids are required")
        return 2
    try:
        subject_ids = parse_subject_ids(args.subject_ids)
        token = _client_token(args)
    except (TokenInputError, ValueError) as exc:
        _err(str(exc))
        return 2
    assert subject_ids is not None
    snapshot_dir = Path(args.snapshot_dir)
    try:
        snapshot = load_snapshot_materials(snapshot_dir)
        meta_path = snapshot_dir / "subjects.normalized.jsonl"
        subject_meta = load_subject_meta(snapshot_dir) if meta_path.exists() else {}
    except (OSError, ValueError) as exc:
        _err(f"cannot load snapshot: {exc}")
        return 2
    journal_path = _resolve_journal(args)
    lock = _acquire_lock(journal_path)
    if lock is None:
        return 3
    try:
        with Journal(journal_path) as journal:
            with build_client(token) as client:
                try:
                    check_account_subscription(client)
                    summary = restore_from_snapshot(
                        client,
                        journal,
                        snapshot,
                        subject_ids,
                        subject_meta=subject_meta,
                        verify_get=args.verify_get,
                    )
                except (SubscriptionError, WaniKaniError) as exc:
                    _err(str(exc))
                    return 1
            _print_json(summary)
            return 0 if summary.get("status") == "completed" else 1
    finally:
        lock.release()


def cmd_verify(args: argparse.Namespace) -> int:
    try:
        token = _client_token(args)
    except TokenInputError as exc:
        _err(str(exc))
        return 2
    journal_path = _resolve_journal(args)
    if not journal_path.exists():
        _err(f"journal not found: {journal_path}")
        return 1
    with Journal(journal_path) as journal:
        if journal.get_run(args.run_id) is None:
            _err(f"run not found: {args.run_id}")
            return 1
        with build_client(token) as client:
            try:
                report = verify_run_collection(client, journal, args.run_id)
            except (WaniKaniError, KeyError) as exc:
                _err(str(exc))
                return 1
    _print_json(report)
    return 0 if report.get("ok") else 1


def cmd_status(args: argparse.Namespace) -> int:
    journal_path = _resolve_journal(args)
    if not journal_path.exists():
        _print_json([] if not args.run_id else {"run_id": args.run_id, "found": False})
        return 0 if not args.run_id else 1
    with Journal(journal_path) as journal:
        if args.run_id:
            run = journal.get_run(args.run_id)
            if run is None:
                _err(f"run not found: {args.run_id}")
                return 1
            items = journal.list_items(args.run_id)
            counts: dict[str, int] = {}
            for item in items:
                counts[item["status"]] = counts.get(item["status"], 0) + 1
            payload: dict[str, Any] = {"run": run, "statuses": counts}
            if args.items:
                payload["items"] = [
                    {
                        "subject_id": item["subject_id"],
                        "material_id": item["material_id"],
                        "op": item["op"],
                        "status": item["status"],
                        "error": item["error"],
                        "attempts": item["attempts"],
                    }
                    for item in items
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


# -- pause / continue -------------------------------------------------------------


def cmd_pause(args: argparse.Namespace) -> int:
    journal_path = _resolve_journal(args)
    sentinel = _pause_sentinel(journal_path)
    sentinel.parent.mkdir(parents=True, exist_ok=True)
    sentinel.write_text("paused\n", encoding="utf-8")
    _print_json({"paused": True, "sentinel": str(sentinel)})
    return 0


def cmd_continue(args: argparse.Namespace) -> int:
    journal_path = _resolve_journal(args)
    sentinel = _pause_sentinel(journal_path)
    existed = sentinel.exists()
    if existed:
        sentinel.unlink()
    _print_json({"paused": False, "sentinel": str(sentinel), "was_paused": existed})
    return 0


def cmd_gui(args: argparse.Namespace) -> int:
    from .gui import run_gui

    return run_gui(
        host=args.host,
        port=args.port,
        dataset=args.dataset,
        journal=args.journal,
        token_file=args.token_file,
        open_browser=not args.no_browser,
    )


# -- parser -----------------------------------------------------------------------


def _add_token_arg(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--token-file",
        default=None,
        help="path to a personal API token file (default: ~/.config/wanikani-ru/rw.token; "
        "otherwise a masked prompt is shown)",
    )


def _add_journal_arg(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--journal",
        default=None,
        help="local SQLite journal path (default: journal/write-journal.sqlite)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="krabiki",
        description="krabiki — Russian user synonyms for WaniKani (unofficial, non-commercial)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("dry-run", help="read-only: build and save an import plan (no writes)")
    p.add_argument("--dataset", default=None, help="path to dataset.json")
    p.add_argument("--manifest", default=None, help="path to manifest.json (default: sibling of dataset)")
    p.add_argument("--mode", choices=["replace", "merge", "wipe"], default="replace")
    p.add_argument("--levels", default=None, help="levels filter, e.g. 1-10,15")
    p.add_argument("--subject-ids", default=None, help="comma-separated subject ids")
    p.add_argument("--limit", type=int, default=8, help="max synonyms per material (API ceiling 8)")
    p.add_argument(
        "--hidden-policy",
        choices=["skip", "include", "wipe"],
        default="skip",
        help="hidden subjects policy (default: skip)",
    )
    p.add_argument("--out", default=None, help="where to save the JSON plan")
    p.add_argument("--print-items", action="store_true")
    p.add_argument("--all-items", action="store_true")
    _add_token_arg(p)
    p.set_defaults(func=cmd_dry_run)

    p = sub.add_parser("apply", help="apply a saved plan (requires --execute)")
    p.add_argument("--plan", required=True)
    p.add_argument("--execute", action="store_true")
    p.add_argument("--verify-get", action="store_true", help="GET each written material after PUT/POST")
    p.add_argument("--precheck", action="store_true", help="fresh GET before each write (conflict on change)")
    _add_token_arg(p)
    _add_journal_arg(p)
    p.set_defaults(func=cmd_apply)

    p = sub.add_parser("resume", help="reconcile pending items of a run (requires --execute)")
    p.add_argument("--run-id", required=True)
    p.add_argument("--execute", action="store_true")
    p.add_argument("--verify-get", action="store_true")
    _add_token_arg(p)
    _add_journal_arg(p)
    p.set_defaults(func=cmd_resume)

    p = sub.add_parser("rollback", help="roll back an applied run (requires --execute)")
    p.add_argument("--run-id", required=True)
    p.add_argument("--execute", action="store_true")
    p.add_argument("--partial", action="store_true")
    p.add_argument("--verify-get", action="store_true")
    _add_token_arg(p)
    _add_journal_arg(p)
    p.set_defaults(func=cmd_rollback)

    p = sub.add_parser("restore", help="restore subjects from a pre-write snapshot (requires --execute)")
    p.add_argument("--snapshot-dir", required=True)
    p.add_argument("--subject-ids", required=True)
    p.add_argument("--execute", action="store_true")
    p.add_argument("--verify-get", action="store_true")
    _add_token_arg(p)
    _add_journal_arg(p)
    p.set_defaults(func=cmd_restore)

    p = sub.add_parser("verify", help="read-only: verify applied items via GET /study_materials")
    p.add_argument("--run-id", required=True)
    _add_token_arg(p)
    _add_journal_arg(p)
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("status", help="local only: show runs or one run")
    p.add_argument("--run-id", default=None)
    p.add_argument("--items", action="store_true")
    _add_journal_arg(p)
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("pause", help="pause a running apply/resume between writes (sentinel file)")
    _add_journal_arg(p)
    p.set_defaults(func=cmd_pause)

    p = sub.add_parser("continue", help="resume a paused apply/resume")
    _add_journal_arg(p)
    p.set_defaults(func=cmd_continue)

    p = sub.add_parser("gui", help="local web UI (binds 127.0.0.1, opens the browser)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--dataset", default=None)
    p.add_argument("--no-browser", action="store_true")
    _add_token_arg(p)
    _add_journal_arg(p)
    p.set_defaults(func=cmd_gui)

    return parser


def main(argv: Iterable[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        return int(args.func(args) or 0)
    except BrokenPipeError:
        return 1


__all__ = ["build_client", "build_parser", "main"]


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
