"""Windows JournalLock adapter (msvcrt.locking) contract and real Windows path."""

from __future__ import annotations

import os

import pytest

import krabiki.journal as journal_mod
from krabiki.journal import JournalLock, JournalLockError


class FakeMsvcrt:
    LK_NBLCK = 2
    LK_UNLCK = 0

    def __init__(self):
        self.locked: set[int] = set()
        self.calls: list[tuple[int, int]] = []

    def locking(self, fd: int, mode: int, nbytes: int) -> None:
        st = os.fstat(fd)
        key = (st.st_dev, st.st_ino)
        self.calls.append((mode, fd))
        if mode == self.LK_NBLCK:
            if key in self.locked:
                raise OSError("region locked")
            self.locked.add(key)
        elif mode == self.LK_UNLCK:
            self.locked.discard(key)


def test_windows_adapter_blocks_second_holder_and_releases(tmp_path, monkeypatch):
    fake_msvcrt = FakeMsvcrt()
    monkeypatch.setattr(journal_mod, "_is_windows", lambda: True)
    monkeypatch.setattr(journal_mod, "msvcrt", fake_msvcrt)
    lock_path = tmp_path / "write.lock"

    first = JournalLock(lock_path).acquire()
    assert first._backend == "windows"
    assert lock_path.exists() and lock_path.stat().st_size >= 1
    try:
        with pytest.raises(JournalLockError):
            JournalLock(lock_path).acquire()
    finally:
        first.release()
    assert fake_msvcrt.locked == set()
    # Lock is released: a second holder can acquire and release it.
    second = JournalLock(lock_path).acquire()
    assert second._backend == "windows"
    second.release()
    assert fake_msvcrt.locked == set()
    assert any(mode == fake_msvcrt.LK_NBLCK for mode, _ in fake_msvcrt.calls)
    assert any(mode == fake_msvcrt.LK_UNLCK for mode, _ in fake_msvcrt.calls)


def test_windows_adapter_creates_nonempty_lock_file(tmp_path, monkeypatch):
    fake_msvcrt = FakeMsvcrt()
    monkeypatch.setattr(journal_mod, "_is_windows", lambda: True)
    monkeypatch.setattr(journal_mod, "msvcrt", fake_msvcrt)
    lock_path = tmp_path / "empty.lock"
    lock_path.write_text("", encoding="utf-8")
    with JournalLock(lock_path):
        assert lock_path.stat().st_size >= 1
    with JournalLock(lock_path) as lock:
        assert lock._backend == "windows"


def test_windows_real_msvcrt_lock_when_on_windows(tmp_path):
    if os.name != "nt":
        return
    lock_path = tmp_path / "win.lock"
    first = JournalLock(lock_path).acquire()
    try:
        with pytest.raises(JournalLockError):
            JournalLock(lock_path).acquire()
    finally:
        first.release()
    second = JournalLock(lock_path).acquire()
    second.release()
