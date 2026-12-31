"""Stdlib-only helpers for the Python-less launchers (krabiki.sh / krabiki.ps1).

The launchers may run before ``httpx`` exists, so this module must not import
``krabiki.api`` / ``krabiki.gui`` / ``krabiki.cli`` (standard library only).

Commands (``python -m krabiki.bootstrap <cmd>``):

* ``record-python <dir> [--ledger PATH] [--version V]`` — mark a Python that
  krabiki downloaded as krabiki-owned (same ledger the GUI reads, so
  «самоуничтожение» shows and can remove it);
* ``ensure-httpx [--ledger PATH]`` — install ``httpx>=0.27,<1`` if missing and
  record only the newly appeared distributions as krabiki-owned.

Ledger: ``krabiki-installed.json`` (0600) next to the WaniKani token,
by default ``~/.config/wanikani-ru/krabiki-installed.json``.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

HTTPX_SPEC = "httpx>=0.27,<1"


def default_ledger_path() -> Path:
    return Path.home() / ".config" / "wanikani-ru" / "krabiki-installed.json"


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_ledger(path: str | Path) -> dict[str, Any]:
    """Tolerant read (missing file / broken JSON -> empty ledger)."""
    ledger: dict[str, Any] = {"version": 1, "python": {"installed_by_krabiki": False}, "deps": {}}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return ledger
    if not isinstance(data, dict):
        return ledger
    if isinstance(data.get("version"), int):
        ledger["version"] = data["version"]
    if isinstance(data.get("python"), dict):
        ledger["python"] = dict(data["python"])
    deps = data.get("deps")
    if isinstance(deps, dict):
        ledger["deps"] = {str(k).strip().lower(): dict(v) for k, v in deps.items() if isinstance(v, dict)}
    return ledger


def save_ledger(path: str | Path, ledger: dict[str, Any]) -> Path:
    """Atomic 0600 write (same format as ``krabiki.gui.save_ledger``)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(ledger)
    payload.setdefault("version", 1)
    if not isinstance(payload.get("python"), dict):
        payload["python"] = {"installed_by_krabiki": False}
    if not isinstance(payload.get("deps"), dict):
        payload["deps"] = {}
    fd, tmp_name = tempfile.mkstemp(prefix=".krabiki-installed.", dir=str(p.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        os.replace(tmp_name, p)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    return p


def record_python(
    python_dir: str | Path,
    *,
    ledger_path: str | Path | None = None,
    version: str = "",
    now: str | None = None,
) -> dict[str, Any]:
    """Mark a Python install downloaded by krabiki as krabiki-owned."""
    path = Path(ledger_path) if ledger_path is not None else default_ledger_path()
    ledger = load_ledger(path)
    entry = {
        "installed_by_krabiki": True,
        "path": str(Path(python_dir).expanduser().resolve()),
        "version": str(version or ""),
        "installed_at": now or _utc_now(),
    }
    ledger["python"] = entry
    save_ledger(path, ledger)
    return entry


def installed_dist_names() -> set[str]:
    """Lower-cased names of the distributions installed in this interpreter."""
    import importlib.metadata as md

    names: set[str] = set()
    for dist in md.distributions():
        try:
            name = dist.metadata["Name"]  # type: ignore[index]
        except Exception:
            name = getattr(dist, "name", None)
        if name:
            names.add(str(name).strip().lower())
    return names


def _has_httpx() -> bool:
    try:
        import httpx  # noqa: F401, PLC0415

        return True
    except Exception:
        return False


def ensure_httpx(
    *,
    ledger_path: str | Path | None = None,
    runner: Any = None,
    now: str | None = None,
) -> dict[str, Any]:
    """Install httpx if missing; record new distributions as krabiki-owned.

    A pre-existing httpx is never marked krabiki-owned.  For a non-venv
    interpreter ``pip install --user`` is tried first, then a plain install.
    """
    if _has_httpx():
        return {"ok": True, "changed": False}
    run = runner or subprocess.run
    before = installed_dist_names()
    base = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-input"]
    plain = base + [HTTPX_SPEC]
    user = base[:3] + ["--user"] + base[3:] + [HTTPX_SPEC]
    in_venv = sys.prefix != sys.base_prefix or bool(os.environ.get("VIRTUAL_ENV"))
    attempts: Sequence[list[str]] = [plain] if in_venv else [user, plain]
    last = None
    for cmd in attempts:
        last = run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if getattr(last, "returncode", 1) == 0:
            break
    import importlib

    importlib.invalidate_caches()
    if not _has_httpx():
        out = getattr(last, "stdout", "") or ""
        return {
            "ok": False,
            "changed": False,
            "rc": getattr(last, "returncode", None),
            "output": str(out)[-2000:],
        }
    after = installed_dist_names()
    new = sorted(after - before)
    if new:
        path = Path(ledger_path) if ledger_path is not None else default_ledger_path()
        ledger = load_ledger(path)
        deps = ledger.get("deps") if isinstance(ledger.get("deps"), dict) else {}
        ts = now or _utc_now()
        for name in new:
            prev = deps.get(name)
            if isinstance(prev, dict) and prev.get("installed_by_krabiki") is True:
                continue
            deps[name] = {
                "installed_by_krabiki": True,
                "installed_at": ts,
                "spec": HTTPX_SPEC if name == "httpx" else "",
            }
        ledger["deps"] = deps
        save_ledger(path, ledger)
    return {"ok": True, "changed": True, "installed": new}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="krabiki.bootstrap", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    rp = sub.add_parser("record-python", help="mark a krabiki-downloaded Python as krabiki-owned")
    rp.add_argument("dir")
    rp.add_argument("--ledger", default=None)
    rp.add_argument("--version", default="")
    eh = sub.add_parser("ensure-httpx", help="install httpx if missing and record it as krabiki-owned")
    eh.add_argument("--ledger", default=None)
    args = ap.parse_args(argv)
    if args.cmd == "record-python":
        entry = record_python(args.dir, ledger_path=args.ledger, version=args.version)
        print(json.dumps(entry, ensure_ascii=False))
        return 0
    res = ensure_httpx(ledger_path=args.ledger)
    printable = {k: v for k, v in res.items() if k != "output"}
    print(json.dumps(printable, ensure_ascii=False))
    if not res.get("ok"):
        if res.get("output"):
            print(res["output"], file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
