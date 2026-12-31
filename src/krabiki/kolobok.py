"""Parser for the Rich edition of the «Колобок 400k» Yomitan dictionary (v1.0.1).

The Rich glossary is a nested Yomitan ``structured-content`` tree.  This module
extracts only the linguistic payload needed for matching and LLM prompts:

* senses with glosses (``ul[data.content=glossary] li`` or ``info-gloss``);
* part-of-speech codes (``data.code`` of ``part-of-speech-info`` spans, which
  live on the ``sense-group`` and therefore apply to all its senses);
* sense constraints: ``misc-info`` / ``field-info`` / ``dialect-info`` codes,
  notes, language-source notes, cross references, antonyms and form
  restrictions of a sense;
* ``redirect-glossary`` rows (negative sequence numbers).

HTML/SVG, example sentences, tables of forms and attribution nodes are
deliberately ignored.

Derived files (``terms.jsonl``, ``rows.jsonl``, ``redirects.jsonl``,
``manifest.json``) contain dictionary content and therefore belong to
``raw/`` (outside git), not to the repository.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
import urllib.parse
import zipfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

PARSER_VERSION = "kolobok-rich-parser/1.0"
SOURCE_RELEASE = "v1.0.1"
SOURCE_FILE = "jp-ru-kolobok-400k-v1.0.1-yomitan.zip"
SOURCE_SHA256 = "f0e8a6d8823398401994d0c7738aee4dca83b225bf276f9b08282cafbbac68b7"
SOURCE_URL = (
    "https://github.com/ganqqwerty/jp-ru-kolobok-dictionary/releases/download/"
    "v1.0.1/jp-ru-kolobok-400k-v1.0.1-yomitan.zip"
)

# ---------------------------------------------------------------------------
# Text normalization (shared with the index / matcher, T2.2)
# ---------------------------------------------------------------------------

_KATAKANA_TO_HIRAGANA = {
    cp: chr(cp - 0x60) for cp in range(0x30A1, 0x30F7)
}
_KATAKANA_TO_HIRAGANA.update(
    {cp: chr(cp - 0x60) for cp in range(0x30FD, 0x30FF)}
)
_EDGE_MARKERS = "〜～~"


def nfc(text: str | None) -> str:
    """Unicode NFC; original spelling is preserved apart from normalization."""
    return unicodedata.normalize("NFC", text or "")


def katakana_to_hiragana(text: str) -> str:
    """Convert katakana (including ヽヾ and ヴ) to hiragana 1:1."""
    return nfc(text).translate(_KATAKANA_TO_HIRAGANA)


def normalize_reading(text: str | None) -> str:
    """NFC + katakana→hiragana + trim; used for reading-side lookups."""
    return katakana_to_hiragana(text or "").strip()


def strip_edge_markers(text: str | None) -> str:
    """Remove technical 〜/～ (and ASCII ~) markers at the edges only."""
    return nfc(text).strip().strip(_EDGE_MARKERS + " ")


def strip_redirect_parenthetical(text: str) -> str:
    """Drop a trailing reading in parentheses from a redirect target.

    Two redirects in v1.0.1 are rendered as ``予想（よそう）``; the bracketed
    part is a reading, not a separate form.
    """
    return re.sub(r"\s*[（(][^（）()]*[）)]\s*$", "", text).strip()


# ---------------------------------------------------------------------------
# Yomitan structured-content helpers
# ---------------------------------------------------------------------------


def _data(node: Any) -> dict[str, Any]:
    if isinstance(node, dict):
        data = node.get("data")
        if isinstance(data, dict):
            return data
    return {}


def _text_of(node: Any) -> str:
    """Plain text of a structured-content node, skipping ruby readings/images."""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "".join(_text_of(item) for item in node)
    if isinstance(node, dict):
        tag = node.get("tag")
        if tag in ("rt", "img"):
            return ""
        if "content" in node:
            return _text_of(node["content"])
    return ""


def _iter_nodes(node: Any) -> Iterator[dict[str, Any] | list[Any]]:
    """Yield every dict/list node in a tree (pre-order)."""
    if isinstance(node, dict):
        yield node
        if "content" in node:
            yield from _iter_nodes(node["content"])
    elif isinstance(node, list):
        yield node
        for item in node:
            yield from _iter_nodes(item)


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        item = item.strip()
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _collect_sense_groups(node: Any, out: list[dict[str, Any]]) -> None:
    """Collect ``sense-group`` nodes in document order without nesting."""
    if isinstance(node, dict):
        if _data(node).get("content") == "sense-group":
            out.append(node)
            return
        if "content" in node:
            _collect_sense_groups(node["content"], out)
    elif isinstance(node, list):
        for item in node:
            _collect_sense_groups(item, out)


def _collect_senses(node: Any, out: list[dict[str, Any]]) -> None:
    """Collect ``sense`` nodes inside one sense-group in document order."""
    if isinstance(node, dict):
        dc = _data(node).get("content")
        if dc == "sense":
            out.append(node)
            return
        if dc in ("forms", "attribution"):
            return
        if "content" in node:
            _collect_senses(node["content"], out)
    elif isinstance(node, list):
        for item in node:
            _collect_senses(item, out)


def _find_redirect_anchor(node: Any) -> dict[str, Any] | None:
    for item in _iter_nodes(node):
        if isinstance(item, dict) and item.get("tag") == "a":
            return item
    return None


def _constraint_bucket() -> dict[str, list[str]]:
    return {
        "misc": [],
        "field": [],
        "dialect": [],
        "notes": [],
        "info_gloss": [],
        "lang_source": [],
        "form_special": [],
        "xref": [],
        "antonym": [],
    }


def _collect_constraints(root: Any, bucket: dict[str, list[str]]) -> None:
    """Collect constraint nodes from a sense or sense-group subtree.

    The caller controls which subtree is passed (sense vs. group minus senses),
    so this routine simply reacts to known node markers.
    """

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return
        data = _data(node)
        dc = data.get("content")
        cls = data.get("class")

        if dc in ("glossary", "forms", "attribution", "example-sentence"):
            return

        if dc == "misc-info" and data.get("code"):
            bucket["misc"].append(str(data["code"]))
            return
        if dc == "field-info" and data.get("code"):
            bucket["field"].append(str(data["code"]))
            return
        if dc == "dialect-info" and data.get("code"):
            bucket["dialect"].append(str(data["code"]))
            return
        if dc == "sense-note-content":
            bucket["notes"].append(_text_of(node))
            return
        if dc == "info-gloss-content":
            bucket["info_gloss"].append(_text_of(node))
            return
        if dc == "lang-source-content":
            parts = [
                _text_of(item).strip()
                for item in (node.get("content") if isinstance(node.get("content"), list) else [node])
            ]
            bucket["lang_source"].append(" ".join(p for p in parts if p))
            return
        if dc == "xref":
            _collect_reference(node, "xref-content", "xref-glossary", bucket["xref"])
            return
        if dc == "antonym":
            _collect_reference(
                node, "antonym-content", "antonym-glossary", bucket["antonym"]
            )
            return

        # A form restriction such as 〔только バイキング〕 is rendered as a span
        # that wraps text and special form characters.
        if node.get("tag") == "span" and isinstance(node.get("content"), list):
            if any(
                isinstance(child, dict) and _data(child).get("class") == "form-special"
                for child in node["content"]
            ):
                txt = _text_of(node).strip()
                if txt:
                    bucket["form_special"].append(txt)
                return

        # informational nodes without code: ignore wrapper nodes themselves
        if dc in ("extra-info", "extra-label", "extra-content", "extra-box"):
            pass
        if "content" in node:
            walk(node["content"])

    walk(root)


def _collect_reference(
    node: dict[str, Any], content_key: str, glossary_key: str, out: list[str]
) -> None:
    """Compose a compact cross-reference/antonym line with proper spacing."""
    parts: list[str] = []
    for sub in _iter_nodes(node):
        if not isinstance(sub, dict):
            continue
        sub_dc = _data(sub).get("content")
        if sub_dc == content_key:
            label = ""
            anchor = ""
            for item in _iter_nodes(sub):
                if not isinstance(item, dict):
                    continue
                item_dc = _data(item).get("content")
                if item_dc == "reference-label" and not label:
                    label = _text_of(item).strip()
                elif item.get("tag") == "a" and not anchor:
                    anchor = _text_of(item).strip()
            if label and anchor:
                txt = f"{label} {anchor}"
            else:
                txt = _text_of(sub).strip()
            if txt and txt not in parts:
                parts.append(txt)
        elif sub_dc == glossary_key:
            txt = _text_of(sub).strip()
            if txt and txt not in parts:
                parts.append(txt)
    if parts:
        out.append(" — ".join(parts))


def _collect_group_constraints(
    group: dict[str, Any], bucket: dict[str, list[str]]
) -> None:
    """Collect constraints attached to a sense-group outside its senses."""

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return
        dc = _data(node).get("content")
        if dc in ("sense", "forms", "attribution"):
            return
        if dc in (
            "misc-info",
            "field-info",
            "dialect-info",
            "sense-note-content",
            "info-gloss-content",
            "lang-source-content",
            "xref",
            "antonym",
        ):
            _collect_constraints(node, bucket)
            return
        if node.get("tag") == "span" and isinstance(node.get("content"), list):
            if any(
                isinstance(child, dict) and _data(child).get("class") == "form-special"
                for child in node["content"]
            ):
                _collect_constraints(node, bucket)
                return
        if "content" in node:
            walk(node["content"])

    walk(group.get("content"))


def _collect_glosses(sense: dict[str, Any]) -> list[str]:
    glosses: list[str] = []
    for item in _iter_nodes(sense):
        if not isinstance(item, dict):
            continue
        if _data(item).get("content") != "glossary":
            continue
        li_texts = [
            _text_of(li)
            for li in _iter_nodes(item)
            if isinstance(li, dict) and li.get("tag") == "li"
        ]
        if li_texts:
            glosses.extend(li_texts)
        else:
            glosses.append(_text_of(item))
    return _dedupe(glosses)


def _finalize_constraints(bucket: dict[str, list[str]]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for key in (
        "misc",
        "field",
        "dialect",
        "notes",
        "info_gloss",
        "lang_source",
        "form_special",
        "xref",
        "antonym",
    ):
        values = _dedupe(bucket[key])
        if values:
            out[key] = values
    return out


def _parse_redirect(content: dict[str, Any], glossary: list[Any]) -> dict[str, Any]:
    anchor = _find_redirect_anchor(content)
    target = ""
    query = ""
    target_reading = ""
    if anchor is not None:
        target = _text_of(anchor).strip()
        href = str(anchor.get("href") or "")
        params = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
        query = params.get("query", [""])[0]
        target_reading = params.get("primary_reading", [""])[0]
    if not target:
        target = _text_of(content).replace("⟶", "").strip()

    notes: list[str] = []
    summary_target = ""
    for extra in glossary[1:]:
        if isinstance(extra, list):
            if extra and isinstance(extra[0], str):
                summary_target = summary_target or extra[0]
            for part in extra[1:]:
                if isinstance(part, list):
                    notes.extend(str(x) for x in part if isinstance(x, str))
                elif isinstance(part, str):
                    notes.append(part)

    return {
        "target": nfc(target),
        "target_query": nfc(query),
        "target_reading": nfc(target_reading),
        "summary_target": nfc(summary_target),
        "notes": _dedupe(notes),
    }


def _parse_senses(glossary: list[Any]) -> list[dict[str, Any]]:
    if not glossary:
        return []
    sc = glossary[0]
    if not isinstance(sc, dict):
        return []
    content = sc.get("content")
    if isinstance(content, dict) and _data(content).get("content") == "redirect-glossary":
        return []

    groups: list[dict[str, Any]] = []
    _collect_sense_groups(content, groups)

    senses: list[dict[str, Any]] = []
    sense_idx = 0
    for group_idx, group in enumerate(groups, start=1):
        pos: list[str] = []
        for item in _iter_nodes(group):
            if isinstance(item, dict) and _data(item).get("content") == "part-of-speech-info":
                code = _data(item).get("code")
                if code:
                    pos.append(str(code))
        pos = _dedupe(pos)

        group_bucket = _constraint_bucket()
        _collect_group_constraints(group, group_bucket)

        sense_nodes: list[dict[str, Any]] = []
        _collect_senses(group, sense_nodes)
        for sense_node in sense_nodes:
            sense_idx += 1
            sense_bucket = _constraint_bucket()
            _collect_constraints(sense_node, sense_bucket)

            glosses = _collect_glosses(sense_node)
            info_gloss = _dedupe(sense_bucket["info_gloss"])
            if not glosses and info_gloss:
                # 40 rows in v1.0.1 carry the definition in info-gloss only.
                glosses = info_gloss
                sense_bucket["info_gloss"] = []

            merged = _constraint_bucket()
            for key in merged:
                merged[key] = list(group_bucket[key]) + list(sense_bucket[key])
            constraints = _finalize_constraints(merged)

            senses.append(
                {
                    "sense_idx": sense_idx,
                    "group_idx": group_idx,
                    "pos": pos,
                    "glosses": glosses,
                    "constraints": constraints,
                }
            )
    return senses


# ---------------------------------------------------------------------------
# Row parsing
# ---------------------------------------------------------------------------


def parse_row(row: list[Any]) -> dict[str, Any]:
    """Parse one 8-field Yomitan term-bank row into a compact record."""
    if not isinstance(row, list) or len(row) != 8:
        raise ValueError(f"expected 8-field term row, got {type(row)!r}")
    expression, reading, tags, rules, score, glossary, sequence, term_tags = row
    base = {
        "expression": nfc(expression),
        "reading": nfc(reading),
        "reading_norm": normalize_reading(reading),
        "sequence": int(sequence),
        "score": int(score),
        "rules": str(rules or ""),
        "tags": str(tags or ""),
        "term_tags": str(term_tags or ""),
    }
    if base["sequence"] < 0:
        redirect = _parse_redirect(glossary[0]["content"], glossary) if glossary else {
            "target": "",
            "target_query": "",
            "target_reading": "",
            "summary_target": "",
            "notes": [],
        }
        return {**base, "kind": "redirect", "redirect": redirect, "senses": []}

    senses = _parse_senses(glossary)
    return {
        **base,
        "kind": "glossary" if senses else "empty",
        "redirect": None,
        "senses": senses,
    }


# ---------------------------------------------------------------------------
# Archive iteration / derived dataset
# ---------------------------------------------------------------------------


def _bank_sort_key(name: str) -> int:
    match = re.search(r"term_bank_(\d+)\.json$", name)
    return int(match.group(1)) if match else -1


def iter_term_banks(zip_path: str | Path) -> Iterator[list[Any]]:
    """Yield Yomitan term-bank rows in numeric bank order."""
    with zipfile.ZipFile(zip_path) as archive:
        names = sorted(
            (n for n in archive.namelist() if re.match(r"term_bank_\d+\.json$", n)),
            key=_bank_sort_key,
        )
        for name in names:
            with archive.open(name) as handle:
                bank = json.load(handle)
            for row in bank:
                yield row


def file_sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def jsonl_line(obj: dict[str, Any]) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"


def build_derived(
    zip_path: str | Path,
    out_dir: str | Path,
    *,
    verify_sha256: bool = True,
    zip_sha256: str | None = None,
) -> dict[str, Any]:
    """Parse the Rich archive and write terms/rows/redirects + manifest.

    Returns the manifest dictionary (also written to ``manifest.json``).
    """
    zip_path = Path(zip_path)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    digest = zip_sha256 or file_sha256(zip_path)
    if verify_sha256 and zip_path.name == SOURCE_FILE and digest != SOURCE_SHA256:
        raise ValueError(
            f"SHA-256 mismatch for {zip_path.name}: {digest} != {SOURCE_SHA256}"
        )

    terms_path = out_dir / "terms.jsonl"
    rows_path = out_dir / "rows.jsonl"
    redirects_path = out_dir / "redirects.jsonl"

    stats = Counter()
    unique_sequences: set[int] = set()
    types: Counter[str] = Counter()

    with (
        open(terms_path, "w", encoding="utf-8") as terms_f,
        open(rows_path, "w", encoding="utf-8") as rows_f,
        open(redirects_path, "w", encoding="utf-8") as redirects_f,
    ):
        for row_id, row in enumerate(iter_term_banks(zip_path), start=1):
            parsed = parse_row(row)
            stats["rows"] += 1
            stats[f"kind:{parsed['kind']}"] += 1
            types[parsed["kind"]] += 1
            if parsed["sequence"] > 0:
                unique_sequences.add(parsed["sequence"])

            row_meta = {
                "row_id": row_id,
                "expression": parsed["expression"],
                "reading": parsed["reading"],
                "reading_norm": parsed["reading_norm"],
                "sequence": parsed["sequence"],
                "kind": parsed["kind"],
                "score": parsed["score"],
                "rules": parsed["rules"],
                "tags": parsed["tags"],
                "term_tags": parsed["term_tags"],
            }
            rows_f.write(jsonl_line(row_meta))

            if parsed["kind"] == "redirect":
                redirect = parsed["redirect"]
                redirects_f.write(
                    jsonl_line(
                        {
                            "row_id": row_id,
                            "sequence": parsed["sequence"],
                            "expression": parsed["expression"],
                            "reading": parsed["reading"],
                            "reading_norm": parsed["reading_norm"],
                            "target": redirect["target"],
                            "target_query": redirect["target_query"],
                            "target_reading": normalize_reading(redirect["target_reading"]),
                            "summary_target": redirect["summary_target"],
                            "notes": redirect["notes"],
                        }
                    )
                )
                continue

            if parsed["kind"] == "glossary":
                stats["rows_with_senses"] += 1
                for sense in parsed["senses"]:
                    stats["senses"] += 1
                    terms_f.write(
                        jsonl_line(
                            {
                                "row_id": row_id,
                                "sequence": parsed["sequence"],
                                "expression": parsed["expression"],
                                "reading": parsed["reading"],
                                "sense_idx": sense["sense_idx"],
                                "group_idx": sense["group_idx"],
                                "pos": sense["pos"],
                                "glosses": sense["glosses"],
                                "constraints": sense["constraints"],
                            }
                        )
                    )
            else:
                stats["rows_without_senses"] += 1

    manifest = {
        "schema": 1,
        "parser": PARSER_VERSION,
        "source": {
            "title": "Колобок 400k",
            "release": SOURCE_RELEASE,
            "file": zip_path.name,
            "sha256": digest,
            "url": SOURCE_URL,
            "license": "CC BY-SA 4.0 (Russian edition; derived from Jitendex/EDRDG)",
        },
        "counts": {
            "rows": stats["rows"],
            "unique_positive_sequences": len(unique_sequences),
            "glossary_rows": stats["rows_with_senses"],
            "redirect_rows": stats["kind:redirect"],
            "empty_rows": stats["kind:empty"],
            "senses": stats["senses"],
        },
        "files": {
            "terms.jsonl": "one line per (sequence, expression, reading) sense",
            "rows.jsonl": "one line per source row (expression/reading index source)",
            "redirects.jsonl": "one line per negative-sequence redirect row",
        },
        "notes": [
            "sense_idx is 1-based within a row; glossary text may differ between "
            "reading rows of the same positive sequence, so terms are keyed by "
            "the full (sequence, expression, reading) row identity.",
            "HTML, SVG, examples, forms tables and attribution are not stored.",
        ],
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest
