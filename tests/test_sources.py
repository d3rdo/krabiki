"""Tests for source lock helpers (T1.6)."""

from __future__ import annotations

import json

from krabiki.sources import check_lock, sha256_bytes


def test_sha256_bytes():
    assert sha256_bytes(b"") == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    assert sha256_bytes(b"abc").startswith("ba7816bf")


def test_check_lock_detects_match_and_mismatch(tmp_path):
    data = tmp_path / "sample.bin"
    data.write_bytes(b"hello")
    digest = sha256_bytes(b"hello")
    lock = {"sources": {"sample": {"file": "data/sources/sample.bin", "sha256": digest}}}
    lock_path = tmp_path / "sources.lock.json"
    lock_path.write_text(json.dumps(lock), encoding="utf-8")
    assert check_lock(tmp_path, lock_path) == []

    lock["sources"]["sample"]["sha256"] = "0" * 64
    lock_path.write_text(json.dumps(lock), encoding="utf-8")
    problems = check_lock(tmp_path, lock_path)
    assert len(problems) == 1
    assert "mismatch" in problems[0]

    (tmp_path / "sample.bin").unlink()
    problems = check_lock(tmp_path, lock_path)
    assert "missing" in problems[0]
