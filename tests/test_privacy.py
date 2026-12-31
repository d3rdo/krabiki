"""Privacy-first guarantees: GUI loopback checks, API origin pinning, file modes.

These tests pin the fixes from the privacy review (docs/privacy.md):

* exact Host/Origin checks (DNS-rebinding resistant) and security headers;
* the API client never sends its Bearer token outside the API origin;
* personal files (token, plans, journal, snapshots, GUI reports) are 0600;
* diagnostics does not call the network; GET /user is an explicit action;
* the page carries the privacy section and the token-revocation reminder.
"""

from __future__ import annotations

import importlib.util
import json
import re
import socket
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

from conftest import FakeWaniKani, make_client
from krabiki import gui, gui_page, snapshot, sources
from krabiki.api import RateLimiter, WaniKaniClient, WaniKaniError, token_file_permission_warning
from krabiki.importer import resolve_token, write_plan
from krabiki.journal import Journal


def _raw_request(port: int, request: bytes) -> str:
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(request)
        chunks: list[bytes] = []
        while True:
            b = s.recv(65536)
            if not b:
                break
            chunks.append(b)
    return b"".join(chunks).decode("utf-8", "replace")


@pytest.fixture
def gui_server(tmp_path):
    dataset = tmp_path / "dataset.json"
    dataset.write_text(json.dumps([{"subject_id": 1, "meaning_synonyms": ["один"]}], ensure_ascii=False), encoding="utf-8")
    st = gui.GuiState(
        dataset_path=dataset,
        journal_path=tmp_path / "journal" / "write.sqlite",
        token_path=tmp_path / "rw.token",
        host="127.0.0.1",
        port=0,
        session="sess-test",
    )
    srv = ThreadingHTTPServer(("127.0.0.1", 0), gui._Handler)
    srv.state = st  # type: ignore[attr-defined]
    port = int(srv.server_address[1])
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield st, port
    finally:
        srv.shutdown()
        srv.server_close()


# -- GUI: Host / Origin / headers ---------------------------------------------------


@pytest.mark.parametrize(
    "host",
    ["127.0.0.1.evil.com", "localhost.evil.com", "127.0.0.1@evil.com", "evil.example"],
)
def test_gui_rejects_rebinding_hosts(gui_server, host):
    _, port = gui_server
    r = _raw_request(
        port,
        f"GET / HTTP/1.1\r\nHost: {host}:{port}\r\nConnection: close\r\n\r\n".encode(),
    )
    assert r.splitlines()[0].startswith("HTTP/1.0 403")
    assert "sess-test" not in r


def test_gui_accepts_exact_loopback_hosts(gui_server):
    _, port = gui_server
    for host in (f"127.0.0.1:{port}", f"localhost:{port}"):
        r = _raw_request(port, f"GET / HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode())
        assert r.splitlines()[0].startswith("HTTP/1.0 200"), host
        assert "sess-test" in r


def test_gui_rejects_foreign_origin_and_other_port(gui_server):
    _, port = gui_server
    body = "{}"
    for origin in (
        f"http://127.0.0.1.evil.com:{port}",
        f"http://localhost.evil.com:{port}",
        "http://127.0.0.1:1",
        "https://127.0.0.1",
    ):
        r = _raw_request(
            port,
            (
                f"POST /api/pause HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nOrigin: {origin}\r\n"
                f"X-Krabiki-Token: sess-test\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n{body}"
            ).encode(),
        )
        assert r.splitlines()[0].startswith("HTTP/1.0 403"), origin

    ok = _raw_request(
        port,
        (
            f"POST /api/pause HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nOrigin: http://127.0.0.1:{port}\r\n"
            f"X-Krabiki-Token: sess-test\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n{body}"
        ).encode(),
    )
    assert ok.splitlines()[0].startswith("HTTP/1.0 200")


def test_gui_security_headers(gui_server):
    _, port = gui_server
    r = _raw_request(port, f"GET / HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n".encode())
    head = r.split("\r\n\r\n", 1)[0]
    assert "Content-Security-Policy:" in head
    assert "frame-ancestors 'none'" in head and "default-src 'none'" in head
    assert "X-Frame-Options: DENY" in head
    assert "Cross-Origin-Opener-Policy: same-origin" in head
    assert "Referrer-Policy: no-referrer" in head
    assert "Cache-Control: no-store" in head
    server_line = next(line for line in head.splitlines() if line.startswith("Server:"))
    assert "Python" not in server_line


# -- GUI: save_token / file modes ---------------------------------------------------


def test_save_token_is_0600_atomic_and_does_not_chmod_foreign_dir(tmp_path):
    shared = tmp_path / "shared"
    shared.mkdir(mode=0o755)
    shared.chmod(0o755)
    token_path = shared / "rw.token"
    st = gui.GuiState(
        dataset_path=tmp_path / "dataset.json",
        journal_path=tmp_path / "journal" / "w.sqlite",
        token_path=token_path,
        host="127.0.0.1",
        port=0,
        session="s",
    )
    assert st.save_token({"token": "tok-123"})["ok"] is True
    assert token_path.read_text(encoding="utf-8") == "tok-123"
    assert (token_path.stat().st_mode & 0o777) == 0o600
    # a user-supplied directory must keep its permissions
    assert (shared.stat().st_mode & 0o777) == 0o755
    assert not (shared / "rw.token.tmp").exists()


def test_private_file_modes(tmp_path):
    plan = write_plan(tmp_path / "dry-runs" / "plan.json", {"mode": "replace", "items": []})
    assert (plan.stat().st_mode & 0o777) == 0o600

    j = Journal(tmp_path / "journal" / "write.sqlite")
    try:
        assert (j.path.stat().st_mode & 0o777) == 0o600
    finally:
        j.close()
    assert ((tmp_path / "journal" / "write.sqlite").stat().st_mode & 0o777) == 0o600

    jl = tmp_path / "snap" / "rows.jsonl"
    jl.parent.mkdir()
    snapshot.write_jsonl(jl, [{"a": 1}])
    assert (jl.stat().st_mode & 0o777) == 0o600
    js = tmp_path / "snap" / "meta.json"
    snapshot.write_json(snapshot_path := js, {"user": {"id": "x"}})
    assert (snapshot_path.stat().st_mode & 0o777) == 0o600

    rep = tmp_path / "report.json"
    gui._write_private_text(rep, "{}")
    assert (rep.stat().st_mode & 0o777) == 0o600


def test_token_file_permission_warning(tmp_path):
    p = tmp_path / "rw.token"
    p.write_text("tok", encoding="utf-8")
    p.chmod(0o600)
    assert token_file_permission_warning(p) is None
    p.chmod(0o644)
    msg = token_file_permission_warning(p)
    assert msg and "chmod 600" in msg


def test_resolve_token_warns_on_loose_permissions(tmp_path, capsys):
    p = tmp_path / "rw.token"
    p.write_text("tok", encoding="utf-8")
    p.chmod(0o644)
    assert resolve_token(p) == "tok"
    err = capsys.readouterr().err
    assert "WARNING" in err and "chmod 600" in err


# -- API client: origin pinning -----------------------------------------------------


def _client_with_next_url(next_url: str):
    seen: list[tuple[str, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), request.headers.get("authorization")))
        if "page" in str(request.url):
            return httpx.Response(200, json={"data": [{"id": 2}], "pages": {"next_url": None}})
        return httpx.Response(200, json={"data": [{"id": 1}], "pages": {"next_url": next_url}})

    client = WaniKaniClient(
        "SECRET-TOKEN",
        transport=httpx.MockTransport(handler),
        rate_limiter=RateLimiter(60, sleep=lambda _s: None),
    )
    return client, seen


@pytest.mark.parametrize(
    "next_url",
    [
        "https://evil.example/steal",
        "http://api.wanikani.com/v2/subjects?page=2",  # downgraded scheme
        "https://api.wanikani.com:444/v2/subjects?page=2",  # other port
        "http://evil.example/steal",
    ],
)
def test_api_refuses_foreign_next_url_and_does_not_leak_token(next_url):
    client, seen = _client_with_next_url(next_url)
    with pytest.raises(WaniKaniError):
        list(client.iter_subjects())
    # only the legitimate API request was made; the token never left the origin
    assert [u for u, _ in seen] == ["https://api.wanikani.com/v2/subjects"]
    assert all("evil.example" not in u for u, _ in seen)


def test_api_follows_same_origin_next_url():
    client, seen = _client_with_next_url("https://api.wanikani.com/v2/subjects?page=2")
    items = list(client.iter_subjects())
    assert [i["id"] for i in items] == [1, 2]
    assert [u for u, _ in seen] == [
        "https://api.wanikani.com/v2/subjects",
        "https://api.wanikani.com/v2/subjects?page=2",
    ]


# -- diagnostics: no background network call ---------------------------------------


def test_diagnostics_does_not_call_network_until_checked(tmp_path, monkeypatch):
    dataset = tmp_path / "dataset.json"
    dataset.write_text("[]", encoding="utf-8")
    st = gui.GuiState(
        dataset_path=dataset,
        journal_path=tmp_path / "journal" / "w.sqlite",
        token_path=tmp_path / "rw.token",
        host="127.0.0.1",
        port=0,
        session="s",
    )

    def boom(*_a, **_k):  # pragma: no cover - must never run
        raise AssertionError("diagnostics must not call the network")

    monkeypatch.setattr(gui, "WaniKaniClient", boom)
    diag = st.diagnostics()
    assert diag["account"].get("not_checked") is True
    account_check = next(c for c in diag["checks"] if c["name"].startswith("account"))
    assert account_check.get("pending") is True and account_check["ok"] is False

    # explicit "проверить" fills the cache; diagnostics then shows the result
    st.token_path.write_text("tok", encoding="utf-8")
    st.token_path.chmod(0o600)
    fake = FakeWaniKani([], subjects=[])
    client = make_client(fake.handler)

    class _Ctx:
        def __enter__(self):
            return client

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(gui, "WaniKaniClient", lambda *_a, **_k: _Ctx())
    res = st.check()
    assert res["ok"] is True and res["subscription"]["active"] is True
    diag2 = st.diagnostics()
    assert diag2["account"]["ok"] is True
    assert not diag2["account"].get("not_checked")


def test_diagnostics_reports_token_file_permissions(tmp_path):
    dataset = tmp_path / "dataset.json"
    dataset.write_text("[]", encoding="utf-8")
    token = tmp_path / "rw.token"
    token.write_text("tok", encoding="utf-8")
    token.chmod(0o644)
    st = gui.GuiState(
        dataset_path=dataset,
        journal_path=tmp_path / "journal" / "w.sqlite",
        token_path=token,
        host="127.0.0.1",
        port=0,
        session="s",
    )
    diag = st.diagnostics()
    tf = next(c for c in diag["checks"] if c["name"] == "token file")
    assert tf["ok"] is False and "chmod 600" in tf["detail"]


# -- page: privacy section + token revocation reminder -----------------------------


def test_page_has_privacy_section_and_revoke_reminder():
    page = gui_page.PAGE
    # The privacy block is the first block on the page ("krabikiについて", no number).
    assert '<section id="secPrivacy">' in page
    assert "<h2>krabikiについて</h2>" in page
    assert page.index('id="secPrivacy"') < page.index('id="secDeps"')
    assert "отзовите personal api token" in page
    assert "https://www.wanikani.com/settings/personal_access_tokens" in page
    assert "settings → api tokens → revoke" in page
    # section 01 also mentions revocation right next to the token field
    assert "токен лучше отозвать" in page
    # uninstall final screen reminds to revoke
    assert "не забудьте отозвать personal api token" in page
    # no external resources are loaded by the page (links only)
    for marker in ('<script src=', '<link rel="stylesheet"', "cdn.", "googleapis", "unpkg"):
        assert marker not in page


def test_uninstall_returns_revoke_reminder(tmp_path):
    st = gui.GuiState(
        dataset_path=tmp_path / "dataset.json",
        journal_path=tmp_path / "journal" / "w.sqlite",
        token_path=tmp_path / "rw.token",
        host="127.0.0.1",
        port=0,
        session="s",
    )
    assert st.uninstall({"confirm": "nope"})["ok"] is False
    # without "UNINSTALL" nothing is deleted; the reminder is part of the final report
    res = st.uninstall({"confirm": "UNINSTALL", "items": []})
    assert res["ok"] is True and "отзовите" in res["reminder"]


# -- P3-14/P3-15: dev tools never echo account ids or tokens ------------------------


ROOT = Path(__file__).resolve().parents[1]


def _load_tool(name: str):
    path = ROOT / "tools" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"_tool_{name}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_preflight_write_does_not_print_account_id(tmp_path, monkeypatch, capsys):
    mod = _load_tool("preflight_write")
    token_file = tmp_path / "rw.token"
    token_file.write_text("tok", encoding="utf-8")
    token_file.chmod(0o600)

    meta = {
        "generated_at": "2026-12-31T00:00:00Z",
        "user": {
            "id": "acct-secret-424242",
            "data_updated_at": "2026-12-31T00:00:00Z",
            "subscription": {"active": True, "type": "lifetime", "max_level_granted": 60},
        },
        "counts": {"fetched": 3, "total_count_api": 3, "counts_match": True},
        "comparison": {
            "previous_snapshot": "/tmp/x",
            "previous_account_id": "acct-secret-424242",
            "same_account": True,
            "unchanged": True,
        },
    }

    class _FakeClient:
        def __init__(self, *_a, **_k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(mod, "load_write_token", lambda _p: "tok")
    monkeypatch.setattr(mod, "WaniKaniClient", _FakeClient)
    monkeypatch.setattr(mod, "fetch_prewipe_snapshot", lambda *a, **k: meta)

    rc = mod.main(["--token-file", str(token_file), "--out", str(tmp_path / "prewipe")])
    assert rc == 0
    out = capsys.readouterr().out
    assert "acct-secret-424242" not in out
    payload = json.loads(out[out.index("{", out.index("}") + 1):])
    assert "id" not in payload["user"]
    assert payload["user"]["subscription"] == {
        "active": True,
        "type": "lifetime",
        "max_level_granted": 60,
    }
    assert payload["comparison"]["previous_account_id"] == "[local]"
    assert payload["comparison"]["same_account"] is True


def test_write_ops_redacts_account_id_and_bearer(tmp_path, capsys):
    mod = _load_tool("write_ops")
    payload = {
        "account_id": "acct-secret-424242",
        "items": [{"account_id": "acct-secret-424242", "error": "Authorization: Bearer TOPSECRET"}],
        "run": {"account_id": None, "run_id": "r1"},
    }
    mod._print_json(payload)
    out = capsys.readouterr().out
    assert "acct-secret-424242" not in out
    assert "TOPSECRET" not in out
    parsed = json.loads(out)
    assert parsed["account_id"] == "[local]"
    assert parsed["items"][0]["account_id"] == "[local]"
    assert parsed["items"][0]["error"] == "Authorization: Bearer [REDACTED]"
    assert parsed["run"]["account_id"] is None

    # end-to-end: ``status --run-id`` reads the journal and must not echo the account id
    journal_path = tmp_path / "journal" / "write.sqlite"
    j = Journal(journal_path)
    try:
        j.create_run("run-1", "replace", account_id="acct-secret-999")
    finally:
        j.close()
    rc = mod.main(["status", "--journal", str(journal_path), "--run-id", "run-1"])
    assert rc == 0
    status_out = capsys.readouterr().out
    assert "acct-secret-999" not in status_out
    assert "[local]" in status_out


# -- P3-16: sources download verifies sha256 immediately, never leaves bad files ---


def _sample_source_defs(monkeypatch):
    monkeypatch.setattr(
        sources,
        "SOURCE_DEFS",
        {"sample": {"filename": "sample.bin", "url": "https://example.test/sample.bin"}},
    )


def test_sources_download_verifies_sha_and_follows_redirects(tmp_path, monkeypatch):
    _sample_source_defs(monkeypatch)
    lock_path = tmp_path / "sources.lock.json"
    lock_path.write_text(
        json.dumps(
            {"sources": {"sample": {"filename": "sample.bin", "sha256": sources.sha256_bytes(b"hello")}}}
        ),
        encoding="utf-8",
    )
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.host == "example.test":
            return httpx.Response(302, headers={"Location": "https://cdn.example.test/sample.bin"})
        return httpx.Response(200, content=b"hello")

    fetched = sources.download_missing(
        tmp_path / "sources", lock_path=lock_path, transport=httpx.MockTransport(handler)
    )
    assert fetched == ["sample.bin"]
    assert seen == [
        "https://example.test/sample.bin",
        "https://cdn.example.test/sample.bin",
    ]
    target = tmp_path / "sources" / "sample.bin"
    assert target.read_bytes() == b"hello"
    assert not (tmp_path / "sources" / "sample.bin.part").exists()


def test_sources_download_mismatch_leaves_no_file(tmp_path, monkeypatch):
    _sample_source_defs(monkeypatch)
    lock_path = tmp_path / "sources.lock.json"
    lock_path.write_text(
        json.dumps({"sources": {"sample": {"filename": "sample.bin", "sha256": "0" * 64}}}),
        encoding="utf-8",
    )

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"tampered")

    out_dir = tmp_path / "sources"
    with pytest.raises(ValueError, match="sha256 mismatch"):
        sources.download_missing(out_dir, lock_path=lock_path, transport=httpx.MockTransport(handler))
    assert not (out_dir / "sample.bin").exists()
    assert list(out_dir.glob("*.part")) == []

    # an existing file is never overwritten
    out_dir.mkdir(parents=True, exist_ok=True)
    existing = out_dir / "sample.bin"
    existing.write_bytes(b"original")
    assert sources.download_missing(
        out_dir, lock_path=lock_path, transport=httpx.MockTransport(handler)
    ) == []
    assert existing.read_bytes() == b"original"


def test_sources_download_refuses_without_lock_hash(tmp_path, monkeypatch):
    _sample_source_defs(monkeypatch)
    lock_path = tmp_path / "sources.lock.json"
    lock_path.write_text(json.dumps({"sources": {}}), encoding="utf-8")

    def handler(_request: httpx.Request) -> httpx.Response:  # pragma: no cover - must not run
        raise AssertionError("download must not start without a pinned sha256")

    with pytest.raises(ValueError, match="no sha256"):
        sources.download_missing(
            tmp_path / "sources", lock_path=lock_path, transport=httpx.MockTransport(handler)
        )


# -- P3-17: CI least privilege + actions pinned by full commit SHA ------------------


def test_ci_workflow_permissions_and_pinned_actions():
    wf = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "permissions:\n  contents: read" in wf
    uses = re.findall(r"uses:\s*([^\s#]+)", wf)
    assert uses
    for ref in uses:
        name, _, version = ref.partition("@")
        assert re.fullmatch(r"[0-9a-f]{40}", version), ref
        assert "# v" in wf.split(ref, 1)[1].splitlines()[0], f"missing version comment for {ref}"
