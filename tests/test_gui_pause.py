"""Pause sentinel (T6.8) and local GUI API (T6.7, no live network)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from conftest import FakeWaniKani, make_client
from krabiki import gui
from krabiki.journal import Journal
from krabiki.writer import apply_plan, build_replace_plan, fetch_all_study_materials


def _materials_map(client):
    return {m.subject_id: m for m in fetch_all_study_materials(client)}


def test_pause_check_waits_between_writes(tmp_path, monkeypatch):
    fake = FakeWaniKani(
        [
            {"id": 10, "subject_id": 1, "synonyms": ["старое"]},
            {"id": 11, "subject_id": 2, "synonyms": ["x"]},
        ]
    )
    client = make_client(fake.handler)
    journal = Journal(tmp_path / "journal" / "write.sqlite")
    try:
        plan = build_replace_plan(_materials_map(client), {1: ["новое"], 2: ["y"]})
        assert plan["summary"]["writes"] == 2

        monkeypatch.setattr("krabiki.writer.time.sleep", lambda _s: None)
        calls = {"n": 0}

        def pause_check() -> bool:
            calls["n"] += 1
            return calls["n"] == 1  # pause once, then release

        summary = apply_plan(client, journal, plan, pause_check=pause_check)
        assert summary["status"] == "completed"
        assert summary["counts"] == {"applied": 2}
        assert calls["n"] >= 2
        assert fake.synonyms(1) == ["новое"] and fake.synonyms(2) == ["y"]
    finally:
        journal.close()


def test_pause_check_blocks_writes_until_released(tmp_path):
    """While pause_check stays True, no write happens; after release it proceeds."""
    fake = FakeWaniKani([{"id": 10, "subject_id": 1, "synonyms": ["старое"]}])
    client = make_client(fake.handler)
    journal = Journal(tmp_path / "journal" / "write.sqlite")
    try:
        plan = build_replace_plan(_materials_map(client), {1: ["новое"]})
        state = {"paused": True}

        def pause_check() -> bool:
            return state["paused"]

        # release the pause from another thread after a few polls
        def release():
            state["paused"] = False

        t = threading.Timer(0.05, release)
        t.start()
        summary = apply_plan(client, journal, plan, pause_check=pause_check)
        t.cancel()
        assert summary["status"] == "completed"
        assert fake.synonyms(1) == ["новое"]
    finally:
        journal.close()


def _make_state(tmp_path):
    dataset = tmp_path / "dataset.json"
    dataset.write_text(json.dumps([{"subject_id": 1, "meaning_synonyms": ["один"]}], ensure_ascii=False), encoding="utf-8")
    journal = tmp_path / "journal" / "write.sqlite"
    token = tmp_path / "rw.token"
    st = gui.GuiState(
        dataset_path=dataset,
        journal_path=journal,
        token_path=token,
        host="127.0.0.1",
        port=0,
        session="sess-test",
    )
    return st, dataset, journal, token


def test_gui_state_token_pause_snapshot(tmp_path):
    st, dataset, journal, token = _make_state(tmp_path)

    snap = st.state_snapshot()
    assert snap["app"] == "krabiki"
    assert snap["token_file"]["exists"] is False
    assert snap["paused"] is False
    assert snap["dataset"]["exists"] is True
    assert snap["active"] is False

    r = st.save_token({"token": "  tok-123  "})
    assert r["ok"] is True and token.read_text(encoding="utf-8") == "tok-123"
    assert (token.stat().st_mode & 0o777) == 0o600

    assert st.save_token({"token": "   "})["ok"] is False

    assert st.pause()["paused"] is True and st.sentinel().exists()
    assert st.state_snapshot()["paused"] is True
    assert st.continue_()["paused"] is False and not st.sentinel().exists()

    assert st.set_keep_awake({"enabled": False})["keep_awake"] is False
    assert st.state_snapshot()["keep_awake"] is False

    prog = st.progress()
    assert prog["has_run"] is False


def test_gui_http_auth_and_routes(tmp_path):
    st, dataset, journal, token = _make_state(tmp_path)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), gui._Handler)
    srv.state = st  # type: ignore[attr-defined]
    port = srv.server_address[1]
    st.port = port
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f"http://127.0.0.1:{port}"
        r = httpx.get(base + "/")
        assert r.status_code == 200 and "krabiki" in r.text and "sess-test" in r.text

        # API requires the per-session header
        assert httpx.get(base + "/api/state").status_code == 403
        assert httpx.post(base + "/api/pause").status_code == 403

        h = {"X-Krabiki-Token": "sess-test"}
        r = httpx.get(base + "/api/state", headers=h)
        assert r.status_code == 200 and r.json()["app"] == "krabiki"

        r = httpx.post(base + "/api/pause", headers=h)
        assert r.json()["paused"] is True and st.sentinel().exists()
        r = httpx.post(base + "/api/continue", headers=h)
        assert r.json()["paused"] is False

        r = httpx.get(base + "/api/progress", headers=h)
        assert r.status_code == 200 and r.json()["has_run"] is False

        r = httpx.get(base + "/api/ticker", headers=h)
        assert r.status_code == 200 and isinstance(r.json().get("items"), list)

        r = httpx.get(base + "/api/dry-run-status", headers=h)
        assert r.status_code == 200 and r.json()["active"] is False

        r = httpx.get(base + "/api/diagnostics", headers=h)
        assert r.status_code == 200 and isinstance(r.json().get("checks"), list)

        r = httpx.post(base + "/api/apply", headers=h, json={})
        assert r.json()["ok"] is False  # no plan yet

        r = httpx.post(base + "/api/rollback", headers=h, json={})
        assert r.json()["ok"] is False  # confirm=ROLLBACK required

        # bad Host header -> forbidden even with valid session
        r = httpx.get(base + "/api/state", headers={**h, "Host": "evil.example"})
        assert r.status_code == 403
    finally:
        srv.shutdown()
        srv.server_close()


def test_gui_dry_run_with_mock_client(tmp_path, monkeypatch):
    """dry_run() runs build_import_plan against an in-memory WaniKani."""
    st, dataset, journal, token = _make_state(tmp_path)
    token.write_text("tok", encoding="utf-8")
    fake = FakeWaniKani(
        [{"id": 10, "subject_id": 1, "synonyms": ["старое"]}],
        subjects=[{"id": 1, "object": "vocabulary", "characters": "一", "level": 1}],
    )
    client = make_client(fake.handler)

    class _Ctx:
        def __enter__(self):
            return client

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(gui, "WaniKaniClient", lambda *_a, **_k: _Ctx())
    # dataset has no manifest sibling -> dataset_module.load_release fails; use GUI helper via monkeypatch
    monkeypatch.setattr(
        gui.dataset_mod,
        "load_release",
        lambda _p: {"records": json.loads(dataset.read_text(encoding="utf-8")), "manifest": {"dataset_version": "1.1.0"}, "sha256": "0" * 64},
    )
    res = st.dry_run({"mode": "replace"})
    assert res["ok"] is True
    assert res["summary"]["writes"] == 1
    assert st.plan_path is not None and st.plan_path.exists()
    snap = st.state_snapshot()
    assert snap["last_plan"]["summary"]["writes"] == 1


def test_gui_level_chips_all_parse():
    import re

    from krabiki.gui_page import PAGE
    from krabiki.importer import parse_levels

    values = re.findall(r'data-lv="([^"]*)"', PAGE)
    assert values and "" in values and "__custom__" in values
    for value in values:
        if value in ("", "__custom__"):
            continue
        levels = parse_levels(value)
        assert levels is not None and len(levels) == 10


def test_gui_normalize_levels_validates_like_parse_levels():
    """normalizeLevels must not silently rewrite e.g. "1-61" to "51-60"."""
    from krabiki.gui_page import PAGE
    from krabiki.importer import parse_levels

    # Structural checks run even without node.
    assert "v = '51-60'" not in PAGE
    assert "levelsErr" in PAGE
    assert "validateLevels" in PAGE

    start = PAGE.index("/* ---------- levels chips ---------- */")
    end = PAGE.index("/* ---------- state ---------- */")
    block = PAGE[start:end]

    cases = [
        "", "1-10", "1–10", "1—3", "5−6", "1-10,15", "60", "1-60",
        "0", "61", "1-61", "5-1", "abc", "1-10, 15", "1,,15", "1-10,61",
    ]
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed; JS behaviour checks skipped")
    script = """
const DOM = {};
function el(id) {
  if (!DOM[id]) DOM[id] = {
    value: '', disabled: false, textContent: '',
    classList: {
      _s: new Set(),
      toggle(c, on) { if (on) this._s.add(c); else this._s.delete(c); },
      add(c) { this._s.add(c); },
      remove(c) { this._s.delete(c); },
      contains(c) { return this._s.has(c); }
    }
  };
  return DOM[id];
}
function $(id) { return el(id); }
function toast() {}
""" + block + """
const cases = """ + json.dumps(cases) + """;
const out = cases.map(v => {
  const inp = $('levels');
  inp.value = v;
  inp.classList._s.clear();
  const ret = normalizeLevels();
  return {
    input: v, ret: ret, val_after: inp.value,
    error: levelsError, disabled: $('dryBtn').disabled,
    btnText: $('dryBtn').textContent, errText: $('levelsErr').textContent,
    invalidClass: inp.classList.contains('invalid')
  };
});
process.stdout.write(JSON.stringify(out));
"""
    proc = subprocess.run(
        [node, "-e", script], capture_output=True, text=True, check=True
    )
    results = json.loads(proc.stdout)
    assert len(results) == len(cases)
    for case, res in zip(cases, results):
        try:
            parse_levels(case)
            py_valid = True
        except ValueError:
            py_valid = False
        assert (res["error"] == "") is py_valid, (case, res)
        assert res["disabled"] is (not py_valid), (case, res)
        assert res["invalidClass"] is (not py_valid), (case, res)
        assert res["errText"] == ("" if py_valid else res["error"]), (case, res)
        # The input value is never silently replaced.
        assert res["val_after"] == case, (case, res)
        assert res["ret"] == case.strip(), (case, res)
        if not py_valid:
            assert res["error"] and res["btnText"] == "исправь уровни (1–60)", (case, res)
    by_input = {r["input"]: r for r in results}
    assert by_input["1-61"]["val_after"] == "1-61"
    assert "51-60" not in by_input["1-61"]["error"]
    assert by_input["1-10"]["disabled"] is False


def test_gui_uninstall_plan_hides_checkout_paths_outside_project(tmp_path, monkeypatch):
    st, dataset, journal, token = _make_state(tmp_path)
    monkeypatch.setattr(gui, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(gui, "IS_PROJECT_CHECKOUT", False)
    ids = {it["id"] for it in st.uninstall_plan()["items"]}
    assert {"tokens", "journal", "launchagent"} <= ids
    assert "repo" not in ids and "snapshots" not in ids and "raw" not in ids


def test_gui_uninstall_refuses_wrong_repo_root(tmp_path, monkeypatch):
    st, dataset, journal, token = _make_state(tmp_path)
    victim = tmp_path / "not-a-repo"
    victim.mkdir()
    (victim / "important.txt").write_text("keep", encoding="utf-8")
    monkeypatch.setattr(gui, "REPO_ROOT", victim)
    monkeypatch.setattr(gui, "IS_PROJECT_CHECKOUT", True)
    res = st.uninstall({"confirm": "UNINSTALL", "items": ["repo"]})
    assert res["ok"] is False and res["stopped"] is False
    assert victim.exists() and (victim / "important.txt").exists()
    assert any("отказано" in e for e in res["errors"])


def test_gui_uninstall_project_checkout_repo_item(tmp_path, monkeypatch):
    st, dataset, journal, token = _make_state(tmp_path)
    project = tmp_path / "proj"
    (project / "src" / "krabiki").mkdir(parents=True)
    (project / "pyproject.toml").write_text("[project]\nname='krabiki'\n", encoding="utf-8")
    (project / "src" / "krabiki" / "gui.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(gui, "REPO_ROOT", project)
    monkeypatch.setattr(gui, "IS_PROJECT_CHECKOUT", True)
    assert "repo" in {it["id"] for it in st.uninstall_plan()["items"]}


def test_gui_latest_source_run_skips_rollback_runs(tmp_path):
    st, dataset, journal, token = _make_state(tmp_path)
    with Journal(journal) as j:
        j.create_run("replace-1", "replace", account_id="acct", status="completed")
        j.create_run("rollback-2", "rollback", account_id="acct", status="completed")
    last = st._latest_source_run()
    assert last is not None and last["run_id"] == "replace-1"


def test_gui_watch_surfaces_subprocess_error(tmp_path, monkeypatch):
    st, dataset, journal, token = _make_state(tmp_path)
    log = tmp_path / "apply.log"
    log.write_text(
        "progress 1/3\nERROR: Account mismatch: expected acct-a, token belongs to acct-b\n",
        encoding="utf-8",
    )

    class _Proc:
        args = ["python", "-m", "krabiki.cli", "apply", "--plan", "p.json"]
        returncode = 1

        def communicate(self):
            return "", None

    fh = open(log, "a", encoding="utf-8")
    st._watch(_Proc(), fh, log, verify=True)
    assert st.apply_summary is not None
    assert st.apply_summary["status"] == "failed"
    assert "Account mismatch" in st.apply_summary["error"]
    assert st.last_verify is None  # no auto-verify for a failed apply


def test_gui_unfinished_run_detection_by_plan_generated_at(tmp_path):
    st, dataset, journal, token = _make_state(tmp_path)
    plan = st.dry_runs_dir() / "gui-test.json"
    plan.write_text(
        json.dumps({"generated_at": "2026-12-31T10:00:00Z", "mode": "replace", "summary": {"writes": 1}, "items": []}),
        encoding="utf-8",
    )
    assert st._unfinished_run_for_plan(plan) is None
    with Journal(journal) as j:
        j.create_run(
            "replace-x", "replace", account_id="acct",
            params={"plan_generated_at": "2026-12-31T10:00:00Z"},
        )
        j.finish_run("replace-x", "incomplete", {"status": "incomplete"})
    assert st._unfinished_run_for_plan(plan) == "replace-x"
    with Journal(journal) as j:
        j.finish_run("replace-x", "completed", {"status": "completed"})
    assert st._unfinished_run_for_plan(plan) is None


def test_gui_watch_clears_plan_after_completed_apply(tmp_path):
    st, dataset, journal, token = _make_state(tmp_path)
    st.plan_path = tmp_path / "p.json"
    st.plan_summary = {"writes": 1}
    log = tmp_path / "apply.log"
    log.write_text("", encoding="utf-8")

    class _Proc:
        args = ["python", "-m", "krabiki.cli", "apply", "--plan", "p.json"]
        returncode = 0

        def communicate(self):
            return json.dumps({"run_id": "r1", "status": "completed", "counts": {"applied": 1}}), None

    st._watch(_Proc(), open(log, "a", encoding="utf-8"), log, verify=False)
    assert st.apply_summary is not None and st.apply_summary["status"] == "completed"
    assert st.plan_path is None and st.plan_summary is None


# -- ownership ledger: only what krabiki itself installed -------------------------


def _fake_dist(name):
    return SimpleNamespace(metadata={"Name": name})


def _set_installed_dists(monkeypatch, names):
    import importlib.metadata as md

    monkeypatch.setattr(md, "distributions", lambda: [_fake_dist(n) for n in names])


def _set_dist_sequence(monkeypatch, sequence):
    import importlib.metadata as md

    calls = {"n": 0}

    def fake():
        idx = min(calls["n"], len(sequence) - 1)
        calls["n"] += 1
        return [_fake_dist(n) for n in sequence[idx]]

    monkeypatch.setattr(md, "distributions", fake)
    return calls


def test_gui_install_deps_records_only_new_distributions(tmp_path, monkeypatch):
    st, dataset, journal, token = _make_state(tmp_path)
    monkeypatch.setattr(
        st, "deps",
        lambda: {"ok": False, "checks": [], "missing": ["httpx"], "problems": ["httpx"]},
    )
    calls = _set_dist_sequence(
        monkeypatch,
        [
            ["pip", "setuptools"],
            ["pip", "setuptools", "httpx", "httpcore", "anyio", "certifi", "sniffio", "idna"],
        ],
    )
    runs = []

    def fake_run(cmd, **kwargs):
        runs.append(list(cmd))
        return SimpleNamespace(returncode=0, stdout="Successfully installed httpx-0.28.1 httpcore-1.0.7")

    monkeypatch.setattr(subprocess, "run", fake_run)
    res = st.install_deps()
    assert res["ok"] is True and res["installed"] == ["httpx>=0.27,<1"]
    assert len(runs) == 1
    assert runs[0][:4] == [sys.executable, "-m", "pip", "install"]
    assert "httpx>=0.27,<1" in runs[0] and "--no-input" in runs[0]
    assert calls["n"] == 2  # snapshot before + after a successful pip install

    ledger_path = st.ledger_path()
    assert ledger_path == tmp_path / "krabiki-installed.json"
    assert ledger_path.exists()
    assert (ledger_path.stat().st_mode & 0o777) == 0o600
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    assert ledger["version"] == 1
    deps = ledger["deps"]
    assert set(deps) == {"httpx", "httpcore", "anyio", "certifi", "sniffio", "idna"}
    assert "pip" not in deps and "setuptools" not in deps  # pre-existing -> never krabiki-owned
    assert deps["httpx"]["installed_by_krabiki"] is True
    assert deps["httpx"]["spec"] == "httpx>=0.27,<1"
    assert deps["httpx"]["installed_at"].endswith("Z")
    assert all(v["installed_by_krabiki"] is True for v in deps.values())


def test_gui_install_deps_does_not_write_ledger_on_pip_failure(tmp_path, monkeypatch):
    st, dataset, journal, token = _make_state(tmp_path)
    monkeypatch.setattr(
        st, "deps",
        lambda: {"ok": False, "checks": [], "missing": ["httpx"], "problems": ["httpx"]},
    )
    calls = _set_dist_sequence(monkeypatch, [["pip"]])
    monkeypatch.setattr(
        subprocess, "run",
        lambda *a, **k: SimpleNamespace(returncode=1, stdout="ERROR: network unreachable"),
    )
    res = st.install_deps()
    assert res["ok"] is False
    assert not st.ledger_path().exists()
    assert calls["n"] == 1  # only the "before" snapshot was taken


def test_gui_install_deps_preexisting_httpx_creates_no_ledger(tmp_path, monkeypatch):
    st, dataset, journal, token = _make_state(tmp_path)
    monkeypatch.setattr(
        st, "deps",
        lambda: {"ok": True, "checks": [], "missing": [], "problems": []},
    )

    def forbidden(*_a, **_k):  # pragma: no cover - must not run
        raise AssertionError("pip must not run when nothing is missing")

    monkeypatch.setattr(subprocess, "run", forbidden)
    res = st.install_deps()
    assert res["ok"] is True and res["installed"] == []
    assert not st.ledger_path().exists()

    # an existing ledger is not modified either
    st.record_python_installed(tmp_path / "py", version="3.12.4")
    before = st.ledger_path().read_text(encoding="utf-8")
    assert st.install_deps()["ok"] is True
    assert st.ledger_path().read_text(encoding="utf-8") == before


def test_gui_uninstall_plan_owned_python_and_dep(tmp_path, monkeypatch):
    st, dataset, journal, token = _make_state(tmp_path)
    _set_installed_dists(monkeypatch, ["httpx", "httpcore"])
    py_dir = tmp_path / "krabiki-python"
    (py_dir / "bin").mkdir(parents=True)
    entry = st.record_python_installed(py_dir, version="3.12.4")
    assert entry["installed_by_krabiki"] is True and entry["version"] == "3.12.4"
    ledger = st._load_ledger()
    ledger["deps"]["httpx"] = {
        "installed_by_krabiki": True,
        "installed_at": "2026-12-31T00:00:00Z",
        "spec": "httpx>=0.27,<1",
    }
    ledger["deps"]["gone"] = {
        "installed_by_krabiki": True,
        "installed_at": "2026-12-31T00:00:00Z",
        "spec": "",
    }
    st._save_ledger(ledger)
    items = {it["id"]: it for it in st.uninstall_plan()["items"]}
    py = items["python"]
    assert py["default"] is True and py["disabled"] is False and py["kind"] == "python"
    assert py["exists"] is True and str(py_dir) in py["label"] and "поставлен krabiki" in py["label"]
    dep = items["dep:httpx"]
    assert dep["default"] is True and dep["disabled"] is False and dep["kind"] == "pip_dep"
    assert dep["label"] == "зависимость httpx (поставлена krabiki)"
    assert "dep:gone" not in items  # no longer installed -> not shown


def test_gui_uninstall_plan_marks_foreign_dep_and_python_disabled(tmp_path, monkeypatch):
    st, dataset, journal, token = _make_state(tmp_path)
    _set_installed_dists(monkeypatch, ["httpx", "pip"])
    items = {it["id"]: it for it in st.uninstall_plan()["items"]}
    dep = items["dep:httpx"]
    assert dep["default"] is False and dep["disabled"] is True and dep["exists"] is True
    assert dep["kind"] == "pip_dep" and "стояла до krabiki" in dep["note"]
    py = items["python"]
    assert py["default"] is False and py["disabled"] is True and py["exists"] is True
    assert py["label"] == "python не ставился krabiki — не трогаем"
    assert "dep:pip" not in items


def test_gui_uninstall_refuses_non_owned_dep_and_python(tmp_path, monkeypatch):
    st, dataset, journal, token = _make_state(tmp_path)
    _set_installed_dists(monkeypatch, ["httpx"])

    def forbidden(*_a, **_k):  # pragma: no cover - must not run
        raise AssertionError("no subprocess/pip call for non-owned items")

    monkeypatch.setattr(subprocess, "run", forbidden)
    res = st.uninstall({"confirm": "UNINSTALL", "items": ["dep:httpx", "python", "dep:requests"]})
    assert res["ok"] is False and res["removed"] == []
    assert len(res["errors"]) == 3
    assert all("отказано" in e and "не krabiki" in e for e in res["errors"])
    assert not st.ledger_path().exists()


def test_gui_uninstall_owned_dep_calls_pip_and_updates_ledger(tmp_path, monkeypatch):
    st, dataset, journal, token = _make_state(tmp_path)
    _set_installed_dists(monkeypatch, ["httpx"])
    st._save_ledger({
        "version": 1,
        "python": {"installed_by_krabiki": False},
        "deps": {"httpx": {"installed_by_krabiki": True, "installed_at": "2026-12-31T00:00:00Z", "spec": "httpx>=0.27,<1"}},
    })
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(list(cmd))
        return SimpleNamespace(returncode=0, stdout="Successfully uninstalled httpx")

    monkeypatch.setattr(subprocess, "run", fake_run)
    res = st.uninstall({"confirm": "UNINSTALL", "items": ["dep:httpx"]})
    assert res["ok"] is True
    assert "зависимость httpx (поставлена krabiki)" in res["removed"]
    assert calls == [[sys.executable, "-m", "pip", "uninstall", "-y", "httpx"]]
    ledger = json.loads(st.ledger_path().read_text(encoding="utf-8"))
    assert "httpx" not in ledger["deps"]


def test_gui_uninstall_owned_dep_pip_failure_keeps_ledger(tmp_path, monkeypatch):
    st, dataset, journal, token = _make_state(tmp_path)
    _set_installed_dists(monkeypatch, ["httpx"])
    st._save_ledger({
        "version": 1,
        "python": {"installed_by_krabiki": False},
        "deps": {"httpx": {"installed_by_krabiki": True, "installed_at": "2026-12-31T00:00:00Z", "spec": "httpx>=0.27,<1"}},
    })
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=1, stdout="boom"))
    res = st.uninstall({"confirm": "UNINSTALL", "items": ["dep:httpx"]})
    assert res["ok"] is False and any("pip rc=1" in e for e in res["errors"])
    assert "httpx" in json.loads(st.ledger_path().read_text(encoding="utf-8"))["deps"]


def test_gui_uninstall_owned_python_deletes_only_recorded_path(tmp_path, monkeypatch):
    st, dataset, journal, token = _make_state(tmp_path)
    py_dir = tmp_path / "krabiki-python"
    (py_dir / "bin").mkdir(parents=True)
    (py_dir / "bin" / "python3").write_text("", encoding="utf-8")
    st.record_python_installed(py_dir, version="3.12.4")
    res = st.uninstall({"confirm": "UNINSTALL", "items": ["python"]})
    assert res["ok"] is True
    assert res["removed"] == [f"python (поставлен krabiki): {py_dir}"]
    assert not py_dir.exists()
    assert st._load_ledger()["python"]["installed_by_krabiki"] is False


def test_gui_python_path_guard_and_refusal(tmp_path, monkeypatch):
    py_dir = tmp_path / "py"
    py_dir.mkdir()
    assert gui._python_path_guard(py_dir) is None
    for bad in (Path("/"), Path.home(), Path(sys.prefix), Path(sys.executable), Path("rel/python")):
        assert gui._python_path_guard(bad), bad
    st, dataset, journal, token = _make_state(tmp_path)
    st.record_python_installed(py_dir, version="3.12.4")
    monkeypatch.setattr(gui, "_python_path_guard", lambda _p, **_kw: "тестовый предохранитель")
    res = st.uninstall({"confirm": "UNINSTALL", "items": ["python"]})
    assert res["ok"] is False and res["removed"] == []
    assert any("отказано" in e for e in res["errors"])
    assert py_dir.exists()


def test_gui_record_python_not_owned_disables_item(tmp_path, monkeypatch):
    st, dataset, journal, token = _make_state(tmp_path)
    py_dir = tmp_path / "py"
    py_dir.mkdir()
    st.record_python_installed(py_dir, version="3.12.4")
    st.record_python_not_owned()
    _set_installed_dists(monkeypatch, [])
    items = {it["id"]: it for it in st.uninstall_plan()["items"]}
    assert items["python"]["default"] is False and items["python"]["disabled"] is True
    assert items["python"]["label"] == "python не ставился krabiki — не трогаем"


def test_gui_corrupt_ledger_is_tolerated(tmp_path, monkeypatch):
    st, dataset, journal, token = _make_state(tmp_path)
    st.ledger_path().write_text("{not valid json", encoding="utf-8")
    _set_installed_dists(monkeypatch, ["httpx"])

    def forbidden(*_a, **_k):  # pragma: no cover - must not run
        raise AssertionError("must not call subprocess")

    monkeypatch.setattr(subprocess, "run", forbidden)
    items = {it["id"]: it for it in st.uninstall_plan()["items"]}
    assert items["python"]["disabled"] is True and items["python"]["default"] is False
    assert items["dep:httpx"]["disabled"] is True and items["dep:httpx"]["default"] is False
    res = st.uninstall({"confirm": "UNINSTALL", "items": ["dep:httpx", "python"]})
    assert res["ok"] is False and len(res["errors"]) == 2
    st.ledger_path().write_text("[]", encoding="utf-8")
    assert st._load_ledger()["deps"] == {}
    assert st._load_ledger()["python"]["installed_by_krabiki"] is False


def test_gui_page_uninstall_respects_disabled():
    from krabiki.gui_page import PAGE

    assert "cb.disabled = !!it.disabled" in PAGE
    assert "lab.className = 'chk' + (it.disabled ? ' disabled' : '')" in PAGE
    assert "input[type=checkbox]:disabled" in PAGE


# -- GUI adaptation: new run statuses, resume, validation, ETA --------------------


def test_gui_progress_and_diagnostics_reflect_new_statuses(tmp_path):
    st, dataset, journal, token = _make_state(tmp_path)
    with Journal(journal) as j:
        j.create_run(
            "replace-1", "replace", account_id="acct",
            params={"plan_summary": {"writes": 3}}, status="running",
        )
        j.add_item("replace-1", 1, op="update", before={}, target=["a"], status="applied")
        j.add_item("replace-1", 2, op="update", before={}, target=["b"], status="applied")
        j.add_item("replace-1", 3, op="update", before={}, target=["c"], status="error")
        j.finish_run("replace-1", "completed_with_errors", {
            "run_id": "replace-1", "status": "completed_with_errors", "aborted": False,
        })
    prog = st.progress()
    assert prog["status"] == "completed_with_errors"
    assert prog["counts"]["applied"] == 2 and prog["counts"]["error"] == 1
    assert prog["total"] == 3 and prog["done"] == 3
    last = next(c for c in st.diagnostics()["checks"] if c["name"] == "last run")
    assert last["ok"] is False
    assert "completed_with_errors" in last["detail"] and "errors 1" in last["detail"]

    with Journal(journal) as j:
        j.finish_run("replace-1", "incomplete", {
            "status": "incomplete", "aborted": True, "abort_reason": "429 after retries",
        })
    prog = st.progress()
    assert prog["status"] == "incomplete" and prog["aborted"] is True
    assert prog["abort_reason"] == "429 after retries"
    last = next(c for c in st.diagnostics()["checks"] if c["name"] == "last run")
    assert last["ok"] is False and "429 after retries" in last["detail"]

    with Journal(journal) as j:
        j.finish_run("replace-1", "interrupted", {
            "status": "interrupted", "error": "KeyboardInterrupt: stop",
        })
    prog = st.progress()
    assert prog["status"] == "interrupted"
    assert prog["error_text"] == "KeyboardInterrupt: stop"
    last = next(c for c in st.diagnostics()["checks"] if c["name"] == "last run")
    assert last["ok"] is False and "KeyboardInterrupt" in last["detail"]


def test_gui_diagnostics_completed_run_is_ok_and_exposes_last_apply(tmp_path):
    st, dataset, journal, token = _make_state(tmp_path)
    with Journal(journal) as j:
        j.create_run("replace-2", "replace", account_id="acct", status="completed")
        j.add_item("replace-2", 1, op="update", before={}, target=["a"], status="applied")
        j.finish_run("replace-2", "completed", {"status": "completed"})
    last = next(c for c in st.diagnostics()["checks"] if c["name"] == "last run")
    assert last["ok"] is True
    diag = st.diagnostics()
    assert "last_apply" in diag and diag["last_apply"] is None


def test_gui_progress_js_renders_new_statuses():
    from krabiki.gui_page import PAGE

    start = PAGE.index("function renderProgress(p) {")
    end = PAGE.index("async function refreshProgress()")
    block = PAGE[start:end]
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed; JS behaviour checks skipped")
    script = """
const DOM = {};
function el(id) {
  if (!DOM[id]) DOM[id] = {
    textContent: '', className: '', disabled: false, value: '',
    style: {},
    classList: { _s: new Set(), toggle(c, on){ if (on) this._s.add(c); else this._s.delete(c); }, add(c){ this._s.add(c); }, remove(c){ this._s.delete(c); }, contains(c){ return this._s.has(c); } }
  };
  return DOM[id];
}
function $(id) { return el(id); }
function fmtEta(s) { return s === null ? '—' : s + ' с'; }
""" + block + """
const cases = [
  { p: { has_run: false }, wantOk: false, wantBadge: 'idle' },
  { p: { has_run: true, active: true, paused: false, percent: 50, done: 1, total: 2, counts: { applied: 1 }, eta_seconds: 60, rate_per_min: 48, status: 'running' }, wantOk: true, wantBadge: 'выполняется' },
  { p: { has_run: true, active: false, status: 'completed', percent: 100, done: 1, total: 1, counts: { applied: 1 }, run_id: 'r1' }, wantOk: true, wantBadge: 'completed' },
  { p: { has_run: true, active: false, status: 'completed_with_errors', percent: 100, done: 2, total: 2, counts: { applied: 1, error: 1 }, run_id: 'r2' }, wantOk: false, wantBadge: 'completed_with_errors', wantText: 'errors 1' },
  { p: { has_run: true, active: false, status: 'incomplete', percent: 40, done: 2, total: 5, counts: { applied: 2, pending: 3 }, abort_reason: '429', run_id: 'r3' }, wantOk: false, wantBadge: 'incomplete', wantText: 'pending 3' },
  { p: { has_run: true, active: false, status: 'interrupted', percent: 30, done: 1, total: 3, counts: { applied: 1, pending: 2 }, error_text: 'KeyboardInterrupt', run_id: 'r4' }, wantOk: false, wantBadge: 'interrupted', wantText: 'KeyboardInterrupt' },
  { p: { has_run: true, active: false, status: 'aborted', percent: 100, done: 3, total: 3, counts: { applied: 2, conflict: 1 }, run_id: 'r5' }, wantOk: false, wantBadge: 'aborted', wantText: 'conflicts 1' },
  { p: { has_run: true, active: false, status: 'failed', percent: 0, done: 0, total: 3, counts: {}, error_text: 'ERROR: Account mismatch', run_id: 'r6' }, wantOk: false, wantBadge: 'failed', wantText: 'Account mismatch' },
  { p: { has_run: true, active: false, status: 'running', percent: 10, done: 1, total: 10, counts: { applied: 1, pending: 9 }, run_id: 'r7' }, wantOk: false, wantBadge: 'running', wantText: 'pending 9' },
  { p: { has_run: true, active: false, status: 'rollback', percent: 100, done: 1, total: 1, counts: { applied: 1 }, run_id: 'r8' }, wantOk: false, wantBadge: 'rollback' }
];
const out = cases.map(c => {
  const b = el('stateBadge'); b.className = ''; b.textContent = '';
  const t = el('bartext'); t.textContent = '';
  renderProgress(c.p);
  return { badge: b.textContent, cls: b.className, text: t.textContent,
           wantOk: c.wantOk, wantBadge: c.wantBadge, wantText: c.wantText || '' };
});
process.stdout.write(JSON.stringify(out));
"""
    proc = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True)
    results = json.loads(proc.stdout)
    assert len(results) == 10
    for res in results:
        assert res["badge"] == res["wantBadge"], res
        if res["wantOk"]:
            assert res["cls"] == "ok", res
        else:
            assert res["cls"] != "ok", res
        if res["wantText"]:
            assert res["wantText"] in res["text"], res


def test_gui_watch_invalid_plan_error_visible_in_state_and_diagnostics(tmp_path, monkeypatch):
    st, dataset, journal, token = _make_state(tmp_path)
    log = tmp_path / "apply.log"
    log.write_text("progress 0/1\nERROR: plan_version must be 1\n", encoding="utf-8")

    class _Proc:
        args = ["python", "-m", "krabiki.cli", "apply", "--plan", "bad.json"]
        returncode = 2

        def communicate(self):
            return "", None

    def forbidden(*_a, **_k):  # pragma: no cover - must not run
        raise AssertionError("no auto-verify for a failed apply")

    monkeypatch.setattr(st, "_run_verify_sub", forbidden)
    with open(log, "a", encoding="utf-8") as fh:
        st._watch(_Proc(), fh, log, verify=True)
    assert st.apply_summary == {
        "status": "failed",
        "rc": 2,
        "error": "ERROR: plan_version must be 1",
    }
    assert st.last_verify is None
    snap = st.state_snapshot()
    assert snap["last_apply"]["status"] == "failed"
    assert "plan_version" in snap["last_apply"]["error"]
    diag = st.diagnostics()
    assert diag["last_apply"]["status"] == "failed"
    assert "plan_version" in diag["last_apply"]["error"]


def test_gui_dry_run_surfaces_value_error(tmp_path, monkeypatch):
    st, dataset, journal, token = _make_state(tmp_path)
    token.write_text("tok", encoding="utf-8")
    monkeypatch.setattr(
        gui.dataset_mod,
        "load_release",
        lambda _p: {"records": [], "manifest": {"dataset_version": "1.1.0"}, "sha256": "0" * 64},
    )

    def boom(*_a, **_k):
        raise ValueError("hidden_policy 'wipe' is not allowed for replace/merge")

    monkeypatch.setattr(gui, "build_import_plan", boom)
    res = st.dry_run({"mode": "replace", "hidden_policy": "wipe"})
    assert res["ok"] is False and "hidden_policy" in res["error"]
    assert st.plan_path is None


def test_gui_start_apply_resumes_unfinished_run(tmp_path, monkeypatch):
    st, dataset, journal, token = _make_state(tmp_path)
    plan = st.dry_runs_dir() / "gui-test.json"
    plan.write_text(
        json.dumps({"generated_at": "2026-12-31T10:00:00Z", "mode": "replace", "summary": {"writes": 1}, "items": []}),
        encoding="utf-8",
    )
    st.plan_path = plan
    with Journal(journal) as j:
        j.create_run(
            "replace-x", "replace", account_id="acct",
            params={"plan_generated_at": "2026-12-31T10:00:00Z"},
        )
        j.finish_run("replace-x", "incomplete", {"status": "incomplete"})
    assert st.state_snapshot()["unfinished_run"] == "replace-x"
    calls = []

    def fake_start(cmd, *, kind, verify):
        calls.append((list(cmd), kind, verify))
        return {"ok": True, "pid": 123, "log": "/tmp/x.log", "kind": kind}

    monkeypatch.setattr(st, "_start_subprocess", fake_start)
    res = st.start_apply({})
    assert res["ok"] is True and res["resumed"] is True and res["run_id"] == "replace-x"
    cmd, kind, verify = calls[0]
    assert kind == "apply" and verify is True
    assert cmd[:4] == [sys.executable, "-m", "krabiki.cli", "resume"]
    assert "--run-id" in cmd and "replace-x" in cmd and "--execute" in cmd
    with Journal(journal) as j:
        j.finish_run("replace-x", "completed", {"status": "completed"})
    res2 = st.start_apply({})
    cmd2 = calls[1][0]
    assert "apply" in cmd2 and "--plan" in cmd2
    assert "resumed" not in res2


def test_gui_watch_no_autoverify_for_incomplete(tmp_path, monkeypatch):
    st, dataset, journal, token = _make_state(tmp_path)
    st.plan_path = tmp_path / "p.json"
    st.plan_summary = {"writes": 2}
    log = tmp_path / "apply.log"
    log.write_text("", encoding="utf-8")

    class _Proc:
        args = ["python", "-m", "krabiki.cli", "apply", "--plan", "p.json"]
        returncode = 1

        def communicate(self):
            return json.dumps({
                "run_id": "r1", "status": "incomplete", "aborted": True, "abort_reason": "429",
            }), None

    def forbidden(*_a, **_k):  # pragma: no cover - must not run
        raise AssertionError("no auto-verify for incomplete")

    monkeypatch.setattr(st, "_run_verify_sub", forbidden)
    with open(log, "a", encoding="utf-8") as fh:
        st._watch(_Proc(), fh, log, verify=True)
    assert st.apply_summary["status"] == "incomplete"
    assert st.last_verify is None
    assert st.plan_path is not None and st.plan_summary is not None  # kept for resume


def test_gui_eta_and_plan_estimate_use_48rpm(tmp_path, monkeypatch):
    st, dataset, journal, token = _make_state(tmp_path)
    token.write_text("tok", encoding="utf-8")
    fake = FakeWaniKani(
        [{"id": 10, "subject_id": 1, "synonyms": ["старое"]}],
        subjects=[{"id": 1, "object": "vocabulary", "characters": "一", "level": 1}],
    )
    client = make_client(fake.handler)

    class _Ctx:
        def __enter__(self):
            return client

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(gui, "WaniKaniClient", lambda *_a, **_k: _Ctx())
    monkeypatch.setattr(
        gui.dataset_mod,
        "load_release",
        lambda _p: {
            "records": json.loads(dataset.read_text(encoding="utf-8")),
            "manifest": {"dataset_version": "1.1.0"},
            "sha256": "0" * 64,
        },
    )
    res = st.dry_run({"mode": "replace"})
    assert res["ok"] is True
    assert res["summary"]["estimated_human_at_48rpm"]

    with Journal(journal) as j:
        j.create_run("replace-eta", "replace", account_id="acct", params={"plan_summary": {"writes": 4}})
        for sid, status in ((1, "applied"), (2, "pending"), (3, "pending"), (4, "pending")):
            j.add_item("replace-eta", sid, op="update", before={}, target=["x"], status=status)

    class _Proc:
        def poll(self):
            return None

    st.proc = _Proc()
    prog = st.progress()
    assert prog["active"] is True
    assert prog["rate_per_min"] == gui.DEFAULT_RPM == 48.0
    assert prog["eta_seconds"] == int(3 / gui.DEFAULT_RPM * 60)


def test_gui_page_resume_and_status_texts_present():
    from krabiki.gui_page import PAGE

    assert "продолжаю прерванный импорт" in PAGE
    assert "продолжить прерванный импорт" in PAGE
    assert "не начиная заново" in PAGE
    assert "во время импорта не редактируй синонимы/заметки" in PAGE


def test_gui_ticker_fallback_has_japanese_without_snapshot(tmp_path, monkeypatch):
    """Fresh install without snapshots still has Japanese samples in the ticker."""
    st, dataset, journal, token = _make_state(tmp_path)
    monkeypatch.setattr(gui, "REPO_ROOT", tmp_path)  # no snapshots/ here
    items = st.ticker()["items"]
    assert items and len(items) <= 60
    assert any(re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", s) for s in items), items[:10]



def test_gui_diagnostics_active_run_with_pending_is_ok(tmp_path):
    st, dataset, journal, token = _make_state(tmp_path)
    with Journal(journal) as j:
        j.create_run("replace-run", "replace", account_id="acct", status="running")
        j.add_item("replace-run", 1, op="update", before={}, target=["a"], status="applied")
        j.add_item("replace-run", 2, op="update", before={}, target=["b"], status="pending")

    class _Proc:
        def poll(self):
            return None

    st.proc = _Proc()
    st.proc_kind = "apply"
    diag = st.diagnostics()
    last = next(c for c in diag["checks"] if c["name"] == "last run")
    assert last["ok"] is True, last
    assert "running" in last["detail"] and "pending 1" in last["detail"]
    assert diag["progress"]["active"] is True


def test_gui_token_permissions_text_and_apply_button_states():
    from krabiki.gui_page import PAGE

    assert '<span class="hl">profile picture → settings → api tokens → generate new token</span>' in PAGE
    assert '<span class="hl">study_materials:create, study_materials:update</span>' in PAGE
    assert "разрешение на чтение получают все выпущенные токены по умолчанию" in PAGE
    assert "выполняется…" in PAGE
    assert "state.last_plan = { path: r.plan, summary: r.summary };" in PAGE
    assert "state.unfinished_run = null;" in PAGE



def test_gui_rollback_progress_uses_planned_total_and_eta(tmp_path):
    st, dataset, journal, token = _make_state(tmp_path)
    with Journal(journal) as j:
        j.create_run(
            "rollback-x", "rollback", account_id="acct", status="running",
            params={"source_run_id": "replace-1", "partial": False, "planned_items": 4},
        )
        j.add_item("rollback-x", 1, op="update", before={}, target=["a"], status="applied")
        j.add_item("rollback-x", 2, op="update", before={}, target=["b"], status="pending")
        j.mark_skipped("rollback-x", 2, error="already_before")

    class _Proc:
        def poll(self):
            return None

    st.proc = _Proc()
    st.proc_kind = "rollback"
    p = st.progress()
    assert p["total"] == 4  # planned count, not len(items) which grows while rolling back
    assert p["counts"]["skipped"] == 1 and p["counts"]["applied"] == 1
    assert p["done"] == 2 and p["percent"] == 50.0
    assert p["eta_seconds"] == 5  # 2 remaining items * 2 requests (GET+PUT) / 48 RPM



def test_importer_progress_messages_and_dry_run_status(tmp_path, monkeypatch):
    from krabiki.importer import build_import_plan

    fake = FakeWaniKani(
        [{"id": 10 + i, "subject_id": i, "synonyms": ["a"]} for i in range(1, 6)],
        subjects=[{"id": i, "object": "vocabulary", "characters": "一", "level": 1} for i in range(1, 6)],
        page_size=2,
    )
    client = make_client(fake.handler)
    records = [{"subject_id": i, "meaning_synonyms": ["x"]} for i in range(1, 6)]
    msgs = []
    build_import_plan(client, records, mode="merge", progress=msgs.append)
    joined = "\n".join(msgs)
    assert "проверяю аккаунт" in joined
    assert "читаю study materials: стр. 1 из 3" in joined
    assert "читаю subjects: стр. 1" in joined
    assert "строю план" in joined


def test_gui_dry_run_progress_visible_while_running(tmp_path, monkeypatch):
    st, dataset, journal, token = _make_state(tmp_path)
    token.write_text("tok", encoding="utf-8")
    monkeypatch.setattr(
        gui.dataset_mod,
        "load_release",
        lambda _p: {
            "records": [{"subject_id": 1, "meaning_synonyms": ["один"]}],
            "manifest": {"dataset_version": "1.1.0"},
            "sha256": "0" * 64,
        },
    )
    seen = {}

    def fake_build(client, records, **kwargs):
        progress = kwargs["progress"]
        progress("читаю study materials: стр. 1 из 2…")
        seen["status"] = st.dry_run_status()
        progress("строю план…")
        return {"generated_at": "x", "params": {}, "summary": {"writes": 1}, "items": [], "source": {}}

    class _Ctx:
        def __enter__(self):
            return object()

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(gui, "WaniKaniClient", lambda *a, **k: _Ctx())
    monkeypatch.setattr(gui, "build_import_plan", fake_build)
    res = st.dry_run({"mode": "replace"})
    assert res["ok"] is True
    assert seen["status"]["active"] is True and "study materials" in seen["status"]["text"]
    assert st.dry_run_status()["active"] is False
    from krabiki.gui_page import PAGE

    assert "/api/dry-run-status" in PAGE and "clearInterval(dryTimer)" in PAGE



def test_gui_game_after_footer_with_crab_runner():
    from krabiki.gui_page import PAGE

    # The game is not a <section> any more: bare strip after </main>, empty background.
    assert 'id="gameZone"' in PAGE and 'id="secGame"' not in PAGE
    assert 'id="gameCanvas"' in PAGE and 'id="gameHud"' in PAGE
    assert PAGE.index('id="gameZone"') > PAGE.index("</main>") > PAGE.index("</footer>")
    assert "width:100%; height:160px; background:transparent" in PAGE
    assert "function updateGame(dt)" in PAGE and "function gameJumpPress()" in PAGE
    assert "GAME_JUMP_CUT" in PAGE and "e.repeat" in PAGE
    assert "if (gameCtx) updateGame(dt);" in PAGE and "initGame();" in PAGE
    assert "gameScore" in PAGE and "gameBest" in PAGE
    assert "игра окончена ·" not in PAGE and "игра окончена, счёт" in PAGE
    # wandering crabs never enter the game strip while it is visible
    assert "gr.top < vh && gr.bottom > 0" in PAGE and "c.y > floor - c.h" in PAGE


def test_gui_page_script_syntax(tmp_path):
    import re as _re

    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed; JS syntax check skipped")
    from krabiki.gui_page import PAGE

    scripts = _re.findall(r"<script>(.*?)</script>", PAGE, _re.S)
    assert scripts
    js = tmp_path / "page.js"
    js.write_text("\n".join(scripts), encoding="utf-8")
    proc = subprocess.run([node, "--check", str(js)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr

