#!/usr/bin/env python3
"""Unattended Phase 6 import (run by launchd at 03:00, see docs/phase6-import-runbook.md).

Steps:
  1) ``krabiki apply --plan <saved plan> --execute`` (progress → log, summary JSON → report)
  2) ``krabiki verify --run-id <run_id>`` (one full GET /study_materials collection, read-only)
  3) write ``journal/logs/import-<UTC>.report.json`` and ``journal/logs/last-import.json``

Exit code 0 only when apply completed and verify ok.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
PLAN = ROOT / "journal/dry-runs/phase6-full-replace-v1.1.0.json"
JOURNAL = ROOT / "journal/write-journal.sqlite"
TOKEN = Path.home() / ".config/wanikani-ru/rw.token"
LOGDIR = ROOT / "journal/logs"


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _write_private(path: Path, text: str) -> None:
    """Write a report file 0600 (it can carry local paths and run details)."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)


def run_cli(args: list[str], log_path: Path) -> tuple[int, str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
    with log_path.open("a", encoding="utf-8") as log:
        log.write(f"\n$ krabiki {' '.join(args)}\n")
        log.flush()
        proc = subprocess.run(
            [sys.executable, "-m", "krabiki.cli", *args],
            cwd=ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=log,
            text=True,
        )
    return proc.returncode, proc.stdout


def _run_import() -> int:
    LOGDIR.mkdir(parents=True, exist_ok=True)
    stamp = utc_stamp()
    log_path = LOGDIR / f"import-{stamp}.log"
    report_path = LOGDIR / f"import-{stamp}.report.json"
    report: dict = {"started_at": stamp, "plan": str(PLAN), "log": str(log_path), "steps": {}}

    if not PLAN.exists():
        report["ok"] = False
        report["error"] = f"plan not found: {PLAN}"
        _write_private(report_path, json.dumps(report, ensure_ascii=False, indent=2))
        return 2

    # 1) apply
    rc, out = run_cli(
        [
            "apply",
            "--plan", str(PLAN),
            "--execute",
            "--token-file", str(TOKEN),
            "--journal", str(JOURNAL),
        ],
        log_path,
    )
    try:
        summary = json.loads(out)
    except Exception:
        summary = {"raw_stdout_tail": out[-2000:]}
    report["steps"]["apply"] = {"rc": rc, "summary": summary}
    report["apply_rc"] = rc
    run_id = summary.get("run_id") if isinstance(summary, dict) else None

    # 2) verify (one full collection GET)
    verify_ok = False
    if run_id:
        vrc, vout = run_cli(
            ["verify", "--run-id", str(run_id), "--token-file", str(TOKEN), "--journal", str(JOURNAL)],
            log_path,
        )
        try:
            vrep = json.loads(vout)
        except Exception:
            vrep = {"raw_stdout_tail": vout[-2000:]}
        report["steps"]["verify"] = {"rc": vrc, "report": vrep}
        verify_ok = bool(isinstance(vrep, dict) and vrep.get("ok"))

    report["run_id"] = run_id
    report["verify_ok"] = verify_ok
    report["finished_at"] = utc_stamp()
    report["ok"] = bool(rc == 0 and verify_ok)

    text = json.dumps(report, ensure_ascii=False, indent=2)
    _write_private(report_path, text)
    _write_private(LOGDIR / "last-import.json", text)
    return 0 if report["ok"] else 1


LAUNCH_AGENT_PLIST = Path.home() / "Library/LaunchAgents/ru.krabiki.import.plist"
LAUNCH_AGENT_LABEL = "ru.krabiki.import"


def _remove_launch_agent() -> None:
    """One-shot schedule: remove the LaunchAgent so it does not fire again next year."""
    try:
        if LAUNCH_AGENT_PLIST.exists():
            LAUNCH_AGENT_PLIST.unlink()
    except OSError:
        pass
    if sys.platform == "darwin":
        subprocess.run(
            ["launchctl", "bootout", f"gui/{os.getuid()}/{LAUNCH_AGENT_LABEL}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        return _run_import()
    finally:
        if "--one-shot" in argv:
            _remove_launch_agent()


if __name__ == "__main__":
    raise SystemExit(main())
