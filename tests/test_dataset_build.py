"""Release assembly: editing + overrides -> dataset/manifest/SHA256SUMS."""

from __future__ import annotations

import json
from pathlib import Path

from krabiki.dataset import validate_release
from krabiki.editing import build_release, sha256_json, source_fingerprint

ROOT = Path(__file__).resolve().parents[1]


def sources():
    lock = json.loads((ROOT / "sources.lock.json").read_text(encoding="utf-8"))
    s = lock["sources"]
    return [
        {
            "name": "Колобок 400k",
            "role": "dictionary",
            "edition": "Rich (Yomitan)",
            "version": "v1.0.1",
            "url": "https://github.com/ganqqwerty/jp-ru-kolobok-dictionary/releases/tag/v1.0.1",
            "license": "CC-BY-SA-4.0",
            "sha256": s["kolobok_v1.0.1_yomitan_rich"]["sha256"],
        },
        {
            "name": "Jitendex",
            "role": "upstream",
            "version": "as included in Колобок 400k v1.0.1",
            "url": "https://jitendex.org/",
            "license": "CC-BY-SA-4.0",
        },
        {
            "name": "EDRDG JMdict",
            "role": "upstream",
            "version": "created 2026-12-30",
            "url": "https://www.edrdg.org/pub/Nihongo/JMdict_e.gz",
            "license": "EDRDG general dictionary licence / CC-BY-SA-4.0 (designated components)",
            "sha256": s["jmdict_e"]["sha256"],
        },
        {
            "name": "EDRDG KANJIDIC2",
            "role": "dictionary",
            "version": "file_version 4, database_version 2026-364",
            "url": "https://www.edrdg.org/kanjidic/kanjidic2.xml.gz",
            "license": "EDRDG general dictionary licence / CC-BY-SA-4.0 (designated components)",
            "sha256": s["kanjidic2"]["sha256"],
        },
    ]


def edit_record(sid, answers, *, status="approved", qa_verdict="accept", fp=None, review_reasons=None):
    fp = fp or source_fingerprint(
        {
            "object": "vocabulary",
            "characters": f"語{sid}",
            "meanings": [{"meaning": f"Meaning {sid}", "accepted_answer": True}],
            "readings": [],
            "parts_of_speech": ["noun"],
        }
    )
    return {
        "subject_id": sid,
        "subject_type": "vocabulary",
        "level": 1,
        "source_version": "snapshot-2026-12-30+kolobok-v1.0.1",
        "source_fingerprint": fp,
        "provenance": {
            "strategy": "dictionary_selection",
            "source": "kolobok",
            "dictionary_version": "Колобок 400k v1.0.1 Rich",
            "dictionary_sha256": "f0e8a6d8823398401994d0c7738aee4dca83b225bf276f9b08282cafbbac68b7",
            "candidate_sequence_ids": [1],
            "sense_refs": [{"sequence": 1, "sense_idx": 1}],
            "batch_id": "gen-001",
            "generated_by": "pi-agent",
            "generated_at": "2026-12-31T00:00:00Z",
            "prompt_versions": {"guidelines": "2.0", "generation": "2.0", "qa": "2.0"},
            "input_hash": sha256_json({"i": sid}),
            "output_hash": sha256_json({"o": sid}),
        },
        "russian_synonyms": list(answers),
        "reasons": ["x"],
        "status": status,
        "review_reasons": list(review_reasons or ["exact"]),
        "qa": {
            "agent": {
                "verdict": qa_verdict,
                "acceptable": qa_verdict == "accept",
                "issues": [] if qa_verdict == "accept" else ["wrong_meaning"],
                "corrected_answers": [] if qa_verdict == "accept" else ["исправлено"],
                "comment": "",
                "checked_at": "2026-12-31T00:10:00Z",
            }
        },
        "manual_override": False,
        "overrides": [],
        "created_at": "2026-12-31T00:00:00Z",
        "updated_at": "2026-12-31T00:00:00Z",
        "reviewed_at": "2026-12-31T00:10:00Z",
    }


def test_build_release_idempotent_and_validator(tmp_path):
    records = [
        edit_record(2, ["два"]),
        edit_record(1, ["один", "единица"]),
    ]
    kwargs = dict(
        dataset_version="1.0.0",
        manifest_sources=sources(),
        source_snapshot_at="2026-12-30T12:20:41Z",
        generated_at="2026-12-31T02:00:00Z",
        changelog="Первый релиз",
        counts={"vocabulary": 2},
        expected_count=2,
    )
    out1 = tmp_path / "out1"
    report1 = build_release(records, [], out_dir=out1, **kwargs)
    assert report1["ok"] is True
    assert report1["subject_count"] == 2
    files = {p.name for p in out1.iterdir()}
    assert files == {"dataset.json", "manifest.json", "SHA256SUMS"}
    data1 = (out1 / "dataset.json").read_bytes()
    assert data1.decode("utf-8").startswith('[{"subject_id":1,"meaning_synonyms":["один","единица"]}')
    manifest = json.loads((out1 / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["subject_count"] == 2
    assert manifest["counts"] == {"vocabulary": 2}
    assert manifest["changelog"] == "Первый релиз"
    checksums = (out1 / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    assert len(checksums) == 2
    assert checksums[0].split()[1] == "dataset.json"
    validation = validate_release(
        out1 / "dataset.json", out1 / "manifest.json", expected_count=2
    )
    assert validation["valid"] is True

    out2 = tmp_path / "out2"
    report2 = build_release(list(reversed(records)), [], out_dir=out2, **kwargs)
    assert report2["ok"] is True
    assert (out2 / "dataset.json").read_bytes() == data1
    assert report2["sha256"] == report1["sha256"]
    assert report2["manifest_sha256"] == report1["manifest_sha256"]


def test_build_release_gate_blocks_and_override_applies(tmp_path):
    kwargs = dict(
        dataset_version="1.0.0",
        manifest_sources=sources(),
        source_snapshot_at="2026-12-30T12:20:41Z",
        generated_at="2026-12-31T02:00:00Z",
    )
    # Not approved blocks.
    r = build_release([edit_record(1, ["один"], status="qa_revise")], [], out_dir=tmp_path / "a", **kwargs)
    assert r["ok"] is False
    assert any(e["code"] == "not_approved" for e in r["errors"])

    # QA revise without override blocks.
    r = build_release([edit_record(1, ["один"], qa_verdict="revise")], [], out_dir=tmp_path / "b", **kwargs)
    assert r["ok"] is False
    assert any(e["code"] == "qa_not_accept" for e in r["errors"])

    # Unjustified warning blocks; justified warning passes.
    long_ru = "а" * 48  # 48 chars -> long_answer warning
    r = build_release([edit_record(1, [long_ru])], [], out_dir=tmp_path / "c", **kwargs)
    assert r["ok"] is False
    assert any(
        e["code"] == "unjustified_warning:long_answer" for e in r["errors"]
    )
    r = build_release(
        [edit_record(1, [long_ru], review_reasons=["exact", "long_answer"])],
        [],
        out_dir=tmp_path / "d",
        **kwargs,
    )
    assert r["ok"] is True

    # Active override beats failed generation and marks manual_override.
    override = {
        "subject_id": 1,
        "meaning_synonyms": ["один"],
        "reason_code": "manual_review",
        "note": "исправлено",
        "author": "maintainer",
        "created_at": "2026-12-31T03:00:00Z",
        "supersedes": None,
    }
    r = build_release(
        [edit_record(1, ["неверно"], qa_verdict="revise")],
        [override],
        out_dir=tmp_path / "e",
        **kwargs,
    )
    assert r["ok"] is True
    data = json.loads((tmp_path / "e" / "dataset.json").read_text(encoding="utf-8"))
    assert data == [{"subject_id": 1, "meaning_synonyms": ["один"]}]

    # expected_count mismatch blocks.
    r = build_release([edit_record(1, ["один"])], [], out_dir=tmp_path / "f", expected_count=9431, **kwargs)
    assert r["ok"] is False
    assert any(e["code"] == "count_mismatch" for e in r["errors"])


def test_build_dataset_cli_requires_version_and_changelog(tmp_path):
    """A bare run must not silently rewrite manifest.json as an old release."""
    import subprocess
    import sys

    proc = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "build_dataset.py")],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        timeout=60,
    )
    assert proc.returncode == 2
    assert "--dataset-version" in proc.stderr
    assert "--changelog" in proc.stderr
    assert not (tmp_path / "manifest.json").exists()
