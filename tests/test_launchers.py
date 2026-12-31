"""Python-less launchers (krabiki.sh/.command/.bat/.ps1) and krabiki.bootstrap helpers."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from krabiki import bootstrap
from krabiki import gui

ROOT = Path(__file__).resolve().parents[1]

# Pinned portable CPython (python-build-standalone 20261215, CPython 3.12.16).
PINS = {
    "aarch64-apple-darwin": "8f49cf65aeaf5f9e412ba809c8fd298bdd062e51995dcbe68fc566d70495ead4",
    "x86_64-apple-darwin": "b97d29d167d50b9e266b853edfcf8a2ff7923fb063cdf72c7e8f62e4ea9fc2f6",
    "x86_64-unknown-linux-gnu": "bcf13b51a5db1de95ae4e72498c0d46f14dd79a7fee55b58cb7f4166687b9093",
    "aarch64-unknown-linux-gnu": "71bdb4f0109369e12e46517eaf12b0b665164afa7742845e7bca9344ae66e7ae",
    "x86_64-pc-windows-msvc": "b5bd28026facbca690b9bd546d98e638a1fa9351298de0896f0d31073c4e7a81",
    "aarch64-pc-windows-msvc": "a842b95eceea309be6ab2bafc75c53babf777b8a587ea77d972bca227305e64c",
}


def test_launcher_files_exist_and_are_executable():
    for name in ("krabiki.sh", "krabiki.command", "krabiki.bat", "krabiki.ps1"):
        assert (ROOT / name).is_file(), name
    for name in ("krabiki.sh", "krabiki.command"):
        assert os.access(ROOT / name, os.X_OK), name
    bat = (ROOT / "krabiki.bat").read_text(encoding="utf-8")
    assert "krabiki.ps1" in bat and "ExecutionPolicy Bypass" in bat
    cmd = (ROOT / "krabiki.command").read_text(encoding="utf-8")
    assert "krabiki.sh" in cmd


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")
def test_launcher_shell_syntax():
    for name in ("krabiki.sh", "krabiki.command"):
        proc = subprocess.run(["bash", "-n", str(ROOT / name)], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr


def test_launchers_pin_the_same_portable_python_hashes():
    sh = (ROOT / "krabiki.sh").read_text(encoding="utf-8")
    ps1 = (ROOT / "krabiki.ps1").read_text(encoding="utf-8")
    unix_triples = (
        "aarch64-apple-darwin",
        "x86_64-apple-darwin",
        "x86_64-unknown-linux-gnu",
        "aarch64-unknown-linux-gnu",
    )
    win_triples = ("x86_64-pc-windows-msvc", "aarch64-pc-windows-msvc")
    for triple in unix_triples:
        assert PINS[triple] in sh, f"{triple} sha missing in krabiki.sh"
        assert f"-{triple}-install_only.tar.gz" in sh
    for triple in win_triples:
        assert PINS[triple] in ps1, f"{triple} sha missing in krabiki.ps1"
        assert f"-{triple}-install_only.tar.gz" in ps1
    for text in (sh, ps1):
        assert "20261215" in text and "3.12.16" in text
        assert "python-build-standalone/releases/download" in text
        assert "record-python" in text and "ensure-httpx" in text
        assert "krabiki.cli gui" in text


def test_launchers_verify_sha256_and_use_ledger():
    sh = (ROOT / "krabiki.sh").read_text(encoding="utf-8")
    ps1 = (ROOT / "krabiki.ps1").read_text(encoding="utf-8")
    assert "shasum -a 256" in sh and "sha256sum" in sh
    assert "sha256" in sh  # mismatch message
    assert "Get-FileHash" in ps1
    assert "krabiki-installed.json" in sh and "krabiki-installed.json" in ps1
    # never marks a pre-existing interpreter as krabiki-owned: record-python is
    # called only in the "downloaded portable python" branch
    assert sh.count("-m krabiki.bootstrap record-python") == 1
    assert ps1.count("-m krabiki.bootstrap record-python") == 1


# -- bootstrap.record_python ---------------------------------------------------


def test_record_python_writes_0600_ledger_and_merges(tmp_path):
    ledger = tmp_path / "cfg" / "krabiki-installed.json"
    ledger.parent.mkdir(parents=True)
    ledger.write_text(json.dumps({"version": 1, "deps": {"httpx": {"installed_by_krabiki": True}}}), encoding="utf-8")
    py_dir = tmp_path / "py"
    py_dir.mkdir()
    entry = bootstrap.record_python(py_dir, ledger_path=ledger, version="3.12.16", now="2026-12-31T18:00:00Z")
    assert entry["installed_by_krabiki"] is True
    assert entry["path"] == str(py_dir.resolve())
    assert entry["version"] == "3.12.16" and entry["installed_at"] == "2026-12-31T18:00:00Z"
    data = json.loads(ledger.read_text(encoding="utf-8"))
    assert data["python"]["installed_by_krabiki"] is True and data["python"]["path"] == str(py_dir.resolve())
    assert "httpx" in data["deps"]  # existing deps kept
    assert (ledger.stat().st_mode & 0o777) == 0o600


def test_record_python_tolerates_corrupt_ledger(tmp_path):
    ledger = tmp_path / "krabiki-installed.json"
    ledger.write_text("{broken", encoding="utf-8")
    bootstrap.record_python(tmp_path / "py", ledger_path=ledger, version="3.12.16")
    data = json.loads(ledger.read_text(encoding="utf-8"))
    assert data["python"]["installed_by_krabiki"] is True
    assert data["version"] == 1 and data["deps"] == {}


def test_bootstrap_cli_record_python(tmp_path, capsys):
    ledger = tmp_path / "l" / "krabiki-installed.json"
    rc = bootstrap.main(["record-python", str(tmp_path / "py"), "--ledger", str(ledger), "--version", "3.12.16"])
    assert rc == 0
    assert json.loads(capsys.readouterr().out)["installed_by_krabiki"] is True
    assert json.loads(ledger.read_text(encoding="utf-8"))["python"]["path"] == str((tmp_path / "py").resolve())


# -- bootstrap.ensure_httpx ----------------------------------------------------


def test_ensure_httpx_skips_when_already_importable(tmp_path, monkeypatch):
    monkeypatch.setattr(bootstrap, "_has_httpx", lambda: True)

    def forbidden(*_a, **_k):
        raise AssertionError("pip must not run when httpx is importable")

    res = bootstrap.ensure_httpx(ledger_path=tmp_path / "k.json", runner=forbidden)
    assert res == {"ok": True, "changed": False}
    assert not (tmp_path / "k.json").exists()


def test_ensure_httpx_installs_and_records_only_new_dists(tmp_path, monkeypatch):
    state = {"httpx": False}
    monkeypatch.setattr(bootstrap, "_has_httpx", lambda: state["httpx"])
    dists = ["pip", "setuptools"]
    monkeypatch.setattr(bootstrap, "installed_dist_names", lambda: set(dists))
    calls = []

    def runner(cmd, **kwargs):
        calls.append(cmd)
        # first attempt (--user) fails on an externally-managed python, plain succeeds
        if "--user" in cmd:
            return SimpleNamespace(returncode=1, stdout="externally-managed-environment")
        dists.extend(["httpx", "httpcore", "h11", "anyio", "certifi", "idna", "sniffio"])
        state["httpx"] = True
        return SimpleNamespace(returncode=0, stdout="Successfully installed httpx")

    ledger = tmp_path / "krabiki-installed.json"
    ledger.write_text(json.dumps({"version": 1, "python": {"installed_by_krabiki": False}, "deps": {"pip": {"installed_by_krabiki": True}}}), encoding="utf-8")
    res = bootstrap.ensure_httpx(ledger_path=ledger, runner=runner, now="2026-12-31T18:00:00Z")
    assert res["ok"] is True and res["changed"] is True
    assert res["installed"] == ["anyio", "certifi", "h11", "httpcore", "httpx", "idna", "sniffio"]
    assert all("httpx>=0.27,<1" in c for c in calls)
    data = json.loads(ledger.read_text(encoding="utf-8"))
    assert data["deps"]["httpx"]["installed_by_krabiki"] is True
    assert data["deps"]["httpx"]["spec"] == "httpx>=0.27,<1"
    assert data["deps"]["anyio"]["installed_by_krabiki"] is True
    assert "setuptools" not in data["deps"]  # pre-existing dists are never marked owned
    assert data["deps"]["pip"] == {"installed_by_krabiki": True}  # untouched


def test_ensure_httpx_failure_returns_not_ok(tmp_path, monkeypatch):
    monkeypatch.setattr(bootstrap, "_has_httpx", lambda: False)
    monkeypatch.setattr(bootstrap, "installed_dist_names", lambda: {"pip"})

    def runner(cmd, **kwargs):
        return SimpleNamespace(returncode=1, stdout="no network")

    res = bootstrap.ensure_httpx(ledger_path=tmp_path / "k.json", runner=runner)
    assert res["ok"] is False and res["changed"] is False and "no network" in res["output"]
    assert not (tmp_path / "k.json").exists()


def test_bootstrap_cli_ensure_httpx_exit_code(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(bootstrap, "_has_httpx", lambda: True)
    assert bootstrap.main(["ensure-httpx", "--ledger", str(tmp_path / "k.json")]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True


# -- gui guard for a krabiki-owned portable python ------------------------------


def test_python_path_guard_allows_owned_current_interpreter_when_asked():
    assert gui._python_path_guard(Path(sys.prefix)) is not None
    assert gui._python_path_guard(Path(sys.prefix), allow_current=True) is None
    assert gui._python_path_guard(Path(sys.executable), allow_current=True) is None
    # root/home/relative are still refused even with allow_current
    for bad in (Path("/"), Path.home(), Path("rel/python")):
        assert gui._python_path_guard(bad, allow_current=True), bad
