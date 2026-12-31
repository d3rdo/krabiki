"""Local SQLite journal and process lock for write operations (report §9.3).

The journal is **private local data** and must live outside git (``journal/``
and ``*.sqlite`` are in ``.gitignore``).  It stores the original arrays,
notes, planned targets and confirmed results so that a run can be resumed,
reconciled or rolled back.

Item lifecycle::

    pending ──► applied
       │
       ├──► error     (401/403/404/422/unexpected response; never auto-retried)
       ├──► conflict  (live state changed externally)
       └──► pending   (timeout/5xx: outcome unknown until a fresh GET reconciles)
"""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

try:  # POSIX
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]

try:  # Windows
    import msvcrt
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore[assignment]

STATUSES = ("pending", "applied", "error", "conflict", "skipped")


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_run_id(mode: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{mode}-{stamp}-{uuid.uuid4().hex[:6]}"


_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    mode TEXT NOT NULL,
    account_id TEXT,
    dataset_version TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    params_json TEXT,
    summary_json TEXT
);
CREATE TABLE IF NOT EXISTS items (
    run_id TEXT NOT NULL,
    subject_id INTEGER NOT NULL,
    material_id INTEGER,
    op TEXT NOT NULL,
    status TEXT NOT NULL,
    before_json TEXT,
    desired_json TEXT,
    target_json TEXT,
    after_json TEXT,
    before_updated_at TEXT,
    after_updated_at TEXT,
    error TEXT,
    http_status INTEGER,
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (run_id, subject_id)
);
CREATE INDEX IF NOT EXISTS idx_items_status ON items(status);
"""


def _dumps(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _loads(value: str | None) -> Any:
    if value is None:
        return None
    return json.loads(value)


def _item_from_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "run_id": row["run_id"],
        "subject_id": row["subject_id"],
        "material_id": row["material_id"],
        "op": row["op"],
        "status": row["status"],
        "before": _loads(row["before_json"]),
        "desired": _loads(row["desired_json"]),
        "target": _loads(row["target_json"]),
        "after": _loads(row["after_json"]),
        "before_updated_at": row["before_updated_at"],
        "after_updated_at": row["after_updated_at"],
        "error": row["error"],
        "http_status": row["http_status"],
        "attempts": row["attempts"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _run_from_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "run_id": row["run_id"],
        "mode": row["mode"],
        "account_id": row["account_id"],
        "dataset_version": row["dataset_version"],
        "created_at": row["created_at"],
        "finished_at": row["finished_at"],
        "status": row["status"],
        "params": _loads(row["params_json"]),
        "summary": _loads(row["summary_json"]),
    }


class Journal:
    """SQLite journal.  Every mutating method commits immediately."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path).expanduser()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Create the journal file 0600 *before* SQLite opens it: the journal
        # holds private data (notes, synonyms, account id) and must never
        # exist with default-umask permissions, even for a moment.
        if not self.path.exists():
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT, 0o600)
            os.close(fd)
        try:
            self.path.chmod(0o600)
        except OSError:
            pass
        self._db = sqlite3.connect(self.path)
        self._db.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self._db.executescript(_SCHEMA)
        self._db.commit()

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> "Journal":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- meta --------------------------------------------------------------

    def set_meta(self, key: str, value: str) -> None:
        self._db.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value)),
        )
        self._db.commit()

    def get_meta(self, key: str, default: str | None = None) -> str | None:
        row = self._db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    # -- runs --------------------------------------------------------------

    def create_run(
        self,
        run_id: str,
        mode: str,
        *,
        account_id: str | None = None,
        dataset_version: str | None = None,
        params: Any = None,
        status: str = "running",
    ) -> str:
        self._db.execute(
            "INSERT INTO runs(run_id, mode, account_id, dataset_version, created_at, status, params_json) "
            "VALUES(?, ?, ?, ?, ?, ?, ?)",
            (run_id, mode, account_id, dataset_version, utc_now(), status, _dumps(params)),
        )
        self._db.commit()
        return run_id

    def finish_run(self, run_id: str, status: str, summary: Any = None) -> None:
        self._db.execute(
            "UPDATE runs SET status = ?, finished_at = ?, summary_json = ? WHERE run_id = ?",
            (status, utc_now(), _dumps(summary), run_id),
        )
        self._db.commit()

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        row = self._db.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        return _run_from_row(row) if row else None

    def list_runs(self) -> list[dict[str, Any]]:
        rows = self._db.execute("SELECT * FROM runs ORDER BY created_at, run_id").fetchall()
        return [_run_from_row(r) for r in rows]

    # -- items -------------------------------------------------------------

    def add_item(
        self,
        run_id: str,
        subject_id: int,
        *,
        op: str,
        before: dict[str, Any] | None,
        target: list[str],
        desired: list[str] | None = None,
        material_id: int | None = None,
        status: str = "pending",
    ) -> None:
        now = utc_now()
        before = before or {}
        if material_id is None:
            material_id = before.get("material_id")
        self._db.execute(
            "INSERT INTO items(run_id, subject_id, material_id, op, status, before_json, desired_json, "
            "target_json, before_updated_at, attempts, created_at, updated_at) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)",
            (
                run_id,
                int(subject_id),
                material_id,
                op,
                status,
                _dumps(before),
                _dumps(list(desired) if desired is not None else None),
                _dumps(list(target)),
                before.get("data_updated_at"),
                now,
                now,
            ),
        )
        self._db.commit()

    def get_item(self, run_id: str, subject_id: int) -> dict[str, Any] | None:
        row = self._db.execute(
            "SELECT * FROM items WHERE run_id = ? AND subject_id = ?", (run_id, int(subject_id))
        ).fetchone()
        return _item_from_row(row) if row else None

    def list_items(
        self, run_id: str, *, status: str | None = None, op: str | None = None
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM items WHERE run_id = ?"
        args: list[Any] = [run_id]
        if status is not None:
            sql += " AND status = ?"
            args.append(status)
        if op is not None:
            sql += " AND op = ?"
            args.append(op)
        sql += " ORDER BY subject_id"
        return [_item_from_row(r) for r in self._db.execute(sql, args).fetchall()]

    def pending_items(self, run_id: str | None = None) -> list[dict[str, Any]]:
        if run_id is None:
            rows = self._db.execute(
                "SELECT * FROM items WHERE status = 'pending' ORDER BY run_id, subject_id"
            ).fetchall()
        else:
            rows = self._db.execute(
                "SELECT * FROM items WHERE run_id = ? AND status = 'pending' ORDER BY subject_id",
                (run_id,),
            ).fetchall()
        return [_item_from_row(r) for r in rows]

    def increment_attempts(self, run_id: str, subject_id: int) -> int:
        self._db.execute(
            "UPDATE items SET attempts = attempts + 1, updated_at = ? "
            "WHERE run_id = ? AND subject_id = ?",
            (utc_now(), run_id, int(subject_id)),
        )
        self._db.commit()
        row = self._db.execute(
            "SELECT attempts FROM items WHERE run_id = ? AND subject_id = ?",
            (run_id, int(subject_id)),
        ).fetchone()
        return int(row["attempts"]) if row else 0

    def mark_applied(
        self,
        run_id: str,
        subject_id: int,
        *,
        after: dict[str, Any] | None,
        after_updated_at: str | None = None,
        material_id: int | None = None,
        note: str | None = None,
    ) -> None:
        after = after or {}
        if after_updated_at is None:
            after_updated_at = after.get("data_updated_at")
        self._db.execute(
            "UPDATE items SET status = 'applied', after_json = ?, after_updated_at = ?, "
            "material_id = COALESCE(?, material_id), error = ?, updated_at = ? "
            "WHERE run_id = ? AND subject_id = ?",
            (
                _dumps(after),
                after_updated_at,
                material_id if material_id is not None else after.get("material_id"),
                note,
                utc_now(),
                run_id,
                int(subject_id),
            ),
        )
        self._db.commit()

    def mark_error(
        self,
        run_id: str,
        subject_id: int,
        *,
        error: str,
        http_status: int | None = None,
        after: dict[str, Any] | None = None,
    ) -> None:
        self._db.execute(
            "UPDATE items SET status = 'error', error = ?, http_status = ?, "
            "after_json = COALESCE(?, after_json), updated_at = ? "
            "WHERE run_id = ? AND subject_id = ?",
            (error, http_status, _dumps(after), utc_now(), run_id, int(subject_id)),
        )
        self._db.commit()

    def mark_conflict(
        self,
        run_id: str,
        subject_id: int,
        *,
        error: str,
        after: dict[str, Any] | None = None,
        http_status: int | None = None,
    ) -> None:
        self._db.execute(
            "UPDATE items SET status = 'conflict', error = ?, http_status = ?, "
            "after_json = COALESCE(?, after_json), updated_at = ? "
            "WHERE run_id = ? AND subject_id = ?",
            (error, http_status, _dumps(after), utc_now(), run_id, int(subject_id)),
        )
        self._db.commit()

    def mark_skipped(
        self,
        run_id: str,
        subject_id: int,
        *,
        error: str | None = None,
        after: dict[str, Any] | None = None,
    ) -> None:
        self._db.execute(
            "UPDATE items SET status = 'skipped', error = ?, after_json = COALESCE(?, after_json), "
            "updated_at = ? WHERE run_id = ? AND subject_id = ?",
            (error, _dumps(after), utc_now(), run_id, int(subject_id)),
        )
        self._db.commit()

    def mark_pending_error(
        self, run_id: str, subject_id: int, *, error: str, http_status: int | None = None
    ) -> None:
        """Keep the item ``pending`` (outcome unknown / safe to retry) with a note."""
        self._db.execute(
            "UPDATE items SET status = 'pending', error = ?, http_status = COALESCE(?, http_status), "
            "updated_at = ? WHERE run_id = ? AND subject_id = ?",
            (error, http_status, utc_now(), run_id, int(subject_id)),
        )
        self._db.commit()

    def set_pending(self, run_id: str, subject_id: int, *, error: str | None = None) -> None:
        """Force an item back to ``pending`` (resume / simulated crash tests)."""
        self._db.execute(
            "UPDATE items SET status = 'pending', error = ?, updated_at = ? "
            "WHERE run_id = ? AND subject_id = ?",
            (error, utc_now(), run_id, int(subject_id)),
        )
        self._db.commit()

    def delete_run(self, run_id: str) -> None:
        """Remove a run and its items (tests / abandoned dry runs only)."""
        self._db.execute("DELETE FROM items WHERE run_id = ?", (run_id,))
        self._db.execute("DELETE FROM runs WHERE run_id = ?", (run_id,))
        self._db.commit()


# -- lock -------------------------------------------------------------------------


class JournalLockError(RuntimeError):
    """Another write operation holds the lock."""


def _is_windows() -> bool:
    """Platform switch kept as a function so tests can exercise both branches."""
    return os.name == "nt"


class JournalLock:
    """Exclusive non-blocking lock: one writer per account/journal.

    POSIX uses ``fcntl.flock(LOCK_EX | LOCK_NB)``; Windows uses
    ``msvcrt.locking(LK_NBLCK)`` on one byte at offset 0 of the lock file.
    Both backends expose the same contract: a second holder raises
    :class:`JournalLockError` and ``release()`` frees the lock.
    """

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path).expanduser()
        self._fh: Any = None
        self._backend: str | None = None

    def acquire(self) -> "JournalLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600)
        fh = os.fdopen(fd, "a+", encoding="utf-8")
        windows = _is_windows()
        try:
            if windows:
                if msvcrt is None:  # pragma: no cover - only on broken Python builds
                    raise JournalLockError("msvcrt is not available on this platform")
                # msvcrt.locking locks a byte range from the current position;
                # the file must contain at least one byte.
                fh.seek(0, os.SEEK_END)
                if fh.tell() == 0:
                    fh.write("\n")
                    fh.flush()
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                # Keep the locked first byte stable; append pid/time after it.
                fh.seek(0, os.SEEK_END)
                fh.write(f"{os.getpid()} {utc_now()}\n")
                fh.flush()
            else:
                if fcntl is None:  # pragma: no cover - only on broken Python builds
                    raise JournalLockError("fcntl is not available on this platform")
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                fh.seek(0)
                fh.truncate()
                fh.write(f"{os.getpid()} {utc_now()}\n")
                fh.flush()
        except JournalLockError:
            fh.close()
            raise
        except OSError:
            fh.close()
            raise JournalLockError(
                f"Another write operation is already running (lock: {self.path})"
            ) from None
        try:
            self.path.chmod(0o600)
        except OSError:
            pass
        self._fh = fh
        self._backend = "windows" if windows else "posix"
        return self

    def release(self) -> None:
        if self._fh is not None:
            fh = self._fh
            backend = self._backend
            self._fh = None
            self._backend = None
            try:
                if backend == "windows":
                    if msvcrt is not None:
                        fh.seek(0)
                        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                elif fcntl is not None:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            finally:
                fh.close()

    def __enter__(self) -> "JournalLock":
        return self.acquire()

    def __exit__(self, *exc: object) -> None:
        self.release()


def iter_item_rows(journal: Journal, run_id: str) -> Iterator[dict[str, Any]]:
    """Convenience iterator over a run's items (kept for API symmetry)."""
    yield from journal.list_items(run_id)
