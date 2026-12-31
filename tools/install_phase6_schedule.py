#!/usr/bin/env python3
"""Install/uninstall the launchd schedule for the unattended Phase 6 import.

Writes ``~/Library/LaunchAgents/ru.krabiki.import.plist`` and bootstraps it in
the user's GUI domain.  The job runs ``tools/phase6_scheduled_import.py``
wrapped in ``caffeinate -i -s`` at the given calendar date/time.

Usage:
  python3 tools/install_phase6_schedule.py                # next 03:00 (today or tomorrow)
  python3 tools/install_phase6_schedule.py --hour 3 --minute 0 --day 31 --month 12
  python3 tools/install_phase6_schedule.py --status
  python3 tools/install_phase6_schedule.py --uninstall

The job is one-shot: it carries `--one-shot`, and
`tools/phase6_scheduled_import.py` removes this LaunchAgent after it runs, so
launchd does not fire it again next year (StartCalendarInterval has no Year).
A date in the past is rejected (exit 2).
"""
from __future__ import annotations

import argparse
import os
import plistlib
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LABEL = "ru.krabiki.import"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
LOGDIR = ROOT / "journal/logs"
DOMAIN = f"gui/{os.getuid()}"


def _next_3am(now: datetime | None = None) -> datetime:
    now = now or datetime.now()
    cand = now.replace(hour=3, minute=0, second=0, microsecond=0)
    if cand <= now:
        cand += timedelta(days=1)
    return cand


def _run(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(args, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def install(when: datetime) -> int:
    LOGDIR.mkdir(parents=True, exist_ok=True)
    plist = {
        "Label": LABEL,
        "ProgramArguments": [
            "/usr/bin/caffeinate",
            "-i",
            "-s",
            sys.executable,
            str(ROOT / "tools" / "phase6_scheduled_import.py"),
            "--one-shot",
        ],
        "WorkingDirectory": str(ROOT),
        "StartCalendarInterval": {
            "Month": when.month,
            "Day": when.day,
            "Hour": when.hour,
            "Minute": when.minute,
        },
        "StandardOutPath": str(LOGDIR / "launchd-import.out.log"),
        "StandardErrorPath": str(LOGDIR / "launchd-import.err.log"),
        "RunAtLoad": False,
    }
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    with PLIST.open("wb") as fh:
        plistlib.dump(plist, fh)
    _run(["launchctl", "bootout", f"{DOMAIN}/{LABEL}"])  # ignore if not loaded
    res = _run(["launchctl", "bootstrap", DOMAIN, str(PLIST)])
    if res.returncode != 0:
        print("bootstrap failed:", res.stdout)
        return 1
    print(f"scheduled: {LABEL} at {when:%Y-%m-%d %H:%M} local ({PLIST})")
    st = _run(["launchctl", "print", f"{DOMAIN}/{LABEL}"])
    print(st.stdout[:1500])
    return 0


def uninstall() -> int:
    res = _run(["launchctl", "bootout", f"{DOMAIN}/{LABEL}"])
    print(res.stdout.strip() or "bootout: ok")
    if PLIST.exists():
        PLIST.unlink()
        print("removed", PLIST)
    return 0


def status() -> int:
    res = _run(["launchctl", "print", f"{DOMAIN}/{LABEL}"])
    print(res.stdout[:2000])
    return 0 if res.returncode == 0 else 1


def resolve_when(
    *,
    hour: int | None,
    minute: int = 0,
    day: int | None = None,
    month: int | None = None,
    year: int | None = None,
    now: datetime | None = None,
) -> datetime:
    """Return the moment to schedule; raise ValueError for a past/invalid date."""
    now = now or datetime.now()
    if not (0 <= minute <= 59):
        raise ValueError(f"минута вне диапазона 0..59: {minute}")
    if month is not None and not (1 <= month <= 12):
        raise ValueError(f"месяц вне диапазона 1..12: {month}")
    if day is not None and not (1 <= day <= 31):
        raise ValueError(f"день вне диапазона 1..31: {day}")
    if hour is None:
        if day is not None or month is not None:
            raise ValueError("--day/--month задаются вместе с --hour")
        return _next_3am(now)
    if not (0 <= hour <= 23):
        raise ValueError(f"час вне диапазона 0..23: {hour}")
    if (day is None) != (month is None):
        raise ValueError("--day и --month задаются вместе")
    if year is not None and (day is None or month is None):
        raise ValueError("--year задаётся вместе с --day и --month")
    when = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if day is not None and month is not None:
        y = now.year if year is None else year
        try:
            when = when.replace(year=y, month=month, day=day)
        except ValueError:
            raise ValueError(f"несуществующая дата: {y:04d}-{month:02d}-{day:02d}") from None
    elif when <= now:
        when += timedelta(days=1)
    if when <= now:
        raise ValueError(
            f"дата в прошлом: {when:%Y-%m-%d %H:%M} (сейчас {now:%Y-%m-%d %H:%M}); "
            f"выберите будущую дату (следующий год — добавьте --year {when.year + 1})"
        )
    return when


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--hour", type=int, default=None)
    ap.add_argument("--minute", type=int, default=0)
    ap.add_argument("--day", type=int, default=None)
    ap.add_argument("--month", type=int, default=None)
    ap.add_argument("--year", type=int, default=None)
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--uninstall", action="store_true")
    args = ap.parse_args(argv)

    if args.status:
        return status()
    if args.uninstall:
        return uninstall()

    try:
        when = resolve_when(
            hour=args.hour, minute=args.minute, day=args.day, month=args.month, year=args.year
        )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return install(when)


if __name__ == "__main__":
    raise SystemExit(main())
