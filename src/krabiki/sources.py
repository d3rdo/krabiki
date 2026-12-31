"""Dictionary sources: download, verification and ``sources.lock.json`` (T1.6).

Usage::

    python -m krabiki.sources [--dir data/sources] [--out sources.lock.json] [--check]
    python -m krabiki.sources --download      # fetch missing files (kept out of git)

The lock file records the version, origin, size and SHA-256 of every source
archive.  The archives themselves live in ``data/sources/`` (git-ignored).
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .baseline import REPORT_SOURCE_SHA256

KOLOBOK_BASE = "https://github.com/ganqqwerty/jp-ru-kolobok-dictionary/releases/download/v1.0.1"

# key -> fixed metadata (URL, version labels, upstream facts)
SOURCE_DEFS: dict[str, dict[str, Any]] = {
    "kolobok_v1.0.1_yomitan_rich": {
        "title": "Колобок 400k — полный (Yomitan, Rich)",
        "version": "1.0.1",
        "url": f"{KOLOBOK_BASE}/jp-ru-kolobok-400k-v1.0.1-yomitan.zip",
        "filename": "jp-ru-kolobok-400k-v1.0.1-yomitan.zip",
        "published_at": "2026-08-21T12:35:29Z",
        "license": "CC BY-SA 4.0",
        "report_hash_key": "kolobok_v1.0.1_yomitan",
        "kind": "yomitan",
    },
    "kolobok_v1.0.1_yomitan_light": {
        "title": "Колобок 400k — облегчённый (Yomitan, Light)",
        "version": "1.0.1",
        "url": f"{KOLOBOK_BASE}/jp-ru-kolobok-400k-v1.0.1-yomitan-light.zip",
        "filename": "jp-ru-kolobok-400k-v1.0.1-yomitan-light.zip",
        "published_at": "2026-08-21T12:35:29Z",
        "license": "CC BY-SA 4.0",
        "report_hash_key": "kolobok_v1.0.1_yomitan_light",
        "kind": "yomitan",
    },
    "warodai_txt": {
        "title": "Warodai — исходный TXT",
        "version": "сборка 2026-10-22",
        "url": "https://www.warodai.ru/download/warodai_txt.zip",
        "filename": "warodai_txt.zip",
        "build_date": "2026-10-22",
        "license": "CC BY-NC-ND 3.0",
        "report_hash_key": "warodai_txt_2026-10-22",
        "kind": "warodai",
    },
    "jmdict_e": {
        "title": "JMdict (english)",
        "version": None,  # filled from the XML comment (creation date)
        "url": "https://www.edrdg.org/pub/Nihongo/JMdict_e.gz",
        "filename": "JMdict_e.gz",
        "license": "EDRDG general dictionary licence (CC BY-SA 4.0 for designated components)",
        "last_modified_http": "Wed, 30 Dec 2026 03:30:21 GMT",
        "report_hash_key": "jmdict_e",
        "kind": "jmdict",
    },
    "kanjidic2": {
        "title": "KANJIDIC2",
        "version": "file_version 4, database_version 2026-364",
        "url": "https://www.edrdg.org/kanjidic/kanjidic2.xml.gz",
        "filename": "kanjidic2.xml.gz",
        "license": "EDRDG general dictionary licence (CC BY-SA 4.0 for designated components)",
        "last_modified_http": "Wed, 30 Dec 2026 02:35:03 GMT",
        "report_hash_key": "kanjidic2",
        "kind": "kanjidic2",
    },
    "kolobok_sha256sums": {
        "title": "Колобок v1.0.1 — SHA256SUMS",
        "version": "1.0.1",
        "url": f"{KOLOBOK_BASE}/jp-ru-kolobok-400k-v1.0.1-SHA256SUMS.txt",
        "filename": "jp-ru-kolobok-400k-v1.0.1-SHA256SUMS.txt",
        "license": None,
        "kind": "sha256sums",
    },
}


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# -- per-source metadata extractors --------------------------------------------


def _inspect_yomitan(path: Path) -> dict[str, Any]:
    info: dict[str, Any] = {}
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        index = json.loads(z.read("index.json").decode("utf-8"))
        info["title"] = index.get("title")
        info["revision"] = index.get("revision")
        info["author"] = index.get("author")
        info["format"] = index.get("format")
        info["sequenced"] = index.get("sequenced")
        info["source_language"] = index.get("sourceLanguage")
        info["target_language"] = index.get("targetLanguage")
        info["description"] = index.get("description")
        info["attribution"] = index.get("attribution")
        m = re.search(r"компиляции \(UTC\): (\S+Z)", index.get("description", ""))
        if m:
            info["compiled_at"] = m.group(1)
        banks = sorted(
            (n for n in names if n.startswith("term_bank_")),
            key=lambda s: int(s.split("_")[-1].split(".")[0]),
        )
        rows = 0
        for bank in banks:
            with z.open(bank) as fh:
                rows += len(json.load(fh))
        info["files_total"] = len(names)
        info["term_banks"] = len(banks)
        info["term_rows"] = rows
    return info


def _inspect_warodai(path: Path) -> dict[str, Any]:
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        name = next((n for n in names if n.lower().endswith(".txt")), names[0])
        data = z.read(name)
    text = data.decode("utf-16")
    lines = text.splitlines()
    header_re = re.compile(r"〔\d{3}-\d{2}-\d{2}〕\s*$")
    headers = sum(1 for line in lines if header_re.search(line))
    license_line = next((l.strip(" *") for l in lines[:10] if "licensed under" in l), None)
    return {
        "inner_file": name,
        "inner_bytes": len(data),
        "sha256_inner": sha256_bytes(data),
        "lines": len(lines),
        "encoding": "UTF-16 with BOM",
        "entry_headers": headers,
        "license_text": license_line,
    }


def _inspect_jmdict(path: Path) -> dict[str, Any]:
    with gzip.open(path, "rb") as fh:
        raw = fh.read()
    m = re.search(rb"JMdict created: (\d{4}-\d{2}-\d{2})", raw[:40000])
    created = m.group(1).decode() if m else None
    entries = raw.count(b"<ent_seq>")
    return {
        "version": f"created {created}" if created else None,
        "created": created,
        "entries": entries,
        "uncompressed_bytes": len(raw),
        "sha256_uncompressed": sha256_bytes(raw),
    }


def _inspect_kanjidic2(path: Path) -> dict[str, Any]:
    with gzip.open(path, "rb") as fh:
        raw = fh.read()
    def tag(name: str) -> str | None:
        m = re.search(rf"<{name}>([^<]+)</{name}>".encode(), raw[:30000])
        return m.group(1).decode() if m else None
    return {
        "file_version": tag("file_version"),
        "database_version": tag("database_version"),
        "date_of_creation": tag("date_of_creation"),
        "characters": raw.count(b"<character>"),
        "uncompressed_bytes": len(raw),
        "sha256_uncompressed": sha256_bytes(raw),
    }


def _upstream_hashes(path: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) == 2:
            result[Path(parts[1]).name] = parts[0]
    return result


def build_lock(
    sources_dir: Path,
    *,
    download_date: str | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Inspect local source archives and return the lock payload."""
    download_date = download_date or utc_today()
    generated_at = generated_at or utc_now()

    sums_path = sources_dir / SOURCE_DEFS["kolobok_sha256sums"]["filename"]
    sums = _upstream_hashes(sums_path) if sums_path.exists() else {}

    sources: dict[str, Any] = {}
    for key, meta in SOURCE_DEFS.items():
        path = sources_dir / meta["filename"]
        if not path.is_file():
            raise FileNotFoundError(f"Missing source archive: {path}")
        digest = sha256_file(path)
        entry: dict[str, Any] = dict(meta)
        entry.pop("report_hash_key", None)
        entry.pop("kind", None)
        entry["file"] = f"data/sources/{meta['filename']}"
        entry["download_date"] = download_date
        entry["bytes"] = path.stat().st_size
        entry["sha256"] = digest
        report_key = meta.get("report_hash_key")
        if report_key:
            entry["matches_report_sha256"] = digest == REPORT_SOURCE_SHA256[report_key]
        if meta["filename"] in sums:
            entry["matches_upstream_sha256sums"] = digest == sums[meta["filename"]]

        kind = meta.get("kind")
        if kind == "yomitan":
            info = _inspect_yomitan(path)
            for f in ("revision", "author", "format", "sequenced", "source_language", "target_language", "compiled_at"):
                if info.get(f) is not None:
                    entry[f] = info[f]
            entry["contents"] = {
                "files": info["files_total"],
                "term_banks": info["term_banks"],
                "term_rows": info["term_rows"],
            }
        elif kind == "warodai":
            entry.update(_inspect_warodai(path))
            entry["last_modified_http"] = "Thu, 22 Oct 2026 00:01:37 GMT"
        elif kind == "jmdict":
            info = _inspect_jmdict(path)
            entry["version"] = info["version"]
            for f in ("created", "entries", "uncompressed_bytes", "sha256_uncompressed"):
                entry[f] = info[f]
        elif kind == "kanjidic2":
            info = _inspect_kanjidic2(path)
            entry["file_version"] = info["file_version"]
            entry["database_version"] = info["database_version"]
            entry["date_of_creation"] = info["date_of_creation"]
            entry["version"] = f"file_version {info['file_version']}, database_version {info['database_version']}"
            for f in ("characters", "uncompressed_bytes", "sha256_uncompressed"):
                entry[f] = info[f]
        sources[key] = entry

    return {
        "schema": 1,
        "generated_at": generated_at,
        "download_date": download_date,
        "report_baseline": "docs/research/WaniKani RU — Research Report.md (30.12.2026)",
        "sources": sources,
    }


def _locked_hashes(lock_path: Path) -> dict[str, str]:
    """filename -> sha256 from ``sources.lock.json`` (raises if absent)."""
    if not lock_path.is_file():
        raise FileNotFoundError(
            f"lock file not found: {lock_path}; refusing to download without sha256 verification"
        )
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    expected: dict[str, str] = {}
    for entry in (lock.get("sources") or {}).values():
        filename = entry.get("filename") or Path(str(entry.get("file", ""))).name
        digest = entry.get("sha256")
        if filename and digest:
            expected[filename] = digest
    return expected


def download_missing(
    sources_dir: Path,
    *,
    timeout: float = 300.0,
    lock_path: Path | None = None,
    transport: Any = None,
) -> list[str]:
    """Download missing source archives into ``sources_dir``, verifying sha256.

    Redirects are followed (GitHub release assets answer with a 302 to
    ``release-assets.githubusercontent.com``), but a downloaded file is moved
    into place only after its sha256 matches ``sources.lock.json``.  On a
    mismatch a ``ValueError`` is raised and no final file is left behind or
    overwritten.
    """
    import httpx

    lock_file = lock_path if lock_path is not None else Path("sources.lock.json")
    expected = _locked_hashes(lock_file)
    sources_dir.mkdir(parents=True, exist_ok=True)
    downloaded: list[str] = []
    with httpx.Client(follow_redirects=True, timeout=timeout, transport=transport) as client:
        for meta in SOURCE_DEFS.values():
            filename = meta["filename"]
            target = sources_dir / filename
            if target.is_file():
                continue
            want = expected.get(filename)
            if not want:
                raise ValueError(
                    f"{filename}: no sha256 in {lock_file}; refusing to download unverified file"
                )
            part = sources_dir / (filename + ".part")
            digest = hashlib.sha256()
            try:
                with client.stream("GET", meta["url"]) as response:
                    response.raise_for_status()
                    with part.open("wb") as fh:
                        for chunk in response.iter_bytes():
                            digest.update(chunk)
                            fh.write(chunk)
                got = digest.hexdigest()
                if got != want:
                    raise ValueError(
                        f"{filename}: sha256 mismatch after download ({got} != {want})"
                    )
                if target.exists():
                    continue  # appeared meanwhile: never overwrite
                os.replace(part, target)
            finally:
                if part.exists():
                    part.unlink()
            downloaded.append(filename)
    return downloaded


def check_lock(sources_dir: Path, lock_path: Path) -> list[str]:
    """Return a list of problems (empty when all hashes match the lock)."""
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    problems: list[str] = []
    for key, entry in lock.get("sources", {}).items():
        path = sources_dir / Path(entry["file"]).name
        if not path.is_file():
            problems.append(f"{key}: missing file {path}")
            continue
        actual = sha256_file(path)
        if actual != entry["sha256"]:
            problems.append(f"{key}: sha256 mismatch ({actual} != {entry['sha256']})")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify dictionary sources and write sources.lock.json")
    parser.add_argument("--dir", type=Path, default=Path("data/sources"))
    parser.add_argument("--out", type=Path, default=Path("sources.lock.json"))
    parser.add_argument("--download", action="store_true", help="download missing archives first")
    parser.add_argument("--check", action="store_true", help="verify existing lock without rewriting it")
    parser.add_argument("--download-date", default=None)
    args = parser.parse_args(argv)

    if args.download:
        fetched = download_missing(args.dir, lock_path=args.out)
        if fetched:
            print("Downloaded:", ", ".join(fetched))

    if args.check:
        problems = check_lock(args.dir, args.out)
        if problems:
            for p in problems:
                print("FAIL:", p, file=sys.stderr)
            return 1
        print(f"OK: {args.out} matches the files in {args.dir}")
        return 0

    lock = build_lock(args.dir, download_date=args.download_date)
    args.out.write_text(json.dumps(lock, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {args.out} ({len(lock['sources'])} sources)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
