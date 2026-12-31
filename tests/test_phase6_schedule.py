"""One-shot launchd scheduling: date validation and plist contents."""

from __future__ import annotations

import importlib.util
import plistlib
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


sched = _load("install_phase6_schedule", "tools/install_phase6_schedule.py")
scheduled_import = _load("phase6_scheduled_import", "tools/phase6_scheduled_import.py")


def test_resolve_when_rejects_past_date():
    now = datetime(2026, 12, 31, 12, 0)
    with pytest.raises(ValueError, match="дата в прошлом") as exc:
        sched.resolve_when(hour=3, day=31, month=12, now=now)
    assert "--year 2027" in str(exc.value)


def test_resolve_when_accepts_future_date():
    now = datetime(2026, 12, 31, 12, 0)
    when = sched.resolve_when(hour=3, minute=0, day=1, month=1, year=2027, now=now)
    assert when == datetime(2027, 1, 1, 3, 0)
    # Jan 1 of the current year is in the past on Dec 31 and is rejected.
    with pytest.raises(ValueError, match="дата в прошлом"):
        sched.resolve_when(hour=3, minute=0, day=1, month=1, now=now)


def test_resolve_when_hour_only_rolls_to_tomorrow():
    now = datetime(2026, 12, 31, 12, 0)
    assert sched.resolve_when(hour=3, now=now) == datetime(2027, 1, 1, 3, 0)
    assert sched.resolve_when(hour=15, now=now) == datetime(2026, 12, 31, 15, 0)
    assert sched.resolve_when(hour=None, now=now) == datetime(2027, 1, 1, 3, 0)


def test_resolve_when_validates_dates_and_pairs():
    now = datetime(2026, 12, 31, 12, 0)
    with pytest.raises(ValueError, match="несуществующая дата"):
        sched.resolve_when(hour=3, day=31, month=2, now=now)
    with pytest.raises(ValueError, match="вместе"):
        sched.resolve_when(hour=3, day=5, now=now)
    with pytest.raises(ValueError, match="--hour"):
        sched.resolve_when(hour=None, day=5, month=1, now=now)
    with pytest.raises(ValueError, match="час"):
        sched.resolve_when(hour=24, now=now)
    with pytest.raises(ValueError, match="--year"):
        sched.resolve_when(hour=3, year=2027, now=now)


def test_main_rejects_past_date_without_installing(monkeypatch, capsys):
    class _FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 31, 12, 0)

    monkeypatch.setattr(sched, "datetime", _FixedDatetime)
    monkeypatch.setattr(sched, "install", lambda when: pytest.fail("install() must not be called"))
    assert sched.main(["--hour", "3", "--day", "31", "--month", "12"]) == 2
    assert "ERROR" in capsys.readouterr().err


def test_install_writes_one_shot_plist(tmp_path, monkeypatch):
    plist_path = tmp_path / "ru.krabiki.import.plist"
    monkeypatch.setattr(sched, "PLIST", plist_path)
    monkeypatch.setattr(sched, "LOGDIR", tmp_path / "logs")

    class _Res:
        returncode = 0
        stdout = "ok"

    calls: list[list[str]] = []
    monkeypatch.setattr(sched, "_run", lambda args: (calls.append(args), _Res())[1])
    assert sched.install(datetime(2027, 1, 1, 3, 0)) == 0

    pl = plistlib.loads(plist_path.read_bytes())
    assert pl["ProgramArguments"][-1] == "--one-shot"
    assert pl["StartCalendarInterval"] == {"Month": 1, "Day": 1, "Hour": 3, "Minute": 0}
    assert any("bootstrap" in c for c in calls)


def test_one_shot_removes_launch_agent_after_run(tmp_path, monkeypatch):
    plist = tmp_path / "ru.krabiki.import.plist"
    plist.write_text("plist", encoding="utf-8")
    monkeypatch.setattr(scheduled_import, "LAUNCH_AGENT_PLIST", plist)
    monkeypatch.setattr(scheduled_import.sys, "platform", "linux")
    monkeypatch.setattr(scheduled_import, "_run_import", lambda: 0)

    assert scheduled_import.main(["--one-shot"]) == 0
    assert not plist.exists()


def test_manual_run_keeps_launch_agent(tmp_path, monkeypatch):
    plist = tmp_path / "ru.krabiki.import.plist"
    plist.write_text("plist", encoding="utf-8")
    monkeypatch.setattr(scheduled_import, "LAUNCH_AGENT_PLIST", plist)
    monkeypatch.setattr(scheduled_import.sys, "platform", "linux")
    monkeypatch.setattr(scheduled_import, "_run_import", lambda: 1)

    assert scheduled_import.main([]) == 1
    assert plist.exists()
