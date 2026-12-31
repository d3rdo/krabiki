"""krabiki GUI — local-only web UI (127.0.0.1) for the import workflow.

Privacy-first: binds loopback only, no external resources in the page, no
telemetry, the token is never logged or returned by the API.  Every API call
requires the per-run ``X-Krabiki-Token`` header (embedded into the page), so
other sites cannot drive the local server.

Routes (all under /api/):
  GET  /api/state         account-neutral snapshot: dataset, token file, runs
  GET  /api/progress      current/last run counts, percent, ETA, paused
  GET  /api/diagnostics   token check (GET /user), dataset/journal details
  POST /api/token         save personal token to the chmod-600 file
  POST /api/check         check subscription via GET /user (read-only)
  POST /api/dry-run       build a read-only plan (mode/levels/subject_ids)
  POST /api/apply         start `krabiki apply` in a subprocess (verified)
  POST /api/pause|continue  sentinel file checked between writes
  POST /api/keep-awake    toggle caffeinate (macOS) on/off for this session
  POST /api/verify        full-collection GET verification of the last run
  POST /api/rollback      start `krabiki rollback` (confirm="ROLLBACK")
"""
from __future__ import annotations

import hmac
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from collections import Counter
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .api import (
    API_BASE_URL,
    DEFAULT_WRITE_TOKEN_PATH,
    WaniKaniClient,
    token_file_permission_warning,
)
from . import dataset as dataset_mod
from .importer import (
    build_import_plan,
    check_account_subscription,
    parse_levels,
    parse_subject_ids,
    verify_run_collection,
    write_plan,
)
from .journal import Journal

SRC_DIR = Path(__file__).resolve().parents[1]
DEFAULT_RPM = 48.0
TICKER_JP_FALLBACK = (
    "日本語 にほんご",
    "漢字 かんじ",
    "平仮名 ひらがな",
    "片仮名 かたかな",
    "勉強 べんきょう",
    "先生 せんせい",
    "学生 がくせい",
    "友達 ともだち",
    "時間 じかん",
    "今日 きょう",
    "明日 あした",
    "昨日 きのう",
    "毎日 まいにち",
    "日本 にほん",
    "富士山 ふじさん",
    "桜 さくら",
    "猫 ねこ",
    "犬 いぬ",
    "蟹 かに",
    "海 うみ",
    "山 やま",
    "川 かわ",
    "空 そら",
    "雨 あめ",
    "雪 ゆき",
    "月 つき",
    "星 ほし",
    "花 はな",
    "音楽 おんがく",
    "映画 えいが",
    "読書 どくしょ",
    "料理 りょうり",
    "寿司 すし",
    "拉麺 ラーメン",
    "美味しい おいしい",
    "楽しい たのしい",
    "嬉しい うれしい",
    "面白い おもしろい",
    "難しい むずかしい",
    "易しい やさしい",
    "頑張る がんばる",
    "ありがとう",
    "おはよう",
    "こんにちは",
    "こんばんは",
    "さようなら",
    "かわいい",
    "ロシア ろしあ",
)


def _looks_like_project_root(path: Path) -> bool:
    """True only for the krabiki source checkout (never for site-packages / lib dirs)."""
    try:
        return (path / "pyproject.toml").is_file() and (path / "src" / "krabiki" / "gui.py").is_file()
    except OSError:
        return False


_CANDIDATE_ROOT = Path(__file__).resolve().parents[2]
# In a source checkout (``pip install -e .`` / PYTHONPATH=src) the package lives
# in ``<repo>/src/krabiki``, so parents[2] is the repo root.  A regular wheel
# install lives in ``site-packages/krabiki``, where parents[2] is the Python lib
# directory -- never treat that as the project root (uninstall would delete the
# wrong tree).
IS_PROJECT_CHECKOUT = _looks_like_project_root(_CANDIDATE_ROOT)
REPO_ROOT = _CANDIDATE_ROOT if IS_PROJECT_CHECKOUT else Path.cwd()


# Hostnames the local GUI answers on (loopback only).  Compared exactly:
# a prefix match would let ``127.0.0.1.evil.com`` (DNS rebinding) through.
ALLOWED_HOSTNAMES = frozenset({"127.0.0.1", "localhost", "::1"})


def _write_private_text(path: Path, text: str) -> None:
    """Write a local report file 0600 from creation (atomic replace)."""
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# -- ownership ledger (what krabiki itself installed) --------------------------------
# Stored next to the token file (0600, atomic).  Only distributions / a Python
# install that krabiki itself created are recorded here; uninstall deletes
# nothing else.  A missing or corrupt ledger is treated as "nothing owned".

_KNOWN_INSTALLABLE_DEPS = ("httpx",)


def ledger_path_for_token(token_path: str | Path) -> Path:
    return Path(token_path).parent / "krabiki-installed.json"


def empty_ledger() -> dict[str, Any]:
    return {"version": 1, "python": {"installed_by_krabiki": False}, "deps": {}}


def load_ledger(path: str | Path) -> dict[str, Any]:
    """Tolerant ledger read: missing file / broken JSON -> empty structure."""
    p = Path(path)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return empty_ledger()
    ledger = empty_ledger()
    if not isinstance(data, dict):
        return ledger
    if isinstance(data.get("version"), int):
        ledger["version"] = data["version"]
    py = data.get("python")
    if isinstance(py, dict):
        ledger["python"] = dict(py)
    deps = data.get("deps")
    if isinstance(deps, dict):
        clean: dict[str, Any] = {}
        for key, value in deps.items():
            if isinstance(value, dict):
                clean[str(key).strip().lower()] = dict(value)
        ledger["deps"] = clean
    return ledger


def save_ledger(path: str | Path, ledger: dict[str, Any]) -> Path:
    """Atomic 0600 write of the ownership ledger (parent dir created if needed)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(ledger)
    payload.setdefault("version", 1)
    if not isinstance(payload.get("python"), dict):
        payload["python"] = {"installed_by_krabiki": False}
    if not isinstance(payload.get("deps"), dict):
        payload["deps"] = {}
    _write_private_text(p, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return p


def _installed_dist_names() -> set[str]:
    """Lower-cased names of currently installed Python distributions."""
    names: set[str] = set()
    try:
        import importlib.metadata as md

        for dist in md.distributions():
            name = None
            try:
                meta = getattr(dist, "metadata", None)
                if meta is not None:
                    name = meta.get("Name") if hasattr(meta, "get") else meta["Name"]
            except Exception:
                name = None
            if not name:
                name = getattr(dist, "name", None)
            if name:
                names.add(str(name).strip().lower())
    except Exception:
        pass
    return names


def _spec_name(spec: str) -> str:
    out: list[str] = []
    for ch in str(spec).strip():
        if ch in "<>=!~[; ":
            break
        out.append(ch)
    return "".join(out).strip().lower()


def _python_path_guard(path: Path, *, allow_current: bool = False) -> str | None:
    """Hard safety guards before deleting a Python install (returns reason or None).

    ``allow_current=True`` is used only for a ledger-owned Python the launcher
    downloaded: the GUI may be running from it right now, and deleting it is
    exactly what «самоуничтожение» is asked to do (POSIX allows removing a
    running interpreter's files; the process keeps running from memory).
    """
    raw = str(path)
    if not raw or not path.is_absolute():
        return "путь не абсолютный"
    try:
        p = path.resolve()
    except Exception:
        p = path
    anchor = Path(p.anchor) if p.anchor else Path("/")
    if p == anchor or str(p) == "/":
        return "нельзя удалить корень файловой системы"
    try:
        home = Path.home().resolve()
        if p == home or home.is_relative_to(p):
            return "нельзя удалить домашний каталог"
    except Exception:
        pass
    if allow_current:
        return None
    for cur_raw, label in ((sys.executable, "sys.executable"), (sys.prefix, "sys.prefix")):
        try:
            cur = Path(cur_raw).resolve()
        except Exception:
            cur = Path(cur_raw)
        try:
            if p == cur or cur.is_relative_to(p) or p.is_relative_to(cur):
                return f"путь равен, содержит или находится внутри текущего {label}"
        except Exception:
            if p == cur:
                return f"путь равен текущему {label}"
    return None


class GuiState:
    def __init__(
        self,
        *,
        dataset_path: Path,
        journal_path: Path,
        token_path: Path,
        host: str,
        port: int,
        session: str,
    ) -> None:
        self.dataset_path = Path(dataset_path)
        self.journal_path = Path(journal_path)
        self.token_path = Path(token_path)
        self.host = host
        self.port = port
        self.session = session
        self.lock = threading.Lock()
        self.proc: subprocess.Popen[str] | None = None
        self.proc_kind: str | None = None
        self.log_path: Path | None = None
        self.apply_summary: dict[str, Any] | None = None
        self.last_verify: dict[str, Any] | None = None
        self.plan_path: Path | None = None
        self.plan_summary: dict[str, Any] | None = None
        self.keep_awake = True
        self._ticker_cache: dict[str, Any] | None = None
        self._diag_account_cache: tuple[float, dict[str, Any]] | None = None
        self._dry_progress: dict[str, Any] = {"active": False, "text": ""}

    # -- ownership ledger ("what did krabiki itself install?") --------------
    def ledger_path(self) -> Path:
        return ledger_path_for_token(self.token_path)

    def _load_ledger(self) -> dict[str, Any]:
        return load_ledger(self.ledger_path())

    def _save_ledger(self, ledger: dict[str, Any]) -> None:
        save_ledger(self.ledger_path(), ledger)

    def record_python_installed(self, path: str | Path, version: str = "") -> dict[str, Any]:
        """Record a Python install created by krabiki (called by a future installer)."""
        ledger = self._load_ledger()
        entry = {
            "installed_by_krabiki": True,
            "path": str(path),
            "version": str(version or ""),
            "installed_at": _utc_now(),
        }
        ledger["python"] = entry
        self._save_ledger(ledger)
        return entry

    def record_python_not_owned(self) -> dict[str, Any]:
        """Explicitly mark the Python interpreter as pre-existing (never deleted)."""
        ledger = self._load_ledger()
        entry = {"installed_by_krabiki": False}
        ledger["python"] = entry
        self._save_ledger(ledger)
        return entry

    def _record_deps_installed(self, names: list[str] | set[str], specs: list[str]) -> None:
        """Add freshly installed distributions as krabiki-owned (never existing ones)."""
        ledger = self._load_ledger()
        deps = ledger.get("deps")
        if not isinstance(deps, dict):
            deps = {}
            ledger["deps"] = deps
        spec_by_name: dict[str, str] = {}
        for spec in specs:
            nm = _spec_name(spec)
            if nm:
                spec_by_name[nm] = spec
        now = _utc_now()
        for raw_name in sorted({str(n).strip().lower() for n in names if str(n).strip()}):
            existing = deps.get(raw_name)
            if isinstance(existing, dict) and existing.get("installed_by_krabiki") is True:
                continue
            deps[raw_name] = {
                "installed_by_krabiki": True,
                "installed_at": now,
                "spec": spec_by_name.get(raw_name, ""),
            }
        self._save_ledger(ledger)

    # -- ticker sample (for the marquee) -----------------------------------
    def ticker(self, limit: int = 60) -> dict[str, Any]:
        if self._ticker_cache is not None:
            return self._ticker_cache
        import random

        syn: dict[int, list[str]] = {}
        try:
            data = json.loads(self.dataset_path.read_text(encoding="utf-8"))
            for r in data:
                if isinstance(r, dict) and r.get("subject_id") is not None:
                    syn[int(r["subject_id"])] = list(r.get("meaning_synonyms") or [])
        except Exception:
            syn = {}
        chars: dict[int, str] = {}
        reading: dict[int, str] = {}
        snap_root = REPO_ROOT / "snapshots"
        if snap_root.exists():
            dirs = sorted(d for d in snap_root.iterdir() if (d / "subjects.normalized.jsonl").exists())
            if dirs:
                try:
                    for line in (dirs[-1] / "subjects.normalized.jsonl").read_text(encoding="utf-8").splitlines():
                        s = json.loads(line)
                        if s.get("hidden_at") is None and s.get("characters"):
                            sid0 = int(s["id"])
                            chars[sid0] = str(s["characters"])
                            rds = s.get("readings") or []
                            rr = None
                            for x in rds:
                                if isinstance(x, dict) and x.get("primary") and x.get("reading"):
                                    rr = x["reading"]
                                    break
                            if rr is None and rds and isinstance(rds[0], dict):
                                rr = rds[0].get("reading")
                            if rr:
                                reading[sid0] = str(rr)
                except Exception:
                    chars = {}
                    reading = {}
        ids = [i for i in syn if i in chars]
        random.shuffle(ids)
        items: list[str] = []
        for n, sid in enumerate(ids[:limit]):
            ch = chars[sid]
            if n % 4 == 0 and syn.get(sid):
                items.append(f"{ch} {syn[sid][0]}")
            elif reading.get(sid):
                items.append(f"{ch} {reading[sid]}")
            else:
                items.append(ch)
        if not items:
            # Fresh install: there is no local snapshot (it holds private notes and is
            # never published), so there are no kanji samples from it.  Fall back to
            # a small built-in list of Japanese words + readings and Russian answers.
            vals = [v for v in syn.values() if v]
            random.shuffle(vals)
            jp = list(TICKER_JP_FALLBACK)
            random.shuffle(jp)
            take = max(0, limit - len(jp))
            items = [" / ".join(v[:2]) for v in vals[:take]] + jp[:limit]
        info: list[str] = ["krabiki"]
        try:
            manifest = json.loads((self.dataset_path.parent / "manifest.json").read_text(encoding="utf-8"))
            ver = manifest.get("dataset_version")
            cnt = manifest.get("subject_count")
            counts = manifest.get("counts") or {}
            if ver:
                info.append(f"v{ver}")
            if cnt:
                info.append(f"{cnt} записей")
            if counts.get("kanji"):
                info.append(f"{counts['kanji']} кандзи")
            if counts.get("vocabulary"):
                info.append(f"{counts['vocabulary']} слов")
        except Exception:
            pass
        info += [
            "русские синонимы wk",
            "лицензии mit и cc by-sa 4.0",
            "wanikani + kanjidic2 + колобок",
            "локальненько",
            "приватненько",
            "спасибо колобок",
            "спасибо яркси",
            "спасибо жардик",
            "спасибо вародай",
            "yarxi qa",
            "warodai",
            "спасибо маме",
            "продам гараж",
            "продам машину",
            "спасибо папе",
        ]
        out: dict[str, Any] = {"items": items, "info": info}
        self._ticker_cache = out
        return out

    # -- paths -------------------------------------------------------------
    def sentinel(self) -> Path:
        return self.journal_path.parent / "PAUSE"

    def logs_dir(self) -> Path:
        d = self.journal_path.parent / "logs"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def dry_runs_dir(self) -> Path:
        d = self.journal_path.parent / "dry-runs"
        d.mkdir(parents=True, exist_ok=True)
        return d

    # -- helpers -----------------------------------------------------------
    def _is_active(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _token(self) -> str:
        from .api import load_token

        return load_token(self.token_path)

    def _dataset_info(self) -> dict[str, Any]:
        info: dict[str, Any] = {"path": str(self.dataset_path), "exists": self.dataset_path.exists()}
        manifest_path = self.dataset_path.parent / "manifest.json"
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            info.update(
                version=manifest.get("dataset_version"),
                subject_count=manifest.get("subject_count"),
                sha256=(manifest.get("sha256") or "")[:16],
                license=manifest.get("license"),
            )
        except Exception:
            pass
        return info

    def _runs(self, limit: int = 5) -> list[dict[str, Any]]:
        if not self.journal_path.exists():
            return []
        try:
            with Journal(self.journal_path) as j:
                runs = j.list_runs()
        except Exception:
            return []
        out = []
        for r in runs[-limit:]:
            out.append(
                {
                    "run_id": r.get("run_id"),
                    "mode": r.get("mode"),
                    "status": r.get("status"),
                    "created_at": r.get("created_at"),
                    "finished_at": r.get("finished_at"),
                    "dataset_version": r.get("dataset_version"),
                }
            )
        return out

    def _env(self) -> dict[str, str]:
        env = os.environ.copy()
        env["PYTHONPATH"] = str(SRC_DIR) + os.pathsep + env.get("PYTHONPATH", "")
        return env

    def _caffeinate_prefix(self) -> list[str]:
        """Keep-awake wrapper for the worker subprocess (macOS caffeinate / Linux systemd-inhibit)."""
        if not self.keep_awake:
            return []
        if sys.platform == "darwin" and Path("/usr/bin/caffeinate").exists():
            return ["/usr/bin/caffeinate", "-i", "-s"]
        if sys.platform.startswith("linux") and shutil.which("systemd-inhibit"):
            return ["systemd-inhibit", "--what=sleep", "--why=krabiki import", "--"]
        return []

    @staticmethod
    def _win_keep_awake(on: bool) -> None:
        """Windows: SetThreadExecutionState on the watcher thread (no caffeinate there)."""
        if not sys.platform.startswith("win"):
            return
        try:
            import ctypes

            es_continuous = 0x80000000
            es_system_required = 0x00000001
            ctypes.windll.kernel32.SetThreadExecutionState(
                (es_continuous | es_system_required) if on else es_continuous
            )
        except Exception:
            pass

    # -- snapshots ---------------------------------------------------------
    def state_snapshot(self) -> dict[str, Any]:
        return {
            "app": "krabiki",
            "unofficial": True,
            "dataset": self._dataset_info(),
            "token_file": {"path": str(self.token_path), "exists": self.token_path.exists()},
            "journal": {"path": str(self.journal_path), "exists": self.journal_path.exists()},
            "runs": self._runs(),
            "paused": self.sentinel().exists(),
            "keep_awake": self.keep_awake,
            "active": self._is_active(),
            "proc_kind": self.proc_kind,
            "last_plan": (
                {"path": str(self.plan_path), "summary": self.plan_summary}
                if self.plan_path
                else None
            ),
            "last_apply": self.apply_summary,
            "unfinished_run": (
                self._unfinished_run_for_plan(self.plan_path) if self.plan_path else None
            ),
            "last_verify": self.last_verify,
            "platform": sys.platform,
        }

    def progress(self) -> dict[str, Any]:
        out: dict[str, Any] = {"has_run": False, "active": self._is_active(), "paused": self.sentinel().exists()}
        if not self.journal_path.exists():
            return out
        try:
            with Journal(self.journal_path) as j:
                runs = j.list_runs()
                if not runs:
                    return out
                run = runs[-1]
                items = j.list_items(run["run_id"])
        except Exception as exc:
            out["error"] = str(exc)
            return out
        counts = Counter(it["status"] for it in items)
        summary = run.get("summary") if isinstance(run.get("summary"), dict) else {}
        params = run.get("params") or {}
        total = None
        ps = params.get("plan_summary")
        if isinstance(ps, dict) and isinstance(ps.get("writes"), int):
            total = ps["writes"]
        if not total:
            # Rollback adds items as it goes; the planned size is stored in params
            # so the progress total stays constant instead of growing 14/15 -> 15/16.
            planned = params.get("planned_items")
            if isinstance(planned, int) and planned > 0:
                total = planned
        if not total:
            total = len(items) or None
        done = (
            counts.get("applied", 0) + counts.get("error", 0)
            + counts.get("conflict", 0) + counts.get("skipped", 0)
        )
        percent = round(100.0 * done / total, 1) if total else (100.0 if run["status"] == "completed" else 0.0)
        eta = None
        if self._is_active() and not out["paused"] and total and done < total:
            # rollback does a fresh GET before every write: 2 requests per item
            req_per_item = 2 if run.get("mode") == "rollback" else 1
            eta = int((total - done) * req_per_item / DEFAULT_RPM * 60)
        out.update(
            has_run=True,
            run_id=run["run_id"],
            status=run["status"],
            mode=run["mode"],
            created_at=run.get("created_at"),
            finished_at=run.get("finished_at"),
            counts={k: int(counts.get(k, 0)) for k in ("applied", "pending", "error", "conflict", "skipped")},
            total=total,
            done=done,
            percent=percent,
            eta_seconds=eta,
            rate_per_min=DEFAULT_RPM,
            abort_reason=summary.get("abort_reason"),
            error_text=summary.get("error"),
            aborted=bool(summary.get("aborted")),
            dataset_version=run.get("dataset_version"),
        )
        return out

    # -- actions -----------------------------------------------------------
    def save_token(self, body: dict[str, Any]) -> dict[str, Any]:
        token = body.get("token")
        if not isinstance(token, str) or not token.strip():
            return {"ok": False, "error": "пустой токен"}
        token = token.strip()
        if any(ch.isspace() for ch in token):
            return {"ok": False, "error": "токен не должен содержать пробелы"}
        parent = self.token_path.parent
        parent.mkdir(parents=True, exist_ok=True)
        # Tighten permissions only for the default krabiki config directory;
        # never chmod an arbitrary user-supplied directory (e.g. ~/Downloads).
        try:
            default_parent = DEFAULT_WRITE_TOKEN_PATH.parent.expanduser().resolve()
            if parent.expanduser().resolve() == default_parent:
                parent.chmod(0o700)
        except OSError:
            pass
        # Atomic 0600 write: the token file never exists with default-umask permissions.
        tmp = parent / (self.token_path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(token)
            os.replace(tmp, self.token_path)
        finally:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
        try:
            self.token_path.chmod(0o600)
        except OSError:
            pass
        return {"ok": True, "token_file": str(self.token_path), "exists": True}

    def check(self) -> dict[str, Any]:
        """Explicit user action: GET /user.  The result feeds the diagnostics checklist."""
        try:
            token = self._token()
        except Exception as exc:
            result: dict[str, Any] = {"ok": False, "error": str(exc)}
            self._diag_account_cache = (time.time(), result)
            return result
        try:
            with WaniKaniClient(token) as client:
                info = check_account_subscription(client)
            result = {
                "ok": True,
                "subscription": info["subscription"],
                "data_updated_at": info.get("data_updated_at"),
            }
        except Exception as exc:
            result = {"ok": False, "error": str(exc)}
        self._diag_account_cache = (time.time(), result)
        return result

    def dry_run_status(self) -> dict[str, Any]:
        """Progress of the dry-run that is being built right now (GET /api/dry-run-status)."""
        return dict(self._dry_progress)

    def dry_run(self, body: dict[str, Any]) -> dict[str, Any]:
        self._dry_progress = {"active": True, "text": "проверяю датасет и токен…"}
        try:
            return self._dry_run(body)
        finally:
            self._dry_progress = {"active": False, "text": ""}

    def _dry_run(self, body: dict[str, Any]) -> dict[str, Any]:
        def report(text: str) -> None:
            self._dry_progress = {"active": True, "text": str(text)}

        try:
            mode = str(body.get("mode") or "replace")
            if mode not in ("replace", "merge"):
                return {"ok": False, "error": "режим: replace или merge"}
            levels = parse_levels(body.get("levels") or None)
            subject_ids = parse_subject_ids(body.get("subject_ids") or None)
            hidden_policy = str(body.get("hidden_policy") or "skip")
            loaded = dataset_mod.load_release(self.dataset_path)
            records = loaded["records"]
            manifest = loaded.get("manifest") or {}
            token = self._token()
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        report("начинаю чтение аккаунта…")
        try:
            with WaniKaniClient(token) as client:
                plan = build_import_plan(
                    client,
                    records,
                    mode=mode,
                    levels=levels,
                    subject_ids=subject_ids,
                    limit=8,
                    hidden_policy=hidden_policy,
                    dataset_path=str(self.dataset_path),
                    dataset_version=manifest.get("dataset_version"),
                    dataset_sha256=loaded.get("sha256"),
                    progress=report,
                )
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        out = self.dry_runs_dir() / f"gui-{_utc_stamp()}.json"
        write_plan(out, plan)
        self.plan_path = out
        self.plan_summary = plan.get("summary")
        return {
            "ok": True,
            "plan": str(out),
            "generated_at": plan.get("generated_at"),
            "params": plan.get("params"),
            "summary": plan.get("summary"),
            "source": plan.get("source"),
        }

    def _start_subprocess(self, cmd: list[str], *, kind: str, verify: bool) -> dict[str, Any]:
        with self.lock:
            if self._is_active():
                return {"ok": False, "error": "уже выполняется другой процесс — дождитесь завершения или поставьте паузу"}
            sentinel = self.sentinel()
            if sentinel.exists():
                try:
                    sentinel.unlink()
                except OSError:
                    pass
            log_path = self.logs_dir() / f"{kind}-{_utc_stamp()}.log"
            log_fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            log_fh = os.fdopen(log_fd, "a", encoding="utf-8")
            full = self._caffeinate_prefix() + cmd
            try:
                proc = subprocess.Popen(
                    full,
                    cwd=str(REPO_ROOT) if REPO_ROOT.exists() else None,
                    env=self._env(),
                    stdout=subprocess.PIPE,
                    stderr=log_fh,
                    text=True,
                )
            except Exception as exc:
                log_fh.close()
                return {"ok": False, "error": str(exc)}
            self.proc = proc
            self.proc_kind = kind
            self.log_path = log_path
            if kind == "apply":
                self.apply_summary = None
                self.last_verify = None
            t = threading.Thread(
                target=self._watch, args=(proc, log_fh, log_path, verify, kind), daemon=True
            )
            t.start()
            return {"ok": True, "pid": proc.pid, "log": str(log_path), "kind": kind}

    def _watch(
        self, proc: subprocess.Popen[str], log_fh: Any, log_path: Path, verify: bool, kind: str = "apply"
    ) -> None:
        out = ""
        self._win_keep_awake(True)
        try:
            out, _ = proc.communicate()
        except Exception:
            pass
        finally:
            self._win_keep_awake(False)
            try:
                log_fh.close()
            except Exception:
                pass
        summary: dict[str, Any] | None = None
        try:
            summary = json.loads(out) if out.strip() else None
        except Exception:
            summary = None
        if not isinstance(summary, dict):
            # The subprocess failed before printing a JSON summary (account
            # mismatch, bad token, busy lock, invalid plan, ...): surface its
            # last error line (prefer a clear ERROR:/REFUSED: line).
            tail = ""
            try:
                lines = [
                    ln.strip()
                    for ln in log_path.read_text(encoding="utf-8", errors="replace").splitlines()
                    if ln.strip()
                ]
                tail = lines[-1] if lines else ""
                err_lines = [
                    ln for ln in lines if ln.startswith("ERROR:") or ln.startswith("REFUSED:")
                ]
                if err_lines:
                    tail = err_lines[-1]
            except OSError:
                pass
            summary = {
                "status": "failed",
                "rc": proc.returncode,
                "error": tail or "subprocess failed",
            }
        if kind == "apply":
            self.apply_summary = summary
            if summary.get("status") == "completed":
                # A finished plan must not be re-applied by one more click:
                # the next import needs a fresh dry-run.
                self.plan_path = None
                self.plan_summary = None
        report: dict[str, Any] = {"summary": summary, "rc": proc.returncode, "log": str(log_path)}
        run_id = summary.get("run_id")
        # Auto-verify only a fully completed apply: verifying an aborted/incomplete
        # run checks only the items that were applied and would show a false green.
        if verify and run_id and summary.get("status") == "completed":
            vrc, vout = self._run_verify_sub(run_id)
            try:
                vrep = json.loads(vout)
            except Exception:
                vrep = {"raw": vout[-1000:]}
            self.last_verify = vrep if isinstance(vrep, dict) else None
            report["verify"] = self.last_verify
        try:
            _write_private_text(
                self.logs_dir() / f"gui-{_utc_stamp()}.report.json",
                json.dumps(report, ensure_ascii=False, indent=2),
            )
        except Exception:
            pass

    def _run_verify_sub(self, run_id: str) -> tuple[int, str]:
        cmd = [
            sys.executable, "-m", "krabiki.cli", "verify",
            "--run-id", str(run_id),
            "--token-file", str(self.token_path),
            "--journal", str(self.journal_path),
        ]
        proc = subprocess.run(
            cmd, cwd=str(REPO_ROOT) if REPO_ROOT.exists() else None, env=self._env(),
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
        )
        return proc.returncode, proc.stdout

    _UNFINISHED_STATUSES = ("running", "incomplete", "interrupted", "aborted")

    def _unfinished_run_for_plan(self, plan_path: Path) -> str | None:
        """Run id of an unfinished run created from this exact plan (same generated_at)."""
        if not self.journal_path.exists():
            return None
        try:
            generated_at = json.loads(plan_path.read_text(encoding="utf-8")).get("generated_at")
        except Exception:
            return None
        if not generated_at:
            return None
        try:
            with Journal(self.journal_path) as j:
                runs = j.list_runs()
        except Exception:
            return None
        for run in reversed(runs):
            params = run.get("params") or {}
            if (
                params.get("plan_generated_at") == generated_at
                and run.get("status") in self._UNFINISHED_STATUSES
            ):
                return str(run["run_id"])
        return None

    def start_apply(self, body: dict[str, Any]) -> dict[str, Any]:
        plan_path = body.get("plan") or (str(self.plan_path) if self.plan_path else None)
        if not plan_path:
            return {"ok": False, "error": "нет плана — сначала «Пробный прогон»"}
        p = Path(plan_path)
        try:
            p_res = p.resolve()
            allowed = p_res.is_relative_to(self.dry_runs_dir().resolve())
        except Exception:
            allowed = False
        if not allowed or not p.exists():
            return {"ok": False, "error": "план не найден"}
        unfinished = self._unfinished_run_for_plan(p_res)
        if unfinished:
            # The same plan already has an unfinished run: continue it (GET →
            # reconcile → write only when safe) instead of starting over
            # (re-POSTing created materials would fail with 422).
            cmd = [
                sys.executable, "-m", "krabiki.cli", "resume",
                "--run-id", unfinished,
                "--execute",
                "--token-file", str(self.token_path),
                "--journal", str(self.journal_path),
            ]
            res = self._start_subprocess(cmd, kind="apply", verify=True)
            if res.get("ok"):
                res["resumed"] = True
                res["run_id"] = unfinished
            return res
        cmd = [
            sys.executable, "-m", "krabiki.cli", "apply",
            "--plan", str(p_res),
            "--execute",
            "--token-file", str(self.token_path),
            "--journal", str(self.journal_path),
        ]
        return self._start_subprocess(cmd, kind="apply", verify=True)

    def _latest_source_run(self) -> dict[str, Any] | None:
        """Latest non-rollback run (a rollback run is never a rollback target)."""
        runs = [r for r in self._runs(1000) if str(r.get("mode") or "") != "rollback"]
        return runs[-1] if runs else None

    def start_rollback(self, body: dict[str, Any]) -> dict[str, Any]:
        if str(body.get("confirm") or "") != "ROLLBACK":
            return {"ok": False, "error": "для отката введите confirm=ROLLBACK"}
        run_id = body.get("run_id")
        if not run_id:
            last = self._latest_source_run()
            if not last:
                return {"ok": False, "error": "нет запусков"}
            run_id = last["run_id"]
        cmd = [
            sys.executable, "-m", "krabiki.cli", "rollback",
            "--run-id", str(run_id),
            "--execute",
            "--token-file", str(self.token_path),
            "--journal", str(self.journal_path),
        ]
        return self._start_subprocess(cmd, kind="rollback", verify=False)

    def pause(self) -> dict[str, Any]:
        s = self.sentinel()
        s.parent.mkdir(parents=True, exist_ok=True)
        s.write_text("paused\n", encoding="utf-8")
        return {"ok": True, "paused": True}

    def continue_(self) -> dict[str, Any]:
        s = self.sentinel()
        if s.exists():
            s.unlink()
        return {"ok": True, "paused": False}

    def set_keep_awake(self, body: dict[str, Any]) -> dict[str, Any]:
        self.keep_awake = bool(body.get("enabled"))
        return {"ok": True, "keep_awake": self.keep_awake}

    def verify(self, body: dict[str, Any]) -> dict[str, Any]:
        run_id = body.get("run_id")
        if not run_id:
            last = self._latest_source_run()
            if not last:
                return {"ok": False, "error": "нет запусков"}
            run_id = last["run_id"]
        try:
            token = self._token()
            with WaniKaniClient(token) as client, Journal(self.journal_path) as j:
                rep = verify_run_collection(client, j, str(run_id))
            self.last_verify = rep
            return {"ok": True, "report": rep}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def diagnostics(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "platform": sys.platform,
            "python": sys.version.split()[0],
            "api_base": API_BASE_URL,
            "dataset": self._dataset_info(),
            "journal": {
                "path": str(self.journal_path),
                "exists": self.journal_path.exists(),
                "bytes": self.journal_path.stat().st_size if self.journal_path.exists() else 0,
            },
            "token_file": {
                "path": str(self.token_path),
                "exists": self.token_path.exists(),
                "permissions_warning": token_file_permission_warning(self.token_path),
            },
            "paused": self.sentinel().exists(),
            "keep_awake": self.keep_awake,
            "last_verify": self.last_verify,
            "last_apply": self.apply_summary,
        }
        # Privacy: diagnostics never calls the network on its own.  The account
        # block is filled only by an explicit "проверить (GET /user)" click
        # (GuiState.check); until then it is shown as "not checked".
        cached = self._diag_account_cache
        if cached is not None:
            out["account"] = cached[1]
        else:
            out["account"] = {
                "ok": False,
                "not_checked": True,
                "error": "не проверялся — нажмите «проверить (get /user)»",
            }
        prog = self.progress()
        out["progress"] = prog
        out["runs"] = self._runs(5)

        ds = out["dataset"]
        checks: list[dict[str, Any]] = [
            {
                "name": "dataset",
                "ok": bool(ds.get("exists") and ds.get("version")),
                "detail": (
                    f"v{ds.get('version')} · {ds.get('subject_count')} записей · sha {ds.get('sha256')}"
                    if ds.get("exists")
                    else "файл не найден: " + str(ds.get("path"))
                ),
            },
            {
                "name": "token file",
                "ok": bool(out["token_file"]["exists"]) and not out["token_file"]["permissions_warning"],
                "detail": out["token_file"]["path"]
                + (
                    " · " + out["token_file"]["permissions_warning"]
                    if out["token_file"]["permissions_warning"]
                    else ""
                ),
            },
            {
                "name": "account (GET /user)",
                "ok": bool(out["account"].get("ok")),
                "detail": (
                    "ok"
                    if out["account"].get("ok")
                    else str(out["account"].get("error"))
                ),
                **({"pending": True} if out["account"].get("not_checked") else {}),
            },
        ]
        if out["account"].get("ok"):
            sub = out["account"].get("subscription") or {}
            checks.append(
                {
                    "name": "subscription active",
                    "ok": bool(sub.get("active")),
                    "detail": f"type={sub.get('type')} max_level={sub.get('max_level_granted')}",
                }
            )
        checks.append(
            {
                "name": "journal",
                "ok": bool(out["journal"]["exists"]),
                "detail": f"{out['journal']['path']} ({out['journal']['bytes']} Б)",
            }
        )
        if isinstance(prog, dict) and prog.get("has_run"):
            c = prog.get("counts") or {}
            status = prog.get("status")
            bad_statuses = (
                "incomplete",
                "interrupted",
                "aborted",
                "failed",
                "completed_with_errors",
            )
            active_run = bool(prog.get("active"))
            # A running import normally has thousands of pending items; that is
            # not an error. Pending counts against a run only once it stopped.
            ok_run = (
                status not in bad_statuses
                and not c.get("error") and not c.get("conflict")
                and (active_run or not c.get("pending"))
                and (status == "completed" or active_run)
            )
            detail = (f"{prog.get('run_id')} · {status} · "
                      f"{prog.get('done')}/{prog.get('total')} ({prog.get('percent')}%)")
            if prog.get("active"):
                detail += " · выполняется" + (" (пауза)" if prog.get("paused") else "")
            if c.get("error") or c.get("conflict"):
                detail += f" · errors {c.get('error', 0)} · conflicts {c.get('conflict', 0)}"
            if c.get("pending"):
                detail += f" · pending {c.get('pending', 0)}"
            extra = prog.get("error_text") or prog.get("abort_reason")
            if extra:
                detail += f" · {extra}"
            checks.append({"name": "last run", "ok": bool(ok_run), "detail": detail})
        if self.last_verify is not None:
            checks.append(
                {
                    "name": "last verify",
                    "ok": bool(self.last_verify.get("ok")),
                    "detail": f"checked={self.last_verify.get('checked')} matched={self.last_verify.get('matched')}",
                }
            )
        out["checks"] = checks
        return out



    # -- dependencies check / install (section 00) --------------------------
    def deps(self) -> dict[str, Any]:
        import importlib.util

        checks: list[dict[str, Any]] = []

        def add(cid: str, name: str, ok: bool, detail: str, fixable: bool = False) -> None:
            checks.append({"id": cid, "name": name, "ok": bool(ok), "detail": detail, "fixable": bool(fixable)})

        vi = sys.version_info
        add("python", "python", (vi.major, vi.minor) >= (3, 12), f"{sys.version.split()[0]} (нужно ≥ 3.12)")
        try:
            import httpx  # noqa: PLC0415

            add("httpx", "httpx", True, str(getattr(httpx, "__version__", "установлен")), True)
        except Exception:
            add("httpx", "httpx", False, "не установлен (нужен для запросов к api wanikani)", True)
        pip_ok = importlib.util.find_spec("pip") is not None
        add("pip", "pip", pip_ok, "есть" if pip_ok else "не найден (нужен для установки зависимостей)")
        if sys.platform == "darwin":
            caf = "/usr/bin/caffeinate" if Path("/usr/bin/caffeinate").exists() else (shutil.which("caffeinate") or "")
            add("caffeinate", "caffeinate", bool(caf), caf or "не найден (macos-утилита)")
        elif sys.platform.startswith("win"):
            add("caffeinate", "caffeinate", True, "не требуется: на windows используется setthreadexecutionstate")
        else:
            add("caffeinate", "caffeinate", True, "не требуется на этой ос")
        ds = self._dataset_info()
        add(
            "dataset",
            "датасет",
            bool(ds.get("exists")),
            f"v{ds.get('version')} · {ds.get('subject_count')} записей" if ds.get("exists") else f"файл не найден: {ds.get('path')}",
        )
        static = Path(__file__).resolve().parent / "static"
        fonts_ok = all((static / f).exists() for f in ("EpilepsySans.woff2", "Nosutaru.woff2", "favicon.ico"))
        add("fonts", "файлы gui (шрифты, иконка)", fonts_ok, "на месте" if fonts_ok else "не найдены в static/")
        jd = self.journal_path.parent
        try:
            jd.mkdir(parents=True, exist_ok=True)
            writable = os.access(jd, os.W_OK)
        except Exception:
            writable = False
        add("journal", "каталог журнала (запись)", writable, str(jd))
        missing = [c["id"] for c in checks if not c["ok"] and c["fixable"]]
        problems = [c["name"] for c in checks if not c["ok"]]
        return {"ok": not problems, "checks": checks, "missing": missing, "problems": problems}

    def install_deps(self) -> dict[str, Any]:
        res = self.deps()
        missing = list(res.get("missing") or [])
        if not missing:
            return {"ok": True, "installed": [], "log": ""}
        pkgs: list[str] = []
        if "httpx" in missing:
            pkgs.append("httpx>=0.27,<1")
        if not pkgs:
            return {"ok": False, "installed": [], "error": "нет автоматически устанавливаемых зависимостей"}
        # Ownership: snapshot installed distributions before pip; after a
        # successful install only the newly appeared ones (httpx + its
        # transitive deps) are recorded as installed by krabiki.  Pre-existing
        # distributions are never marked as krabiki's.
        before = _installed_dist_names()
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-input", *pkgs],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=240,
            )
        except Exception as exc:
            return {"ok": False, "installed": [], "error": str(exc)}
        ok = proc.returncode == 0
        if ok:
            after = _installed_dist_names()
            new_names = sorted(after - before)
            if new_names:
                try:
                    self._record_deps_installed(new_names, pkgs)
                except Exception:
                    pass
        log_text = proc.stdout or ""
        return {"ok": ok, "installed": pkgs if ok else [], "rc": proc.returncode, "log": log_text[-2000:]}

    # -- self-uninstall (section 06) ---------------------------------------
    def _path_size(self, p: Path) -> int:
        try:
            if p.is_file():
                return p.stat().st_size
            total = 0
            for x in p.rglob("*"):
                try:
                    if x.is_file():
                        total += x.stat().st_size
                except OSError:
                    pass
            return total
        except OSError:
            return 0

    def uninstall_plan(self) -> dict[str, Any]:
        root = REPO_ROOT
        home = Path.home()
        items: list[dict[str, Any]] = []

        def add(
            iid: str,
            label: str,
            path: Path | None,
            *,
            note: str = "",
            default: bool = True,
            disabled: bool = False,
            kind: str = "path",
        ) -> None:
            exists = bool(path and path.exists())
            size = self._path_size(path) if (path and path.exists()) else 0
            items.append(
                {
                    "id": iid,
                    "label": label,
                    "path": str(path) if path else "",
                    "kind": kind,
                    "exists": exists,
                    "size": size,
                    "note": note,
                    "default": default,
                    "disabled": disabled,
                }
            )

        add("tokens", "токены и конфиг wanikani (~/.config/wanikani-ru)", home / ".config" / "wanikani-ru",
            note="после удаления отзови personal token в настройках wanikani (вручную)")
        add("journal", "журнал импортов, планы, логи (journal/)", self.journal_path.parent)
        if IS_PROJECT_CHECKOUT:
            # Paths relative to the checkout only make sense inside the checkout.
            add("snapshots", "снимки аккаунта (snapshots/)", root / "snapshots")
            add("raw", "raw-артефакты: словари, правки, QA (raw/)", root / "raw")
            add("sources", "архивы словарей-источников (data/sources/)", root / "data" / "sources")
            add("venv", "виртуальное окружение (.venv/)", root / ".venv")
        add("launchagent", "автозапуск launchd (macos)", home / "Library" / "LaunchAgents" / "ru.krabiki.import.plist")
        try:
            import importlib.metadata as md

            ver = md.version("krabiki")
            items.append(
                {
                    "id": "pip",
                    "label": f"пакет krabiki в pip ({ver})",
                    "path": "",
                    "kind": "pip",
                    "exists": True,
                    "size": 0,
                    "note": "pip uninstall -y krabiki",
                    "default": True,
                }
            )
        except Exception:
            pass

        # -- ownership-aware items: dependencies and python ------------------
        ledger = self._load_ledger()
        installed_dists = _installed_dist_names()
        ledger_deps = ledger.get("deps") if isinstance(ledger.get("deps"), dict) else {}
        owned_deps: set[str] = set()
        for raw_name, entry in ledger_deps.items():
            if not (isinstance(entry, dict) and entry.get("installed_by_krabiki") is True):
                continue
            name = str(raw_name).strip().lower()
            if not name or name not in installed_dists:
                continue  # already uninstalled — nothing to show
            owned_deps.add(name)
            spec = str(entry.get("spec") or "")
            note = f"pip uninstall -y {name}" + (f" · {spec}" if spec else "")
            items.append(
                {
                    "id": f"dep:{name}",
                    "label": f"зависимость {name} (поставлена krabiki)",
                    "path": "",
                    "kind": "pip_dep",
                    "exists": True,
                    "size": 0,
                    "note": note,
                    "default": True,
                    "disabled": False,
                }
            )
        candidate_deps = set(_KNOWN_INSTALLABLE_DEPS) | {
            str(k).strip().lower() for k in ledger_deps
        }
        for name in sorted(installed_dists & candidate_deps):
            if name in owned_deps:
                continue
            entry = None
            for key, value in ledger_deps.items():
                if str(key).strip().lower() == name:
                    entry = value
                    break
            if isinstance(entry, dict) and entry.get("installed_by_krabiki") is True:
                continue
            items.append(
                {
                    "id": f"dep:{name}",
                    "label": f"зависимость {name}",
                    "path": "",
                    "kind": "pip_dep",
                    "exists": True,
                    "size": 0,
                    "note": "стояла до krabiki — не трогаем",
                    "default": False,
                    "disabled": True,
                }
            )
        py = ledger.get("python") if isinstance(ledger.get("python"), dict) else {}
        py_owned = py.get("installed_by_krabiki") is True and bool(py.get("path"))
        if py_owned:
            py_path = Path(str(py.get("path")))
            if py_path.exists():
                items.append(
                    {
                        "id": "python",
                        "label": f"python (поставлен krabiki): {py_path}",
                        "path": str(py_path),
                        "kind": "python",
                        "exists": True,
                        "size": self._path_size(py_path),
                        "note": "удалить только поставленный krabiki python",
                        "default": True,
                        "disabled": False,
                    }
                )
            else:
                items.append(
                    {
                        "id": "python",
                        "label": f"python (поставлен krabiki): {py_path} — уже не найден",
                        "path": str(py_path),
                        "kind": "python",
                        "exists": True,
                        "size": 0,
                        "note": "путь не существует",
                        "default": False,
                        "disabled": True,
                    }
                )
        else:
            items.append(
                {
                    "id": "python",
                    "label": "python не ставился krabiki — не трогаем",
                    "path": "",
                    "kind": "python",
                    "exists": True,
                    "size": 0,
                    "note": "",
                    "default": False,
                    "disabled": True,
                }
            )
        if IS_PROJECT_CHECKOUT:
            add("repo", "папка проекта целиком (репозиторий, датасет, gui, .git)", root,
                note="восстановить будет нельзя; после удаления сервер остановится")
        return {"items": items, "root": str(root)}

    def uninstall(self, body: dict[str, Any]) -> dict[str, Any]:
        if str(body.get("confirm") or "") != "UNINSTALL":
            return {"ok": False, "error": "для самоуничтожения введите confirm=UNINSTALL"}
        ids = [str(x) for x in (body.get("items") or [])]
        plan = {it["id"]: it for it in self.uninstall_plan()["items"]}
        # Snapshot the ledger before deleting anything: the "tokens" item may
        # remove the config dir where the ledger lives.
        ledger = self._load_ledger()
        ledger_deps = ledger.get("deps") if isinstance(ledger.get("deps"), dict) else {}
        removed: list[str] = []
        errors: list[str] = []
        stop = False
        tokens_removed = False

        def save_ledger_if_possible() -> None:
            if tokens_removed:
                return
            try:
                self._save_ledger(ledger)
            except Exception as exc:
                errors.append(f"не удалось обновить krabiki-installed.json: {exc}")

        for iid in ids:
            it = plan.get(iid)
            if iid == "python":
                py = ledger.get("python") if isinstance(ledger.get("python"), dict) else {}
                py_owned = py.get("installed_by_krabiki") is True and bool(py.get("path"))
                if not py_owned:
                    errors.append("python: отказано: не krabiki ставил")
                    continue
                ledger_path_str = str(py.get("path"))
                if it is not None:
                    if it.get("disabled") or it.get("kind") != "python":
                        errors.append("python: отказано: не krabiki ставил")
                        continue
                    if it.get("path") and it.get("path") != ledger_path_str:
                        errors.append("python: отказано — путь не совпадает с учётом владения")
                        continue
                p = Path(ledger_path_str)
                # The path is ledger-owned and must equal the recorded path
                # (checked above); the GUI may itself run from this portable
                # Python (launchers), so the "current interpreter" guard is
                # relaxed here.
                reason = _python_path_guard(p, allow_current=True)
                if reason:
                    errors.append(f"python: отказано — {reason}: {p}")
                    continue
                if not p.exists():
                    # Already gone (e.g. the tokens/config item removed
                    # ~/.config/wanikani-ru together with its python/ child).
                    continue
                try:
                    if p.is_dir():
                        shutil.rmtree(p)
                    else:
                        p.unlink()
                    removed.append(it["label"] if it is not None else f"python ({p})")
                    ledger["python"] = {"installed_by_krabiki": False}
                    save_ledger_if_possible()
                except Exception as exc:
                    errors.append(f"python: {exc}")
                continue
            if iid.startswith("dep:"):
                name = iid.split(":", 1)[1].strip().lower()
                key_found = None
                entry = None
                for key, value in ledger_deps.items():
                    if str(key).strip().lower() == name:
                        key_found = key
                        entry = value
                        break
                if not (isinstance(entry, dict) and entry.get("installed_by_krabiki") is True):
                    errors.append(f"зависимость {name}: отказано: не krabiki ставил")
                    continue
                try:
                    proc = subprocess.run(
                        [sys.executable, "-m", "pip", "uninstall", "-y", name],
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120,
                    )
                except Exception as exc:
                    errors.append(f"зависимость {name}: {exc}")
                    continue
                if proc.returncode == 0:
                    removed.append(it["label"] if it is not None else f"зависимость {name}")
                    if key_found is not None:
                        ledger_deps.pop(key_found, None)
                    save_ledger_if_possible()
                else:
                    errors.append(f"зависимость {name}: pip rc={proc.returncode}")
                continue
            if not it or not it.get("exists") or it.get("disabled"):
                continue
            try:
                if it["kind"] == "pip":
                    proc = subprocess.run(
                        [sys.executable, "-m", "pip", "uninstall", "-y", "krabiki"],
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120,
                    )
                    if proc.returncode == 0:
                        removed.append(it["label"])
                    else:
                        errors.append(f"{it['label']}: pip rc={proc.returncode}")
                    continue
                p = Path(it["path"])
                if iid == "repo" and not _looks_like_project_root(p):
                    # Hard guard: never rmtree a directory that is not the krabiki checkout.
                    errors.append(f"{it['label']}: отказано — {p} не похож на корень проекта")
                    continue
                if iid == "launchagent" and sys.platform == "darwin":
                    try:
                        subprocess.run(
                            ["launchctl", "bootout", f"gui/{os.getuid()}/ru.krabiki.import"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
                        )
                    except Exception:
                        pass
                if p.is_dir():
                    shutil.rmtree(p)
                elif p.exists():
                    p.unlink()
                removed.append(it["label"])
                if iid == "tokens":
                    tokens_removed = True
                if iid == "repo":
                    stop = True
            except Exception as exc:
                errors.append(f"{it['label']}: {exc}")
        if stop:
            threading.Timer(1.2, lambda: os._exit(0)).start()
        return {
            "ok": not errors,
            "removed": removed,
            "errors": errors,
            "stopped": stop,
            "reminder": "отзовите personal api token в настройках wanikani (settings → api tokens → revoke)",
        }


# ---------------------------------------------------------------------------------
# HTTP layer
# ---------------------------------------------------------------------------------


class _Handler(BaseHTTPRequestHandler):
    server_version = "krabiki-gui/1.0"
    sys_version = ""  # do not advertise the Python version

    def log_message(self, fmt: str, *args: Any) -> None:  # privacy: no request logs
        return

    @property
    def st(self) -> GuiState:
        return self.server.state  # type: ignore[attr-defined]

    # -- plumbing ----------------------------------------------------------
    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        # The page is fully self-contained (inline style/script, local fonts,
        # same-origin fetch); forbid embedding and any other network origin.
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
            "font-src 'self'; img-src 'self' data:; connect-src 'self'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.end_headers()
        try:
            self.wfile.write(body)
        except BrokenPipeError:
            pass

    def _json(self, payload: Any, status: int = 200) -> None:
        self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _server_port(self) -> int:
        return int(self.server.server_address[1])  # type: ignore[attr-defined]

    def _host_ok(self) -> bool:
        """Exact loopback Host check (port included) — resistant to DNS rebinding."""
        host = (self.headers.get("Host") or "").strip().lower()
        if not host:
            return False
        try:
            parsed = urlparse("http://" + host)
            hostname = parsed.hostname
            port = parsed.port
        except ValueError:
            return False
        if hostname not in ALLOWED_HOSTNAMES:
            return False
        if port is None:
            port = 80
        return int(port) == self._server_port()

    def _origin_ok(self) -> bool:
        """Exact same-origin check: only http://{loopback}:{this port}."""
        origin = self.headers.get("Origin")
        if not origin:
            return True
        try:
            parsed = urlparse(origin)
            hostname = parsed.hostname
            port = parsed.port
        except ValueError:
            return False
        if parsed.scheme != "http" or hostname not in ALLOWED_HOSTNAMES:
            return False
        if port is None:
            port = 80
        return int(port) == self._server_port()

    def _auth(self) -> bool:
        if not self._host_ok() or not self._origin_ok():
            self._json({"error": "forbidden"}, 403)
            return False
        supplied = self.headers.get("X-Krabiki-Token") or ""
        if not hmac.compare_digest(supplied, self.st.session):
            self._json({"error": "unauthorized"}, 403)
            return False
        return True

    def _body(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return {}
        if length <= 0 or length > 100_000:
            return {}
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return {}
        return data if isinstance(data, dict) else {}

    # -- GET ---------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/":
            if not self._host_ok():
                self._json({"error": "forbidden"}, 403)
                return
            page = _PAGE.replace("__SESSION__", self.st.session).encode("utf-8")
            self._send(200, page, "text/html; charset=utf-8")
            return
        if path in ("/favicon.ico", "/favicon.svg"):
            if not self._host_ok():
                self._json({"error": "forbidden"}, 403)
                return
            fname = "favicon.ico" if path.endswith(".ico") else "favicon.svg"
            ctype = "image/x-icon" if fname.endswith(".ico") else "image/svg+xml"
            fpath = Path(__file__).resolve().parent / "static" / fname
            try:
                fdata = fpath.read_bytes()
            except OSError:
                self._json({"error": "not found"}, 404)
                return
            self._send(200, fdata, ctype)
            return
        if path.startswith("/font/"):
            if not self._host_ok():
                self._json({"error": "forbidden"}, 403)
                return
            name = path.rsplit("/", 1)[-1]
            if name not in ("Nosutaru.woff2", "EpilepsySans.woff2", "EpilepsySansBold.woff2"):
                self._json({"error": "not found"}, 404)
                return
            font_path = Path(__file__).resolve().parent / "static" / name
            try:
                data = font_path.read_bytes()
            except OSError:
                self._json({"error": "not found"}, 404)
                return
            self._send(200, data, "font/woff2")
            return
        if path.startswith("/api/"):
            if not self._auth():
                return
            try:
                if path == "/api/state":
                    self._json(self.st.state_snapshot())
                elif path == "/api/progress":
                    self._json(self.st.progress())
                elif path == "/api/dry-run-status":
                    self._json(self.st.dry_run_status())
                elif path == "/api/ticker":
                    self._json(self.st.ticker())
                elif path == "/api/diagnostics":
                    self._json(self.st.diagnostics())
                elif path == "/api/deps":
                    self._json(self.st.deps())
                elif path == "/api/uninstall":
                    self._json(self.st.uninstall_plan())
                else:
                    self._json({"error": "not found"}, 404)
            except Exception as exc:  # pragma: no cover - defensive
                self._json({"error": str(exc)}, 500)
            return
        self._json({"error": "not found"}, 404)

    # -- POST --------------------------------------------------------------
    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if not path.startswith("/api/"):
            self._json({"error": "not found"}, 404)
            return
        if not self._auth():
            return
        body = self._body()
        try:
            if path == "/api/token":
                self._json(self.st.save_token(body))
            elif path == "/api/check":
                self._json(self.st.check())
            elif path == "/api/dry-run":
                self._json(self.st.dry_run(body))
            elif path == "/api/apply":
                self._json(self.st.start_apply(body))
            elif path == "/api/pause":
                self._json(self.st.pause())
            elif path == "/api/continue":
                self._json(self.st.continue_())
            elif path == "/api/keep-awake":
                self._json(self.st.set_keep_awake(body))
            elif path == "/api/verify":
                self._json(self.st.verify(body))
            elif path == "/api/rollback":
                self._json(self.st.start_rollback(body))
            elif path == "/api/deps/install":
                self._json(self.st.install_deps())
            elif path == "/api/uninstall":
                self._json(self.st.uninstall(body))
            else:
                self._json({"error": "not found"}, 404)
        except Exception as exc:
            self._json({"ok": False, "error": str(exc)}, 500)


def run_gui(
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    dataset: str | None = None,
    journal: str | None = None,
    token_file: str | None = None,
    open_browser: bool = True,
) -> int:
    if host not in ("127.0.0.1", "localhost", "::1"):
        print("krabiki gui: only loopback hosts are allowed (127.0.0.1 / localhost / ::1)", file=sys.stderr)
        return 2
    dataset_path = Path(dataset).expanduser() if dataset else (REPO_ROOT / "dataset.json")
    journal_path = Path(journal).expanduser() if journal else Path("journal") / "write-journal.sqlite"
    token_path = Path(token_file).expanduser() if token_file else DEFAULT_WRITE_TOKEN_PATH
    state = GuiState(
        dataset_path=dataset_path,
        journal_path=journal_path,
        token_path=token_path,
        host=host,
        port=port,
        session=secrets.token_urlsafe(24),
    )
    server_cls: type[ThreadingHTTPServer] = ThreadingHTTPServer
    if host == "::1":
        class _IPv6Server(ThreadingHTTPServer):
            address_family = socket.AF_INET6

        server_cls = _IPv6Server
    try:
        server = server_cls((host, port), _Handler)
    except OSError as exc:
        print(
            f"krabiki gui: не удалось занять {host}:{port} ({exc}); попробуй --port {port + 1}",
            file=sys.stderr,
        )
        return 1
    server.state = state  # type: ignore[attr-defined]
    actual_port = int(server.server_address[1])
    url_host = f"[{host}]" if host == "::1" else host
    url = f"http://{url_host}:{actual_port}/"
    print(f"krabiki GUI: {url}")
    print("Только loopback; наружу — только WaniKani API. Ctrl+C — остановить.")
    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


from .gui_page import PAGE as _PAGE  # noqa: E402
