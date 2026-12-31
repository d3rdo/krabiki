"""LLM payload preparation and dry-run request building (T2.5/T2.6).

No network calls live here.  Provider/key/budget are agreed with the owner
before any paid execution; this module prepares compact, reproducible requests
with frozen prompt/schema hashes and usage-cost estimates.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[2]
PROMPT_GENERATION_V1 = ROOT / "prompts/generation-v1.md"
PROMPT_QA_V1 = ROOT / "prompts/qa-v1.md"
SCHEMA_GENERATION_V1 = ROOT / "prompts/schemas/generation.schema.json"
SCHEMA_QA_V1 = ROOT / "prompts/schemas/qa.schema.json"

# Report §8 reference prices, USD per 1M tokens (standard / Batch).
PRICES = {
    "gpt-5-mini": {"standard": (0.25, 2.00), "batch": (0.125, 1.00)},
    "gpt-5": {"standard": (1.25, 10.00), "batch": (0.625, 5.00)},
}


def file_sha256(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def split_prompt(path: str | Path) -> tuple[str, str]:
    """Split a prompt file into (system, user) using ``<!-- user -->``."""
    text = Path(path).read_text(encoding="utf-8")
    if "<!-- user -->" not in text:
        raise ValueError(f"prompt {path} lacks <!-- user --> marker")
    system_part, user_part = text.split("<!-- user -->", 1)
    system = system_part.replace("<!-- system -->", "").strip()
    user = user_part.strip()
    return system, user


def _compact_constraints(constraints: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in constraints.items():
        if not value:
            continue
        values = []
        for item in value:
            text = str(item)
            if len(text) > 160:
                text = text[:157] + "..."
            values.append(text)
        out[key] = values[:3]
    return out


def compact_subject(
    shortlist: dict[str, Any],
    *,
    max_candidates: int = 3,
    max_senses: int = 6,
    max_glosses: int = 6,
) -> dict[str, Any]:
    """Minimal subject profile + compact dictionary candidates for the LLM."""
    payload: dict[str, Any] = {
        "subject_id": shortlist["subject_id"],
        "object": shortlist["object"],
        "level": shortlist.get("level"),
        "characters": shortlist.get("characters"),
        "slug": shortlist.get("slug"),
        "readings": shortlist.get("accepted_readings")
        or shortlist.get("readings", []),
        "parts_of_speech": shortlist.get("parts_of_speech", []),
        "accepted_meanings": shortlist.get("accepted_meanings", []),
        "rejected_meanings": shortlist.get("rejected_meanings", []),
        "whitelist": shortlist.get("whitelist", []),
        "blacklist": shortlist.get("blacklist", []),
        "candidate_class": shortlist["class"],
        "candidate_reasons": shortlist["reasons"],
    }
    candidates: list[dict[str, Any]] = []
    if shortlist["class"] != "fallback":
        for cand in shortlist.get("candidates", [])[:max_candidates]:
            senses = []
            for sense in cand.get("senses", [])[:max_senses]:
                senses.append(
                    {
                        "sense_idx": sense["sense_idx"],
                        "pos": sense["pos"],
                        "glosses": sense["glosses"][:max_glosses],
                        "constraints": _compact_constraints(
                            sense.get("constraints") or {}
                        ),
                    }
                )
            item = {
                "sequence": cand["sequence"],
                "expression": cand["expression"],
                "reading": cand["reading"],
                "match_type": cand["match_type"],
                "pos": cand.get("pos", []),
                "pos_match": cand.get("pos_match"),
                "senses": senses,
            }
            if cand.get("flags"):
                item["flags"] = cand["flags"]
            if cand.get("redirect"):
                item["redirect"] = {
                    "from_sequence": cand["redirect"].get("from_sequence"),
                    "target": cand["redirect"].get("target"),
                    "depth": cand["redirect"].get("depth"),
                }
            candidates.append(item)
    payload["dictionary_candidates"] = candidates
    return payload


def build_generation_messages(
    shortlist: dict[str, Any],
    *,
    prompt_path: str | Path = PROMPT_GENERATION_V1,
) -> list[dict[str, str]]:
    system, user_template = split_prompt(prompt_path)
    payload = compact_subject(shortlist)
    user = user_template.replace(
        "{{SUBJECT_JSON}}", json.dumps(payload, ensure_ascii=False, indent=2)
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def build_qa_messages(
    shortlist: dict[str, Any],
    proposed: dict[str, Any],
    *,
    prompt_path: str | Path = PROMPT_QA_V1,
) -> list[dict[str, str]]:
    system, user_template = split_prompt(prompt_path)
    payload = compact_subject(shortlist)
    proposed_compact = {
        "subject_id": proposed.get("subject_id"),
        "answer_ru": proposed.get("answer_ru"),
        "strategy": proposed.get("strategy"),
        "selected_candidates": proposed.get("selected_candidates"),
        "reasons": proposed.get("reasons"),
    }
    user = user_template.replace(
        "{{SUBJECT_JSON}}", json.dumps(payload, ensure_ascii=False, indent=2)
    ).replace(
        "{{PROPOSED_JSON}}",
        json.dumps(proposed_compact, ensure_ascii=False, indent=2),
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def load_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_shortlists(path: str | Path) -> dict[int, dict[str, Any]]:
    out: dict[int, dict[str, Any]] = {}
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                item = json.loads(line)
                out[int(item["subject_id"])] = item
    return out


def estimate_tokens(messages: list[dict[str, str]], output_chars: int = 120) -> tuple[int, int]:
    """Rough heuristic for dry-run estimates only (chars/3, no tokenizer)."""
    text = json.dumps(messages, ensure_ascii=False)
    input_tokens = max(1, int(len(text) / 3))
    output_tokens = max(10, int(output_chars / 3))
    return input_tokens, output_tokens


def estimate_cost(
    input_tokens: int,
    output_tokens: int,
    input_per_m: float,
    output_per_m: float,
) -> float:
    return (
        input_tokens / 1_000_000 * input_per_m
        + output_tokens / 1_000_000 * output_per_m
    )


def write_generation_requests(
    shortlists: dict[int, dict[str, Any]],
    subject_ids: Iterable[int],
    out_path: str | Path,
    *,
    model: str,
    prompt_path: str | Path = PROMPT_GENERATION_V1,
    schema_path: str | Path = SCHEMA_GENERATION_V1,
    input_rate: float = 0.25,
    output_rate: float = 2.00,
) -> dict[str, Any]:
    """Write provider-neutral dry-run requests JSONL; no paid calls."""
    schema = load_json(schema_path)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    requests = 0
    total_in = 0
    total_out = 0
    with open(out_path, "w", encoding="utf-8") as handle:
        for sid in subject_ids:
            shortlist = shortlists[int(sid)]
            messages = build_generation_messages(shortlist, prompt_path=prompt_path)
            payload = compact_subject(shortlist)
            in_tok, out_tok = estimate_tokens(
                messages, output_chars=150 if payload["object"] in ("kanji", "radical") else 220
            )
            total_in += in_tok
            total_out += out_tok
            request = {
                "custom_id": f"gen-{int(sid):06d}",
                "subject_id": int(sid),
                "model": model,
                "messages": messages,
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {
                        "name": schema["title"],
                        "strict": True,
                        "schema": schema,
                    },
                },
                "metadata": {"subject_id": str(int(sid)), "prompt": "generation-v1"},
                "_dry_run_estimate": {"input_tokens": in_tok, "output_tokens": out_tok},
            }
            handle.write(json.dumps(request, ensure_ascii=False) + "\n")
            requests += 1
    cost_estimate = estimate_cost(total_in, total_out, input_rate, output_rate)
    return {
        "requests": requests,
        "model": model,
        "prompt_sha256": file_sha256(prompt_path),
        "schema_sha256": file_sha256(schema_path),
        "estimated_input_tokens": total_in,
        "estimated_output_tokens": total_out,
        "estimated_cost_usd": round(cost_estimate, 6),
        "input_rate_per_m": input_rate,
        "output_rate_per_m": output_rate,
        "out_path": str(out_path),
        "note": "Dry-run only: no network call, no key used; token estimates are heuristic (chars/3).",
    }


def write_qa_requests(
    shortlists: dict[int, dict[str, Any]],
    predictions: list[dict[str, Any]],
    out_path: str | Path,
    *,
    model: str,
    prompt_path: str | Path = PROMPT_QA_V1,
    schema_path: str | Path = SCHEMA_QA_V1,
    input_rate: float = 0.25,
    output_rate: float = 2.00,
) -> dict[str, Any]:
    schema = load_json(schema_path)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    requests = 0
    total_in = 0
    total_out = 0
    with open(out_path, "w", encoding="utf-8") as handle:
        for proposed in predictions:
            sid = int(proposed["subject_id"])
            shortlist = shortlists[sid]
            messages = build_qa_messages(
                shortlist, proposed, prompt_path=prompt_path
            )
            in_tok, out_tok = estimate_tokens(messages, output_chars=180)
            total_in += in_tok
            total_out += out_tok
            request = {
                "custom_id": f"qa-{sid:06d}",
                "subject_id": sid,
                "model": model,
                "messages": messages,
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {
                        "name": schema["title"],
                        "strict": True,
                        "schema": schema,
                    },
                },
                "metadata": {"subject_id": str(sid), "prompt": "qa-v1"},
                "_dry_run_estimate": {"input_tokens": in_tok, "output_tokens": out_tok},
            }
            handle.write(json.dumps(request, ensure_ascii=False) + "\n")
            requests += 1
    cost_estimate = estimate_cost(total_in, total_out, input_rate, output_rate)
    return {
        "requests": requests,
        "model": model,
        "prompt_sha256": file_sha256(prompt_path),
        "schema_sha256": file_sha256(schema_path),
        "estimated_input_tokens": total_in,
        "estimated_output_tokens": total_out,
        "estimated_cost_usd": round(cost_estimate, 6),
        "out_path": str(out_path),
        "note": "Dry-run only: no network call, no key used.",
    }
