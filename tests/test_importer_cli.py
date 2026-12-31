"""Importer and user CLI tests (offline, mock HTTP, no real tokens)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import krabiki.cli as cli
from conftest import TOKEN, FakeWaniKani, make_client
from krabiki.dataset import build_manifest, canonical_dataset_bytes, write_manifest
from krabiki.importer import (
    SubscriptionError,
    TokenInputError,
    build_import_plan,
    check_account_subscription,
    parse_levels,
    parse_subject_ids,
    resolve_token,
    verify_run_collection,
)
from krabiki.journal import Journal, JournalLock

SOURCES = [
    {
        "name": "Колобок 400k",
        "role": "dictionary",
        "version": "v1.0.1",
        "url": "https://example.invalid/kolobok",
        "license": "CC-BY-SA-4.0",
        "sha256": "f0e8a6d8823398401994d0c7738aee4dca83b225bf276f9b08282cafbbac68b7",
    },
    {
        "name": "Jitendex",
        "role": "upstream",
        "version": "as included",
        "url": "https://jitendex.org/",
        "license": "CC-BY-SA-4.0",
    },
    {
        "name": "EDRDG JMdict",
        "role": "upstream",
        "version": "created 2026-12-30",
        "url": "https://www.edrdg.org/pub/Nihongo/JMdict_e.gz",
        "license": "EDRDG general dictionary licence / CC-BY-SA-4.0 (designated components)",
        "sha256": "2c0cb0f0deaae6dd70afb8d16f78ed105350ca6604f90ec35831e760372b1198",
    },
    {
        "name": "EDRDG KANJIDIC2",
        "role": "dictionary",
        "version": "file_version 4, database_version 2026-364",
        "url": "https://www.edrdg.org/kanjidic/kanjidic2.xml.gz",
        "license": "EDRDG general dictionary licence / CC-BY-SA-4.0 (designated components)",
        "sha256": "5a9e462c2f4ea3509ce43571b26b1a24a3afb364e91191a5ba86d8c38a290e47",
    },
]


def make_dataset(tmp_path, records, version="1.0.0"):
    data = canonical_dataset_bytes(records)
    manifest = build_manifest(
        data,
        subject_count=len(records),
        dataset_version=version,
        generated_at="2026-12-31T00:00:00Z",
        source_snapshot_at="2026-12-30T12:20:41Z",
        sources=SOURCES,
    )
    ds = tmp_path / "dataset.json"
    mf = tmp_path / "manifest.json"
    ds.write_bytes(data)
    write_manifest(mf, manifest)
    return ds, mf


def make_token(tmp_path):
    p = tmp_path / "rw.token"
    p.write_text(TOKEN, encoding="utf-8")
    p.chmod(0o600)
    return p


def make_fake(**kwargs):
    subjects = kwargs.pop(
        "subjects",
        [
            {"id": 10, "object": "vocabulary", "level": 1},
            {"id": 11, "object": "vocabulary", "level": 2},
            {"id": 12, "object": "vocabulary", "level": 5},
            {"id": 13, "object": "kanji", "level": 1, "hidden_at": "2026-07-15T00:00:00Z"},
            {"id": 14, "object": "vocabulary", "level": 60},
        ],
    )
    materials = kwargs.pop(
        "materials",
        [
            {"id": 100, "subject_id": 10, "synonyms": ["старое"], "meaning_note": "заметка"},
            {"id": 101, "subject_id": 13, "synonyms": ["скрытое"]},
        ],
    )
    fake = FakeWaniKani(materials, subjects=subjects, page_size=1000, **kwargs)
    return fake


def use_fake(monkeypatch, fake):
    def factory(token, **kwargs):
        return make_client(fake.handler)

    monkeypatch.setattr(cli, "build_client", factory)


def sample_records():
    return [
        {"subject_id": 10, "meaning_synonyms": ["открывать"]},
        {"subject_id": 11, "meaning_synonyms": ["новый"]},
        {"subject_id": 12, "meaning_synonyms": ["пять"]},
        {"subject_id": 13, "meaning_synonyms": ["скрытый"]},
        {"subject_id": 14, "meaning_synonyms": ["шестьдесят"]},
    ]


def test_parse_levels_and_subject_ids():
    assert parse_levels("1-3,5") == {1, 2, 3, 5}
    assert parse_levels(None) is None and parse_levels("") is None
    with pytest.raises(ValueError):
        parse_levels("0-3")
    with pytest.raises(ValueError):
        parse_levels("abc")
    with pytest.raises(ValueError):
        parse_levels("5-1")
    assert parse_subject_ids("10, 11,10") == [10, 11]
    assert parse_subject_ids(None) is None
    with pytest.raises(ValueError):
        parse_subject_ids("0")


def test_parse_levels_accepts_unicode_dashes():
    assert parse_levels("41–50") == set(range(41, 51))  # en dash (GUI chip)
    assert parse_levels("1—3") == {1, 2, 3}  # em dash
    assert parse_levels("5−6") == {5, 6}  # minus sign


def test_wipe_plan_respects_levels_filter():
    fake = FakeWaniKani(
        materials=[
            {"id": 100, "subject_id": 10, "synonyms": ["старое"]},
            {"id": 101, "subject_id": 12, "synonyms": ["пятый уровень"]},
        ],
        subjects=[
            {"id": 10, "object": "vocabulary", "level": 1},
            {"id": 12, "object": "vocabulary", "level": 5},
        ],
        page_size=1000,
    )
    client = make_client(fake.handler)
    try:
        plan = build_import_plan(client, None, mode="wipe", levels={1})
        assert plan["summary"]["writes"] == 1
        assert [it["subject_id"] for it in plan["items"] if it["op"] == "update"] == [10]
        assert all(it["subject_id"] != 12 for it in plan["items"])
        # without the filter both materials are wiped
        plan_all = build_import_plan(client, None, mode="wipe")
        assert plan_all["summary"]["writes"] == 2
    finally:
        client.close()


@pytest.mark.parametrize("mode", ["replace", "merge"])
def test_cli_dry_run_hidden_policy_wipe_prints_error_exit_2(
    tmp_path, monkeypatch, capsys, mode
):
    fake = make_fake(subscription={"max_level_granted": 5})
    use_fake(monkeypatch, fake)
    ds, mf = make_dataset(tmp_path, sample_records())
    token_file = make_token(tmp_path)
    out_plan = tmp_path / "plan.json"
    rc = cli.main(
        [
            "dry-run",
            "--dataset",
            str(ds),
            "--mode",
            mode,
            "--hidden-policy",
            "wipe",
            "--token-file",
            str(token_file),
            "--out",
            str(out_plan),
        ]
    )
    assert rc == 2
    err = capsys.readouterr().err
    assert err.startswith("ERROR: ")
    assert "hidden_policy" in err
    assert "Traceback" not in err
    assert not out_plan.exists()
    assert fake.writes() == 0


def test_cli_apply_rejects_invalid_plan_before_network_or_journal(
    tmp_path, monkeypatch, capsys
):
    fake = make_fake()
    use_fake(monkeypatch, fake)
    token_file = make_token(tmp_path)
    journal_path = tmp_path / "journal" / "write.sqlite"
    plan_path = tmp_path / "bad-plan.json"
    plan_path.write_text(
        json.dumps({"plan_version": 99, "mode": "replace", "items": []}),
        encoding="utf-8",
    )
    rc = cli.main(
        [
            "apply",
            "--plan",
            str(plan_path),
            "--execute",
            "--token-file",
            str(token_file),
            "--journal",
            str(journal_path),
        ]
    )
    assert rc == 2
    err = capsys.readouterr().err
    assert err.startswith("ERROR: ")
    assert "plan_version" in err
    assert "Traceback" not in err
    assert fake.requests == [] and fake.writes() == 0
    assert not journal_path.exists()


def test_cli_apply_rejects_broken_items_before_any_write(tmp_path, monkeypatch, capsys):
    fake = make_fake(subscription={"max_level_granted": 5})
    use_fake(monkeypatch, fake)
    ds, mf = make_dataset(tmp_path, sample_records())
    token_file = make_token(tmp_path)
    plan_path = tmp_path / "plan.json"
    assert cli.main(
        [
            "dry-run",
            "--dataset",
            str(ds),
            "--mode",
            "replace",
            "--token-file",
            str(token_file),
            "--out",
            str(plan_path),
        ]
    ) == 0
    capsys.readouterr()
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    plan["items"][0]["target"] = "not-a-list"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    requests_before = len(fake.requests)
    journal_path = tmp_path / "journal" / "write.sqlite"
    rc = cli.main(
        [
            "apply",
            "--plan",
            str(plan_path),
            "--execute",
            "--token-file",
            str(token_file),
            "--journal",
            str(journal_path),
        ]
    )
    assert rc == 2
    err = capsys.readouterr().err
    assert err.startswith("ERROR: ") and "target" in err
    assert "Traceback" not in err
    assert len(fake.requests) == requests_before
    assert fake.writes() == 0
    assert not journal_path.exists()


def test_resolve_token_file_and_masked_prompt(tmp_path):
    token_file = make_token(tmp_path)
    assert resolve_token(token_file) == TOKEN
    seen_prompts = []

    def fake_prompt(msg):
        seen_prompts.append(msg)
        return "  masked-secret  "

    token = resolve_token(
        None, default_path=tmp_path / "missing.token", prompt_fn=fake_prompt
    )
    assert token == "masked-secret"
    assert seen_prompts and "masked-secret" not in seen_prompts[0]
    with pytest.raises(TokenInputError):
        resolve_token(None, default_path=tmp_path / "missing.token", prompt_fn=lambda m: "")
    with pytest.raises(TokenInputError):
        resolve_token(None, default_path=tmp_path / "missing.token", allow_prompt=False)


def test_account_subscription_checks():
    fake = make_fake()
    client = make_client(fake.handler)
    try:
        info = check_account_subscription(client)
        assert info["account_id"] == "acct-test-0001"
        assert info["max_level_granted"] == 60
    finally:
        client.close()
    fake.subscription["active"] = False
    client = make_client(fake.handler)
    try:
        with pytest.raises(SubscriptionError):
            check_account_subscription(client)
    finally:
        client.close()
    fake.subscription["active"] = True
    fake.subscription.pop("max_level_granted")
    client = make_client(fake.handler)
    try:
        with pytest.raises(SubscriptionError):
            check_account_subscription(client)
    finally:
        client.close()


def test_dry_run_cli_replace_filters_hidden_and_above_max_level(tmp_path, monkeypatch, capsys):
    fake = make_fake(subscription={"max_level_granted": 5})
    use_fake(monkeypatch, fake)
    ds, mf = make_dataset(tmp_path, sample_records())
    token_file = make_token(tmp_path)
    out_plan = tmp_path / "plan.json"
    rc = cli.main(
        [
            "dry-run",
            "--dataset",
            str(ds),
            "--mode",
            "replace",
            "--token-file",
            str(token_file),
            "--out",
            str(out_plan),
        ]
    )
    assert rc == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    s = payload["summary"]
    assert payload["mode"] == "replace"
    assert s["put"] == 1 and s["post"] == 2 and s["skip"] == 1  # 10, 11, 12, 13 skipped
    assert s["skip_reasons"] == {"hidden_subject": 1}
    assert s["skipped_above_max_level"] == 1  # subject 14 (level 60)
    assert s["writes"] == 3
    assert "estimated_human_at_48rpm" in s
    assert payload["source"]["dataset_version"] == "1.0.0"
    assert TOKEN not in captured.out and TOKEN not in captured.err
    plan = json.loads(out_plan.read_text(encoding="utf-8"))
    assert plan["plan_version"] == 1
    by_id = {it["subject_id"]: it for it in plan["items"]}
    assert 14 not in by_id
    assert by_id[13]["op"] == "skip" and "hidden_subject" in by_id[13]["reasons"]
    assert fake.writes() == 0
    assert all(r["method"] == "GET" for r in fake.requests)


def test_dry_run_cli_levels_filter_and_wipe(tmp_path, monkeypatch, capsys):
    fake = make_fake(subscription={"max_level_granted": 5})
    use_fake(monkeypatch, fake)
    ds, mf = make_dataset(tmp_path, sample_records())
    token_file = make_token(tmp_path)
    out_plan = tmp_path / "plan.json"
    rc = cli.main(
        [
            "dry-run",
            "--dataset",
            str(ds),
            "--mode",
            "replace",
            "--levels",
            "1-2",
            "--token-file",
            str(token_file),
            "--out",
            str(out_plan),
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    s = payload["summary"]
    # selected levels 1-2: subjects 10, 11, 13 only; 12 and 14 filtered out.
    assert s["total_items"] == 3
    assert s["put"] == 1 and s["post"] == 1 and s["skip"] == 1
    assert s["skipped_outside_selected_levels"] == 2

    # wipe mode does not need a dataset; skips hidden and empty materials.
    out_wipe = tmp_path / "wipe.json"
    rc = cli.main(
        [
            "dry-run",
            "--mode",
            "wipe",
            "--token-file",
            str(token_file),
            "--out",
            str(out_wipe),
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    s = payload["summary"]
    assert s["put"] == 1 and s["skip"] == 1  # material 100 wiped; hidden 13 skipped
    assert s["skip_reasons"] == {"hidden_subject": 1}


def test_cli_apply_requires_execute_and_lock_and_applies_with_progress(
    tmp_path, monkeypatch, capsys
):
    fake = make_fake(subscription={"max_level_granted": 5})
    use_fake(monkeypatch, fake)
    ds, mf = make_dataset(tmp_path, sample_records())
    token_file = make_token(tmp_path)
    plan_path = tmp_path / "plan.json"
    assert cli.main(
        [
            "dry-run",
            "--dataset",
            str(ds),
            "--mode",
            "replace",
            "--token-file",
            str(token_file),
            "--out",
            str(plan_path),
        ]
    ) == 0
    capsys.readouterr()
    journal_path = tmp_path / "journal" / "write.sqlite"

    # Without --execute: exit 2, no writes, no journal.
    rc = cli.main(
        ["apply", "--plan", str(plan_path), "--token-file", str(token_file), "--journal", str(journal_path)]
    )
    assert rc == 2
    assert fake.writes() == 0
    assert not journal_path.exists()
    assert "--execute" in capsys.readouterr().err

    # Busy lock: exit 3, no writes.
    lock = JournalLock(tmp_path / "journal" / "write.sqlite.lock").acquire()
    try:
        rc = cli.main(
            [
                "apply",
                "--plan",
                str(plan_path),
                "--execute",
                "--token-file",
                str(token_file),
                "--journal",
                str(journal_path),
            ]
        )
    finally:
        lock.release()
    assert rc == 3
    assert fake.writes() == 0
    assert "lock" in capsys.readouterr().err.lower()

    # Real apply via CLI.
    rc = cli.main(
        [
            "apply",
            "--plan",
            str(plan_path),
            "--execute",
            "--token-file",
            str(token_file),
            "--journal",
            str(journal_path),
        ]
    )
    assert rc == 0
    out = capsys.readouterr()
    summary = json.loads(out.out)
    assert summary["status"] == "completed"
    assert summary["counts"] == {"applied": 3}
    assert "progress" in out.err
    assert TOKEN not in out.out and TOKEN not in out.err
    assert fake.synonyms(10) == ["открывать"]
    assert fake.notes(10) == ("заметка", "")
    assert fake.synonyms(11) == ["новый"] and fake.synonyms(12) == ["пять"]
    assert fake.synonyms(13) == ["скрытое"]
    assert fake.writes() == 3
    assert TOKEN.encode() not in journal_path.read_bytes()

    # No token persisted anywhere in journal; status works locally without token.
    rc = cli.main(["status", "--journal", str(journal_path)])
    assert rc == 0
    runs = json.loads(capsys.readouterr().out)
    assert runs[0]["mode"] == "replace" and runs[0]["status"] == "completed"
    rc = cli.main(["status", "--journal", str(journal_path), "--run-id", summary["run_id"]])
    assert rc == 0
    detail = json.loads(capsys.readouterr().out)
    assert detail["statuses"] == {"applied": 3}

    # verify via full collection GET.
    rc = cli.main(
        ["verify", "--run-id", summary["run_id"], "--token-file", str(token_file), "--journal", str(journal_path)]
    )
    assert rc == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is True and report["checked"] == 3 and report["matched"] == 3

    # rollback via CLI restores before arrays and empties created material.
    rc = cli.main(
        [
            "rollback",
            "--run-id",
            summary["run_id"],
            "--execute",
            "--token-file",
            str(token_file),
            "--journal",
            str(journal_path),
        ]
    )
    assert rc == 0
    rb = json.loads(capsys.readouterr().out)
    assert rb["status"] == "completed"
    assert fake.synonyms(10) == ["старое"]
    assert fake.synonyms(11) == []
    assert fake.notes(10) == ("заметка", "")


def test_cli_apply_stops_on_inactive_subscription(tmp_path, monkeypatch, capsys):
    fake = make_fake(subscription={"max_level_granted": 5})
    use_fake(monkeypatch, fake)
    ds, mf = make_dataset(tmp_path, sample_records())
    token_file = make_token(tmp_path)
    plan_path = tmp_path / "plan.json"
    assert cli.main(
        [
            "dry-run",
            "--dataset",
            str(ds),
            "--mode",
            "replace",
            "--token-file",
            str(token_file),
            "--out",
            str(plan_path),
        ]
    ) == 0
    capsys.readouterr()
    fake.subscription["active"] = False
    rc = cli.main(
        [
            "apply",
            "--plan",
            str(plan_path),
            "--execute",
            "--token-file",
            str(token_file),
            "--journal",
            str(tmp_path / "journal" / "write.sqlite"),
        ]
    )
    assert rc == 1
    assert fake.writes() == 0
    assert "subscription" in capsys.readouterr().err.lower()


def test_cli_resume_and_restore_lock_and_execute(tmp_path, monkeypatch, capsys):
    fake = make_fake(subscription={"max_level_granted": 5})
    use_fake(monkeypatch, fake)
    ds, mf = make_dataset(tmp_path, sample_records())
    token_file = make_token(tmp_path)
    journal_path = tmp_path / "journal" / "write.sqlite"
    # Missing run id / missing snapshot errors.
    assert cli.main(["resume", "--run-id", "nope", "--token-file", str(token_file), "--journal", str(journal_path)]) == 2
    assert cli.main(["rollback", "--run-id", "nope", "--token-file", str(token_file), "--journal", str(journal_path)]) == 2
    assert cli.main(
        ["restore", "--snapshot-dir", str(tmp_path), "--subject-ids", "10", "--token-file", str(token_file), "--journal", str(journal_path)]
    ) == 2
    capsys.readouterr()


def test_build_import_plan_with_offline_materials():
    fake = make_fake(subscription={"max_level_granted": 5})
    client = make_client(fake.handler)
    try:
        plan = build_import_plan(
            client,
            sample_records(),
            mode="replace",
            limit=8,
            dataset_version="1.0.0",
        )
        assert plan["summary"]["put"] == 1 and plan["summary"]["post"] == 2
        assert plan["summary"]["skipped_above_max_level"] == 1
        assert plan["source"]["dataset_version"] == "1.0.0"
    finally:
        client.close()
