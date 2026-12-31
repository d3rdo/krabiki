"""Write layer for WaniKani study materials (Phase 3, T3.5).

Implements the safe write strategy of the research report §9 and the wipe
plan in ``docs/wipe-existing-synonyms.md``:

* dry-run plans (pure, no writes): ``build_merge_plan``, ``build_replace_plan``,
  ``build_wipe_plan``, ``build_restore_plan``;
* apply with a local SQLite journal: ``apply_plan`` (pending → applied/error/
  conflict; ``pending`` is left only when the write outcome is unknown);
* ``resume_run`` reconciles pending items with a fresh GET (never blindly
  repeats a POST/PUT);
* ``rollback_run`` safely reverts a run (keeps later user edits by default);
* ``restore_from_snapshot`` explicitly restores pre-write arrays (used for the
  Phase 3 PoC and as the "full restore" mode of §9.4).

No DELETE exists for study materials in the API: a rollback of a created
material is ``PUT meaning_synonyms: []`` (the record remains).

Tokens are never logged or stored: only the API client holds the token and
scrubs it from error messages.
"""

from __future__ import annotations

import json
import logging
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from .api import (
    WaniKaniAuthError,
    WaniKaniClient,
    WaniKaniConflictError,
    WaniKaniError,
    WaniKaniNetworkError,
    WaniKaniNotFoundError,
    WaniKaniRateLimitError,
    WaniKaniServerError,
    WaniKaniValidationError,
)
from .journal import Journal, new_run_id, utc_now
from .merge import merge_synonyms, normalize_key, unique_synonyms

logger = logging.getLogger(__name__)

DEFAULT_RPM = 48.0
SECONDS_PER_REQUEST_AT_DEFAULT_RPM = 60.0 / DEFAULT_RPM  # 1.25 s
PLAN_VERSION = 1
PLAN_MODES = ("merge", "replace", "wipe", "restore", "probe")
ITEM_OPS = ("create", "update", "skip", "conflict")
WRITE_OPS = ("create", "update")


class AccountMismatchError(WaniKaniError):
    """The token belongs to a different account than the journal/plan expects."""


# -- small helpers ----------------------------------------------------------------


def format_duration(seconds: float) -> str:
    total = int(round(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    parts: list[str] = []
    if hours:
        parts.append(f"{hours} ч")
    if minutes:
        parts.append(f"{minutes} мин")
    if not parts:
        parts.append(f"{secs} с")
    return " ".join(parts)


def estimate_seconds(requests: int, requests_per_minute: float = DEFAULT_RPM) -> float:
    return requests * 60.0 / requests_per_minute


# -- materials --------------------------------------------------------------------


@dataclass
class Material:
    """A study material as seen through the API (or the normalized snapshot)."""

    material_id: int
    subject_id: int
    synonyms: list[str] = field(default_factory=list)
    meaning_note: str = ""
    reading_note: str = ""
    data_updated_at: str | None = None
    hidden: bool = False
    subject_type: str | None = None
    created_at: str | None = None

    @property
    def has_notes(self) -> bool:
        return bool(self.meaning_note or self.reading_note)

    def to_before(self) -> dict[str, Any]:
        return {
            "exists": True,
            "material_id": self.material_id,
            "subject_id": self.subject_id,
            "meaning_synonyms": list(self.synonyms),
            "meaning_note": self.meaning_note or "",
            "reading_note": self.reading_note or "",
            "data_updated_at": self.data_updated_at,
            "hidden": bool(self.hidden),
            "subject_type": self.subject_type,
            "created_at": self.created_at,
        }


def empty_before(subject_id: int) -> dict[str, Any]:
    return {
        "exists": False,
        "material_id": None,
        "subject_id": int(subject_id),
        "meaning_synonyms": [],
        "meaning_note": "",
        "reading_note": "",
        "data_updated_at": None,
        "hidden": False,
        "subject_type": None,
        "created_at": None,
    }


def material_from_resource(resource: Mapping[str, Any]) -> Material:
    """Convert a raw study material resource (GET/POST/PUT response) to Material."""
    if not isinstance(resource, Mapping):
        raise ValueError("study material response is not an object")
    if resource.get("object") not in (None, "study_material"):
        raise ValueError(f"unexpected object {resource.get('object')!r}")
    data = resource.get("data") or {}
    if "id" not in resource or "subject_id" not in data:
        raise ValueError("study material response has no id/subject_id")
    return Material(
        material_id=int(resource["id"]),
        subject_id=int(data["subject_id"]),
        synonyms=list(data.get("meaning_synonyms") or []),
        meaning_note=data.get("meaning_note") or "",
        reading_note=data.get("reading_note") or "",
        data_updated_at=resource.get("data_updated_at"),
        hidden=bool(data.get("hidden", False)),
        subject_type=data.get("subject_type"),
        created_at=data.get("created_at"),
    )


def material_from_normalized(row: Mapping[str, Any]) -> Material:
    """Convert a normalized snapshot row (study_materials.normalized.jsonl)."""
    return Material(
        material_id=int(row["id"]),
        subject_id=int(row["subject_id"]),
        synonyms=list(row.get("meaning_synonyms") or []),
        meaning_note=row.get("meaning_note") or "",
        reading_note=row.get("reading_note") or "",
        data_updated_at=row.get("data_updated_at"),
        hidden=bool(row.get("hidden", False)),
        created_at=row.get("created_at"),
    )


def load_snapshot_materials(snapshot_dir: str | Path) -> dict[int, Material]:
    """Load ``study_materials.normalized.jsonl`` from a snapshot directory."""
    path = Path(snapshot_dir) / "study_materials.normalized.jsonl"
    result: dict[int, Material] = {}
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            material = material_from_normalized(json.loads(line))
            result[material.subject_id] = material
    return result


def load_subject_meta(snapshot_dir: str | Path) -> dict[int, dict[str, Any]]:
    """Load minimal subject metadata (level, characters, object, hidden_at)."""
    path = Path(snapshot_dir) / "subjects.normalized.jsonl"
    result: dict[int, dict[str, Any]] = {}
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            result[int(row["id"])] = {
                "id": int(row["id"]),
                "object": row.get("object"),
                "level": row.get("level"),
                "characters": row.get("characters"),
                "slug": row.get("slug"),
                "hidden_at": row.get("hidden_at"),
            }
    return result


def hidden_subject_ids(subject_meta: Mapping[int, Mapping[str, Any]]) -> set[int]:
    return {
        int(sid)
        for sid, meta in subject_meta.items()
        if meta.get("hidden_at") not in (None, "")
    }


def load_answers(path: str | Path) -> dict[int, list[str]]:
    """Load answers from JSONL (``subject_id``, ``answer_ru``) or JSON."""
    text = Path(path).read_text(encoding="utf-8")
    stripped = text.lstrip()
    if stripped.startswith("["):
        records = json.loads(stripped)
    elif stripped.startswith("{"):
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict) and isinstance(payload.get("subjects"), list):
            records = payload["subjects"]
        else:
            records = [json.loads(line) for line in text.splitlines() if line.strip()]
    else:
        records = [json.loads(line) for line in text.splitlines() if line.strip()]

    answers: dict[int, list[str]] = {}
    for record in records:
        if not isinstance(record, dict):
            continue
        sid = record.get("subject_id")
        if sid is None:
            continue
        raw = record.get("answer_ru")
        if raw is None:
            raw = record.get("answers")
        if raw is None:
            continue
        values = [raw] if isinstance(raw, str) else list(raw)
        values = [v for v in values if isinstance(v, str) and v.strip()]
        if values:
            answers[int(sid)] = values
    return answers


def answers_from_mapping(mapping: Mapping[int, Sequence[str]]) -> dict[int, list[str]]:
    return {int(k): list(v) for k, v in mapping.items()}


# -- fetching ---------------------------------------------------------------------


def fetch_all_study_materials(
    client: WaniKaniClient,
    *,
    progress: Callable[[str], None] | None = None,
) -> list[Material]:
    """GET every page of /study_materials and return Material objects.

    Requests ``per_page=500`` (the API maximum): for ~9.4k materials this is
    ~19 collection GETs, used both by dry-run and by apply's bulk preflight.
    ``progress`` receives one text line per fetched page (GUI status line).
    """
    materials: list[Material] = []
    seen: set[int] = set()
    pages = 0
    total_pages: int | None = None
    for page in client.iter_pages("/study_materials", params={"per_page": 500}):
        pages += 1
        if total_pages is None and page.total_count:
            per = len(page.data) or 500
            total_pages = max(1, (int(page.total_count) + per - 1) // per)
        if progress is not None:
            suffix = f" из {total_pages}" if total_pages else ""
            progress(f"читаю study materials: стр. {pages}{suffix} · материалов {len(materials)}…")
        for resource in page.data:
            material = material_from_resource(resource)
            if material.material_id in seen:
                raise WaniKaniError(
                    f"Duplicate study material id in API response: {material.material_id}"
                )
            seen.add(material.material_id)
            materials.append(material)
    return materials


def fetch_material(client: WaniKaniClient, material_id: int) -> Material | None:
    resource = client.get_study_material(int(material_id))
    return material_from_resource(resource) if resource is not None else None


def find_material(client: WaniKaniClient, subject_id: int) -> Material | None:
    resource = client.find_study_material(int(subject_id))
    return material_from_resource(resource) if resource is not None else None


# -- plan builders (pure) ----------------------------------------------------------


def _item(
    *,
    subject_id: int,
    material: Material | None,
    op: str,
    desired: Sequence[str],
    added: Sequence[str],
    target: Sequence[str],
    reasons: Sequence[str],
    subject_meta: Mapping[int, Mapping[str, Any]] | None = None,
    hidden_subject_ids: set[int] | None = None,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    sid = int(subject_id)
    before = material.to_before() if material is not None else empty_before(sid)
    meta = (subject_meta or {}).get(sid) or {}
    is_hidden = bool(
        before.get("hidden")
        or (hidden_subject_ids and sid in hidden_subject_ids)
        or meta.get("hidden_at")
    )
    item: dict[str, Any] = {
        "subject_id": sid,
        "material_id": before.get("material_id"),
        "op": op,
        "before": before,
        "desired": list(desired),
        "added": list(added),
        "target": list(target),
        "reasons": list(reasons),
        "notes_present": bool(before.get("meaning_note") or before.get("reading_note")),
        "subject_hidden": is_hidden,
        "level": meta.get("level"),
        "object": meta.get("object"),
        "characters": meta.get("characters"),
    }
    if extra:
        item.update(extra)
    return item


def _summarize(
    items: Sequence[Mapping[str, Any]], *, mode: str, extra: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    writes = [it for it in items if it["op"] in ("update", "create")]
    skip_reasons = Counter(
        reason
        for it in items
        if it["op"] == "skip"
        for reason in (it.get("reasons") or ["skip"])
    )
    summary: dict[str, Any] = {
        "mode": mode,
        "total_items": len(items),
        "writes": len(writes),
        "put": sum(1 for it in writes if it["op"] == "update"),
        "post": sum(1 for it in writes if it["op"] == "create"),
        "skip": sum(1 for it in items if it["op"] == "skip"),
        "conflict": sum(1 for it in items if it["op"] == "conflict"),
        "skip_reasons": dict(sorted(skip_reasons.items())),
        "writes_with_notes": sum(1 for it in writes if it.get("notes_present")),
        "writes_on_hidden_subjects": sum(1 for it in writes if it.get("subject_hidden")),
        "estimated_seconds_at_48rpm": round(
            estimate_seconds(len(writes)), 1
        ),
        "estimated_human_at_48rpm": format_duration(estimate_seconds(len(writes))),
    }
    if extra:
        summary.update(extra)
    return summary


def _plan(mode: str, items: list[dict[str, Any]], *, params: Mapping[str, Any], summary_extra: Mapping[str, Any] | None = None) -> dict[str, Any]:
    items = sorted(items, key=lambda it: it["subject_id"])
    summary = _summarize(items, mode=mode, extra=summary_extra)
    return {
        "plan_version": PLAN_VERSION,
        "mode": mode,
        "generated_at": utc_now(),
        "params": dict(params),
        "summary": summary,
        "items": items,
    }


def build_merge_plan(
    materials_by_subject: Mapping[int, Material],
    desired_by_subject: Mapping[int, Sequence[str]],
    *,
    subject_meta: Mapping[int, Mapping[str, Any]] | None = None,
    hidden_subject_ids: set[int] | None = None,
    hidden_policy: str = "skip",
    limit: int | None = None,
    subject_ids: Iterable[int] | None = None,
    casefold: bool = True,
    fold_yo: bool = False,
) -> dict[str, Any]:
    """Merge desired answers into existing synonyms (or POST a new material).

    ``hidden_policy='skip'`` skips hidden subjects (report §9.5); ``'include'``
    keeps them in the plan.
    """
    if hidden_policy not in ("skip", "include"):
        raise ValueError("hidden_policy must be 'skip' or 'include'")
    subjects = (
        sorted({int(s) for s in subject_ids})
        if subject_ids is not None
        else sorted(int(s) for s in desired_by_subject)
    )
    items: list[dict[str, Any]] = []
    for sid in subjects:
        desired = list(desired_by_subject.get(sid) or [])
        material = materials_by_subject.get(sid)
        meta = (subject_meta or {}).get(sid) or {}
        is_hidden = bool(
            (material is not None and material.hidden)
            or (hidden_subject_ids and sid in hidden_subject_ids)
            or meta.get("hidden_at")
        )
        if is_hidden and hidden_policy == "skip":
            items.append(
                _item(
                    subject_id=sid, material=material, op="skip", desired=desired, added=[],
                    target=list(material.synonyms) if material else [], reasons=["hidden_subject"],
                    subject_meta=subject_meta, hidden_subject_ids=hidden_subject_ids,
                )
            )
            continue
        if not desired:
            items.append(
                _item(
                    subject_id=sid, material=material, op="skip", desired=[], added=[],
                    target=list(material.synonyms) if material else [], reasons=["no_desired"],
                    subject_meta=subject_meta, hidden_subject_ids=hidden_subject_ids,
                )
            )
            continue
        if material is not None:
            merged = merge_synonyms(
                material.synonyms, desired, limit=limit, casefold=casefold, fold_yo=fold_yo
            )
            if merged.added:
                items.append(
                    _item(
                        subject_id=sid, material=material, op="update", desired=desired,
                        added=merged.added, target=merged.target, reasons=["add_new"],
                        subject_meta=subject_meta, hidden_subject_ids=hidden_subject_ids,
                        extra={
                            "skipped_existing": merged.skipped_existing,
                            "skipped_duplicate": merged.skipped_duplicate,
                            "overflow": merged.overflow,
                        },
                    )
                )
            else:
                reasons = ["added_empty"]
                if merged.overflow:
                    reasons.append("limit_reached")
                items.append(
                    _item(
                        subject_id=sid, material=material, op="skip", desired=desired,
                        added=[], target=merged.target, reasons=reasons,
                        subject_meta=subject_meta, hidden_subject_ids=hidden_subject_ids,
                        extra={
                            "skipped_existing": merged.skipped_existing,
                            "skipped_duplicate": merged.skipped_duplicate,
                            "overflow": merged.overflow,
                        },
                    )
                )
        else:
            target = unique_synonyms(desired, casefold=casefold, fold_yo=fold_yo)
            overflow: list[str] = []
            if limit is not None and len(target) > limit:
                overflow = target[limit:]
                target = target[:limit]
            if target:
                items.append(
                    _item(
                        subject_id=sid, material=None, op="create", desired=desired,
                        added=target, target=target, reasons=["no_material_create"],
                        subject_meta=subject_meta, hidden_subject_ids=hidden_subject_ids,
                        extra={"overflow": overflow},
                    )
                )
            else:
                items.append(
                    _item(
                        subject_id=sid, material=None, op="skip", desired=desired,
                        added=[], target=[], reasons=["empty_desired"],
                        subject_meta=subject_meta, hidden_subject_ids=hidden_subject_ids,
                    )
                )
    params = {
        "hidden_policy": hidden_policy,
        "limit": limit,
        "casefold": casefold,
        "fold_yo": fold_yo,
        "subject_ids": subjects if subject_ids is not None else None,
    }
    return _plan("merge", items, params=params)


def build_replace_plan(
    materials_by_subject: Mapping[int, Material],
    desired_by_subject: Mapping[int, Sequence[str]],
    *,
    subject_meta: Mapping[int, Mapping[str, Any]] | None = None,
    hidden_subject_ids: set[int] | None = None,
    hidden_policy: str = "skip",
    limit: int | None = None,
    subject_ids: Iterable[int] | None = None,
    casefold: bool = True,
    fold_yo: bool = False,
) -> dict[str, Any]:
    """Replace ``meaning_synonyms`` with the project's answers in one PUT/POST."""
    if hidden_policy not in ("skip", "include"):
        raise ValueError("hidden_policy must be 'skip' or 'include'")
    subjects = (
        sorted({int(s) for s in subject_ids})
        if subject_ids is not None
        else sorted(int(s) for s in desired_by_subject)
    )
    items: list[dict[str, Any]] = []
    for sid in subjects:
        desired = list(desired_by_subject.get(sid) or [])
        material = materials_by_subject.get(sid)
        meta = (subject_meta or {}).get(sid) or {}
        is_hidden = bool(
            (material is not None and material.hidden)
            or (hidden_subject_ids and sid in hidden_subject_ids)
            or meta.get("hidden_at")
        )
        if is_hidden and hidden_policy == "skip":
            items.append(
                _item(
                    subject_id=sid, material=material, op="skip", desired=desired, added=[],
                    target=list(material.synonyms) if material else [], reasons=["hidden_subject"],
                    subject_meta=subject_meta, hidden_subject_ids=hidden_subject_ids,
                )
            )
            continue
        target = unique_synonyms(desired, casefold=casefold, fold_yo=fold_yo)
        overflow: list[str] = []
        if limit is not None and len(target) > limit:
            overflow = target[limit:]
            target = target[:limit]
        if not target:
            items.append(
                _item(
                    subject_id=sid, material=material, op="skip", desired=desired, added=[],
                    target=list(material.synonyms) if material else [], reasons=["no_desired"],
                    subject_meta=subject_meta, hidden_subject_ids=hidden_subject_ids,
                )
            )
            continue
        if material is not None:
            if material.synonyms == target:
                items.append(
                    _item(
                        subject_id=sid, material=material, op="skip", desired=desired, added=[],
                        target=target, reasons=["already_matches"],
                        subject_meta=subject_meta, hidden_subject_ids=hidden_subject_ids,
                    )
                )
            else:
                before_keys = {normalize_key(x, casefold=casefold, fold_yo=fold_yo) for x in material.synonyms}
                target_keys = {normalize_key(x, casefold=casefold, fold_yo=fold_yo) for x in target}
                removed = [x for x in material.synonyms if normalize_key(x, casefold=casefold, fold_yo=fold_yo) not in target_keys]
                added = [x for x in target if normalize_key(x, casefold=casefold, fold_yo=fold_yo) not in before_keys]
                items.append(
                    _item(
                        subject_id=sid, material=material, op="update", desired=desired,
                        added=added, target=target, reasons=["replace"],
                        subject_meta=subject_meta, hidden_subject_ids=hidden_subject_ids,
                        extra={"removed": removed, "overflow": overflow},
                    )
                )
        else:
            items.append(
                _item(
                    subject_id=sid, material=None, op="create", desired=desired, added=target,
                    target=target, reasons=["no_material_create"],
                    subject_meta=subject_meta, hidden_subject_ids=hidden_subject_ids,
                    extra={"overflow": overflow},
                )
            )
    desired_ids = set(desired_by_subject)
    params = {
        "hidden_policy": hidden_policy,
        "limit": limit,
        "casefold": casefold,
        "fold_yo": fold_yo,
        "subject_ids": subjects if subject_ids is not None else None,
    }
    extra = {
        "subjects_without_answers_untouched": len(
            [sid for sid in materials_by_subject if sid not in desired_ids]
        )
    }
    return _plan("replace", items, params=params, summary_extra=extra)


def build_wipe_plan(
    materials: Iterable[Material],
    *,
    hidden_policy: str = "skip",
    hidden_subject_ids: set[int] | None = None,
    subject_meta: Mapping[int, Mapping[str, Any]] | None = None,
    include_subject_ids: Iterable[int] | None = None,
    exclude_subject_ids: Iterable[int] | None = None,
) -> dict[str, Any]:
    """Wipe plan: PUT ``meaning_synonyms: []`` for every non-empty material.

    Materials that are already empty (37 in the account on 2026-12-30) are not
    touched.  ``hidden_policy='skip'`` skips the material of a hidden subject
    (6101); ``'wipe'`` wipes it too.  Notes are never sent, so they stay.
    """
    if hidden_policy not in ("skip", "wipe"):
        raise ValueError("hidden_policy must be 'skip' or 'wipe'")
    include = {int(x) for x in include_subject_ids} if include_subject_ids is not None else None
    exclude = {int(x) for x in exclude_subject_ids} if exclude_subject_ids is not None else set()
    items: list[dict[str, Any]] = []
    for material in sorted(materials, key=lambda m: m.subject_id):
        sid = material.subject_id
        if include is not None and sid not in include:
            continue
        meta = (subject_meta or {}).get(sid) or {}
        is_hidden = bool(
            material.hidden
            or (hidden_subject_ids and sid in hidden_subject_ids)
            or meta.get("hidden_at")
        )
        if sid in exclude:
            items.append(
                _item(
                    subject_id=sid, material=material, op="skip", desired=[], added=[],
                    target=list(material.synonyms), reasons=["excluded"],
                    subject_meta=subject_meta, hidden_subject_ids=hidden_subject_ids,
                )
            )
        elif is_hidden and hidden_policy == "skip":
            items.append(
                _item(
                    subject_id=sid, material=material, op="skip", desired=[], added=[],
                    target=list(material.synonyms), reasons=["hidden_subject"],
                    subject_meta=subject_meta, hidden_subject_ids=hidden_subject_ids,
                )
            )
        elif not material.synonyms:
            items.append(
                _item(
                    subject_id=sid, material=material, op="skip", desired=[], added=[],
                    target=[], reasons=["already_empty"],
                    subject_meta=subject_meta, hidden_subject_ids=hidden_subject_ids,
                )
            )
        else:
            items.append(
                _item(
                    subject_id=sid, material=material, op="update", desired=[], added=[],
                    target=[], reasons=["wipe"],
                    subject_meta=subject_meta, hidden_subject_ids=hidden_subject_ids,
                )
            )
    params = {
        "hidden_policy": hidden_policy,
        "subject_meta": bool(subject_meta),
    }
    extra = {
        "hidden_policy": hidden_policy,
    }
    return _plan("wipe", items, params=params, summary_extra=extra)


def build_restore_plan(
    snapshot_materials: Mapping[int, Material],
    live_materials: Mapping[int, Material | None],
    subject_ids: Iterable[int],
    *,
    subject_meta: Mapping[int, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Explicit full restore: target = synonyms from the pre-write snapshot.

    A material created after the snapshot is restored to ``[]``; a material
    that already matches its snapshot value is skipped.
    """
    ids = sorted({int(s) for s in subject_ids})
    items: list[dict[str, Any]] = []
    for sid in ids:
        original = snapshot_materials.get(sid)
        live = live_materials.get(sid)
        original_synonyms = list(original.synonyms) if original is not None else []
        meta = (subject_meta or {}).get(sid) or {}
        if live is None:
            if original is not None:
                items.append(
                    _item(
                        subject_id=sid, material=None, op="conflict", desired=original_synonyms,
                        added=[], target=original_synonyms, reasons=["missing_live_material"],
                        subject_meta=subject_meta,
                        extra={"expected_material_id": original.material_id},
                    )
                )
            else:
                items.append(
                    _item(
                        subject_id=sid, material=None, op="skip", desired=[], added=[],
                        target=[], reasons=["no_material"], subject_meta=subject_meta,
                    )
                )
            continue
        if live.synonyms == original_synonyms:
            items.append(
                _item(
                    subject_id=sid, material=live, op="skip", desired=original_synonyms,
                    added=[], target=original_synonyms, reasons=["already_restored"],
                    subject_meta=subject_meta,
                )
            )
        else:
            items.append(
                _item(
                    subject_id=sid, material=live, op="update", desired=original_synonyms,
                    added=[], target=original_synonyms, reasons=["restore_before_snapshot"],
                    subject_meta=subject_meta,
                    extra={"snapshot_material_id": original.material_id if original else None},
                )
            )
    return _plan("restore", items, params={"subject_ids": ids})


# -- account check ----------------------------------------------------------------


def ensure_account(
    client: WaniKaniClient,
    journal: Journal,
    expected_account_id: str | None = None,
) -> str:
    """GET /user and verify the account id against the journal / expectation."""
    payload = client.get_user()
    actual = (payload.get("data") or {}).get("id")
    if not actual:
        raise WaniKaniError("GET /user returned no account id")
    stored = journal.get_meta("account_id")
    expected = expected_account_id or stored
    if expected and actual != expected:
        raise AccountMismatchError(
            f"Account mismatch: expected {expected}, token belongs to {actual}; nothing was written. "
            "This journal is bound to another WaniKani account: use a separate journal per account "
            "(--journal journal/write-journal-<name>.sqlite) for apply, status, verify and rollback"
        )
    if stored is None:
        journal.set_meta("account_id", str(actual))
    return str(actual)


# -- plan validation / live pre-write checks -------------------------------------


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_plan(plan: Any) -> list[dict[str, Any]]:
    """Validate ``plan_version`` and the structure of ``items``.

    Called by ``apply_plan`` before any network or journal operation so a
    corrupted or incompatible plan raises a readable ``ValueError`` and is
    never half-applied.  Returns the validated item list.
    """
    if not isinstance(plan, Mapping):
        raise ValueError("invalid plan: expected a JSON object")
    version = plan.get("plan_version")
    if not _is_int(version) or version != PLAN_VERSION:
        raise ValueError(
            f"unsupported plan_version {version!r} (expected {PLAN_VERSION}); "
            "rebuild the plan with dry-run"
        )
    mode = plan.get("mode")
    if not isinstance(mode, str) or not mode.strip():
        raise ValueError(f"invalid plan: missing or invalid mode {mode!r}")
    # Known modes: PLAN_MODES (plus dev-only tools such as "probe"); any
    # non-empty unknown mode gets the strict replace-like live check below.
    params = plan.get("params")
    if params is not None and not isinstance(params, Mapping):
        raise ValueError("invalid plan: 'params' must be an object")
    summary = plan.get("summary")
    if summary is not None and not isinstance(summary, Mapping):
        raise ValueError("invalid plan: 'summary' must be an object")
    raw_items = plan.get("items")
    if not isinstance(raw_items, list):
        raise ValueError("invalid plan: 'items' must be a list")
    items: list[dict[str, Any]] = []
    seen_subjects: set[int] = set()
    for index, raw in enumerate(raw_items):
        where = f"items[{index}]"
        if not isinstance(raw, Mapping):
            raise ValueError(f"invalid plan: {where} is not an object")
        sid = raw.get("subject_id")
        if not _is_int(sid) or sid <= 0:
            raise ValueError(f"invalid plan: {where}.subject_id must be a positive integer")
        where = f"items[{index}] (subject {sid})"
        if sid in seen_subjects:
            raise ValueError(f"invalid plan: duplicate item for subject {sid}")
        seen_subjects.add(sid)
        op = raw.get("op")
        if op not in ITEM_OPS:
            raise ValueError(
                f"invalid plan: {where}.op must be one of {ITEM_OPS}, got {op!r}"
            )
        target = raw.get("target")
        if not isinstance(target, list) or any(not isinstance(x, str) for x in target):
            raise ValueError(f"invalid plan: {where}.target must be a list of strings")
        before = raw.get("before")
        if before is not None and not isinstance(before, Mapping):
            raise ValueError(f"invalid plan: {where}.before must be an object")
        if op in WRITE_OPS:
            if not isinstance(before, Mapping):
                raise ValueError(
                    f"invalid plan: {where}.before is required for op={op!r}"
                )
            synonyms = before.get("meaning_synonyms", [])
            if not isinstance(synonyms, list) or any(not isinstance(x, str) for x in synonyms):
                raise ValueError(
                    f"invalid plan: {where}.before.meaning_synonyms must be a list of strings"
                )
            mid = raw.get("material_id")
            if mid is not None and not _is_int(mid):
                raise ValueError(
                    f"invalid plan: {where}.material_id must be an integer or null"
                )
            if op == "update":
                if mid is None:
                    mid = before.get("material_id")
                if not _is_int(mid) or mid <= 0:
                    raise ValueError(
                        f"invalid plan: {where} update requires a positive material_id"
                    )
            elif mid is not None:
                raise ValueError(
                    f"invalid plan: {where} create must not have a material_id"
                )
        desired = raw.get("desired")
        if desired is not None and (
            not isinstance(desired, list) or any(not isinstance(x, str) for x in desired)
        ):
            raise ValueError(f"invalid plan: {where}.desired must be a list of strings")
        added = raw.get("added")
        if added is not None and (
            not isinstance(added, list) or any(not isinstance(x, str) for x in added)
        ):
            raise ValueError(f"invalid plan: {where}.added must be a list of strings")
        items.append(dict(raw))
    return items


def _norm_flags(params: Mapping[str, Any] | None) -> tuple[bool, bool]:
    p = params or {}
    return bool(p.get("casefold", True)), bool(p.get("fold_yo", False))


def _update_journal_item_state(
    journal: Journal,
    run_id: str,
    subject_id: int,
    *,
    before: Mapping[str, Any],
    target: Sequence[str],
    material_id: int | None = None,
) -> None:
    """Persist the refreshed ``before``/``target`` of a pending journal item.

    ``Journal`` exposes no public updater for pending items; the writer uses
    the same SQLite connection/schema/JSON encoding so ``verify``,
    ``rollback`` and ``resume`` compare against the actual live state and the
    actual target that was written.
    """
    db = getattr(journal, "_db", None)
    if db is None:  # pragma: no cover - Journal always exposes _db
        raise RuntimeError("journal does not allow updating an item")
    before_dict = dict(before)
    db.execute(
        "UPDATE items SET before_json = ?, before_updated_at = ?, target_json = ?, "
        "material_id = COALESCE(?, material_id), updated_at = ? "
        "WHERE run_id = ? AND subject_id = ?",
        (
            json.dumps(before_dict, ensure_ascii=False, separators=(",", ":")),
            before_dict.get("data_updated_at"),
            json.dumps(list(target), ensure_ascii=False, separators=(",", ":")),
            material_id,
            utc_now(),
            run_id,
            int(subject_id),
        ),
    )
    db.commit()


def _decide_live_action(
    item: Mapping[str, Any],
    live: Material | None,
    *,
    mode: str,
    precheck: bool,
    allow_live_additions: bool,
    casefold: bool = True,
    fold_yo: bool = False,
    missing_is_error: bool = False,
    noop_note: str = "already at target",
    create_noop_records_live_before: bool = False,
) -> dict[str, Any]:
    """Pure stale-plan decision for one item given its fresh live Material.

    Shared by the bulk preflight of ``apply_plan`` (one collection GET for the
    whole account) and the per-item GET of ``resume_run`` /
    ``_live_check_before_write``, so both paths apply the same rules.

    Returns one of:

    * ``{"kind": "write", "item": <item>, "state": <state|None>}`` — the write
      may proceed; when ``state`` is not ``None`` the journal's
      ``before``/``target``/``material_id`` must be refreshed from it first
      (merge target recalculated from live);
    * ``{"kind": "conflict", "error": str, "after": <live dict|None>}``;
    * ``{"kind": "noop", "note": str, "after": <live dict>,
      "material_id": int, "state": <state|None>}`` — live already equals the
      target, nothing to write;
    * ``{"kind": "error", "error": str, "http_status": int}`` — resume only
      (``missing_is_error``: material not found).
    """
    op = str(item["op"])
    before = dict(item.get("before") or {})
    target = list(item.get("target") or [])
    prefix = "precheck: " if precheck else "live check: "

    if op == "create":
        if live is None:
            return {"kind": "write", "item": dict(item), "state": None}
        if live.synonyms != target:
            return {
                "kind": "conflict",
                "error": prefix + "material already exists with different synonyms",
                "after": live.to_before(),
            }
        # Existing material already equals the target -> applied no-op.  In
        # apply's preflight (and in --precheck) record the live state as
        # ``before`` so a later rollback does not wipe a pre-existing material.
        if precheck or create_noop_records_live_before:
            state: dict[str, Any] | None = {
                "before": live.to_before(),
                "target": target,
                "material_id": live.material_id,
            }
        else:
            # resume reconcile: keep the original (empty) before, as before
            # this change, so rollback of a created material still empties it.
            state = None
        return {
            "kind": "noop",
            "note": noop_note,
            "after": live.to_before(),
            "material_id": live.material_id,
            "state": state,
        }

    # op == "update"
    if live is None:
        if missing_is_error:
            return {
                "kind": "error",
                "error": "resume: material not found",
                "http_status": 404,
            }
        return {"kind": "conflict", "error": prefix + "material not found", "after": None}

    before_syn = list(before.get("meaning_synonyms") or [])
    before_note = before.get("meaning_note") or ""
    before_reading = before.get("reading_note") or ""
    notes_same = live.meaning_note == before_note and live.reading_note == before_reading
    if not notes_same:
        return {
            "kind": "conflict",
            "error": prefix + "notes changed since dry-run",
            "after": live.to_before(),
        }

    if live.synonyms == target:
        # Already at the planned target: nothing to write.  Keep the journal's
        # original ``before``/``target`` (resume-reconcile + rollback contract:
        # rollback of an applied item restores the pre-write ``before``).
        return {
            "kind": "noop",
            "note": noop_note,
            "after": live.to_before(),
            "material_id": live.material_id,
            "state": None,
        }

    if precheck:
        changed = live.synonyms != before_syn
        if not changed and before.get("data_updated_at"):
            changed = live.data_updated_at != before.get("data_updated_at")
        if changed:
            return {
                "kind": "conflict",
                "error": "precheck: live state changed before write",
                "after": live.to_before(),
            }
        return {"kind": "write", "item": dict(item), "state": None}

    if mode == "merge" and allow_live_additions:
        if live.synonyms == before_syn:
            return {"kind": "write", "item": dict(item), "state": None}

        def norm(value: str) -> str:
            return normalize_key(value, casefold=casefold, fold_yo=fold_yo)

        before_keys = {norm(x) for x in before_syn}
        live_keys = {norm(x) for x in live.synonyms}
        if not before_keys <= live_keys:
            return {
                "kind": "conflict",
                "error": "live check: merge would overwrite synonyms changed since dry-run",
                "after": live.to_before(),
            }
        added = [x for x in target if norm(x) not in before_keys]
        new_target = list(live.synonyms)
        seen = set(live_keys)
        for value in added:
            key = norm(value)
            if key in seen:
                continue
            seen.add(key)
            new_target.append(value)
        if new_target == live.synonyms:
            return {
                "kind": "noop",
                "note": noop_note,
                "after": live.to_before(),
                "material_id": live.material_id,
                "state": {
                    "before": live.to_before(),
                    "target": new_target,
                    "material_id": live.material_id,
                },
            }
        new_item = {
            **dict(item),
            "before": live.to_before(),
            "target": new_target,
            "material_id": live.material_id,
        }
        return {
            "kind": "write",
            "item": new_item,
            "state": {
                "before": live.to_before(),
                "target": new_target,
                "material_id": live.material_id,
            },
        }

    # replace / wipe / restore (and merge when live additions are not allowed)
    if live.synonyms == before_syn:
        return {"kind": "write", "item": dict(item), "state": None}
    return {
        "kind": "conflict",
        "error": "live check: synonyms changed since dry-run (live != before)",
        "after": live.to_before(),
    }


def _apply_live_decision(
    journal: Journal,
    run_id: str,
    item: Mapping[str, Any],
    decision: Mapping[str, Any],
) -> dict[str, Any]:
    """Persist a ``_decide_live_action`` decision to the journal.

    Returns the same action shape as ``_live_check_before_write``:
    ``{"action": "write", "item": ...}`` or ``{"action": "done", ...}``.
    """
    sid = int(item["subject_id"])
    kind = decision["kind"]

    if kind == "conflict":
        journal.mark_conflict(
            run_id, sid, error=decision["error"], after=decision.get("after")
        )
        return {"action": "done", "status": "conflict", "error": decision["error"]}

    if kind == "error":
        journal.mark_error(
            run_id,
            sid,
            error=decision["error"],
            http_status=decision.get("http_status"),
        )
        return {
            "action": "done",
            "status": "error",
            "http_status": decision.get("http_status"),
            "error": decision["error"],
        }

    if kind == "noop":
        state = decision.get("state")
        if state is not None:
            _update_journal_item_state(
                journal,
                run_id,
                sid,
                before=(
                    state.get("before")
                    if state.get("before") is not None
                    else dict(item.get("before") or {})
                ),
                target=(
                    state.get("target")
                    if state.get("target") is not None
                    else list(item.get("target") or [])
                ),
                material_id=state.get("material_id"),
            )
        journal.mark_applied(
            run_id,
            sid,
            after=decision["after"],
            material_id=decision.get("material_id"),
            note=decision.get("note"),
        )
        return {
            "action": "done",
            "status": "applied",
            "reconciled": True,
            "note": decision.get("note"),
        }

    # kind == "write"
    state = decision.get("state")
    if state is not None:
        _update_journal_item_state(
            journal,
            run_id,
            sid,
            before=state["before"],
            target=state["target"],
            material_id=state.get("material_id"),
        )
        updated = journal.get_item(run_id, sid)
        assert updated is not None
        return {"action": "write", "item": updated}
    return {"action": "write", "item": dict(decision["item"])}


def _live_check_before_write(
    client: WaniKaniClient,
    journal: Journal,
    run_id: str,
    item: Mapping[str, Any],
    *,
    mode: str,
    precheck: bool,
    allow_live_additions: bool,
    casefold: bool = True,
    fold_yo: bool = False,
    missing_is_error: bool = False,
    noop_note: str = "already at target",
) -> dict[str, Any]:
    """Fresh per-item GET + conflict/no-op decision right before a write.

    Used by ``resume_run`` for the small pending tail.  ``apply_plan`` does one
    bulk collection GET instead and shares the pure decision
    ``_decide_live_action``.  Returns ``{"action": "write", "item": ...}``
    when the write may proceed, or ``{"action": "done", ...}`` when the item
    was already resolved (applied no-op / conflict / pending GET failure /
    error).
    """
    sid = int(item["subject_id"])
    op = str(item["op"])
    prefix = "precheck: " if precheck else "live check: "

    try:
        live = (
            fetch_material(client, int(item["material_id"]))
            if op == "update" and item.get("material_id")
            else find_material(client, sid)
        )
    except WaniKaniError as exc:
        journal.mark_pending_error(run_id, sid, error=f"{prefix}GET failed: {exc}")
        return {
            "action": "done",
            "status": "pending",
            "get_failed": True,
            "abort": True,
            "error": f"live check GET failed for subject {sid}: {exc}",
        }

    decision = _decide_live_action(
        item,
        live,
        mode=mode,
        precheck=precheck,
        allow_live_additions=allow_live_additions,
        casefold=casefold,
        fold_yo=fold_yo,
        missing_is_error=missing_is_error,
        noop_note=noop_note,
    )
    return _apply_live_decision(journal, run_id, item, decision)


# -- apply / write core -----------------------------------------------------------


def _verify_after(item: Mapping[str, Any], after: Material) -> list[str]:
    problems: list[str] = []
    if after.subject_id != int(item["subject_id"]):
        problems.append(f"subject_id mismatch: {after.subject_id} != {item['subject_id']}")
    if after.synonyms != list(item["target"]):
        problems.append(
            f"meaning_synonyms mismatch: server {after.synonyms!r} != target {list(item['target'])!r}"
        )
    if item.get("material_id") is not None and after.material_id != int(item["material_id"]):
        problems.append(f"material_id mismatch: {after.material_id} != {item['material_id']}")
    before = item.get("before") or {}
    if after.meaning_note != (before.get("meaning_note") or ""):
        problems.append("meaning_note changed unexpectedly")
    if after.reading_note != (before.get("reading_note") or ""):
        problems.append("reading_note changed unexpectedly")
    return problems


def _reconcile_unknown(
    client: WaniKaniClient,
    journal: Journal,
    run_id: str,
    item: Mapping[str, Any],
    exc: Exception,
) -> dict[str, Any]:
    """Fresh GET after a timeout/5xx write error: applied / pending / conflict."""
    sid = int(item["subject_id"])
    op = item["op"]
    target = list(item["target"])
    before = item.get("before") or {}
    try:
        live = (
            fetch_material(client, int(item["material_id"]))
            if item.get("material_id")
            else find_material(client, sid)
        )
    except WaniKaniError as exc2:
        journal.mark_pending_error(
            run_id, sid, error=f"write outcome unknown ({type(exc).__name__}); reconcile GET failed ({exc2})"
        )
        return {"status": "pending", "abort": True, "error": str(exc)}
    if live is None:
        if op == "create":
            journal.mark_pending_error(
                run_id, sid,
                error=f"POST not confirmed ({type(exc).__name__}); no material found by GET; safe to retry",
            )
            return {
                "status": "pending",
                "abort": True,
                "safe_retry": True,
                "error": f"POST not confirmed ({type(exc).__name__}); no material found — safe to resume",
            }
        journal.mark_error(run_id, sid, error=f"material not found after write error: {exc}", http_status=404)
        return {"status": "error", "http_status": 404, "abort": True}
    if live.synonyms == target:
        journal.mark_applied(
            run_id, sid, after=live.to_before(), material_id=live.material_id,
            note=f"reconciled after {type(exc).__name__}",
        )
        return {"status": "applied", "reconciled": True}
    before_syn = list(before.get("meaning_synonyms") or [])
    notes_same = live.meaning_note == (before.get("meaning_note") or "") and live.reading_note == (
        before.get("reading_note") or ""
    )
    if live.synonyms == before_syn and notes_same:
        journal.mark_pending_error(
            run_id, sid,
            error=f"{type(exc).__name__}: write not applied; live state unchanged; safe to retry",
        )
        return {
            "status": "pending",
            "abort": True,
            "safe_retry": True,
            "error": f"{type(exc).__name__}: write not applied (live state unchanged) — safe to resume",
        }
    journal.mark_conflict(
        run_id, sid,
        error=f"live state differs from before and target after {type(exc).__name__}",
        after=live.to_before(),
    )
    return {"status": "conflict", "abort": True}


def _attempt_write(
    client: WaniKaniClient,
    journal: Journal,
    run_id: str,
    item: Mapping[str, Any],
    *,
    verify_get: bool = False,
) -> dict[str, Any]:
    """One attempt to apply a journaled item.  Never blindly repeats a write."""
    sid = int(item["subject_id"])
    op = item["op"]
    target = list(item["target"])
    before = item.get("before") or {}
    journal.increment_attempts(run_id, sid)
    try:
        if op == "update":
            payload = client.update_study_material(
                int(item["material_id"]), {"meaning_synonyms": target}
            )
        elif op == "create":
            payload = client.create_study_material(sid, target)
        else:
            raise ValueError(f"unsupported journal op: {op!r}")
    except WaniKaniAuthError as exc:
        journal.mark_error(run_id, sid, error=str(exc))
        return {"status": "aborted", "abort": True, "error": str(exc)}
    except WaniKaniValidationError as exc:
        journal.mark_error(run_id, sid, error=str(exc), http_status=422)
        return {"status": "aborted", "abort": True, "error": str(exc), "http_status": 422}
    except WaniKaniNotFoundError as exc:
        journal.mark_error(run_id, sid, error=str(exc), http_status=404)
        return {"status": "error", "http_status": 404, "error": str(exc)}
    except WaniKaniConflictError as exc:
        try:
            live = find_material(client, sid)
        except WaniKaniError as exc2:
            journal.mark_pending_error(
                run_id, sid, error=f"409 conflict; reconcile GET failed: {exc2}", http_status=409
            )
            return {
                "status": "pending",
                "abort": True,
                "http_status": 409,
                "error": f"409 conflict; reconcile GET failed: {exc2} — safe to resume",
            }
        if live is not None and live.synonyms == target:
            journal.mark_applied(run_id, sid, after=live.to_before(), material_id=live.material_id,
                                 note="reconciled after 409")
            return {"status": "applied", "reconciled": True}
        journal.mark_conflict(
            run_id, sid, error=f"409 conflict: {exc}",
            after=live.to_before() if live else None, http_status=409,
        )
        return {"status": "conflict", "abort": True, "http_status": 409}
    except WaniKaniRateLimitError as exc:
        journal.mark_pending_error(
            run_id, sid, error=f"429 after retries (not applied; safe to retry): {exc}", http_status=429
        )
        return {
            "status": "pending",
            "abort": True,
            "http_status": 429,
            "safe_retry": True,
            "error": f"429 after retries (not applied) — safe to resume: {exc}",
        }
    except (WaniKaniServerError, WaniKaniNetworkError) as exc:
        return _reconcile_unknown(client, journal, run_id, item, exc)
    except ValueError as exc:
        # e.g. a 2xx response with a non-JSON body (proxy / captive portal):
        # the write may or may not have been applied -- reconcile with a GET.
        return _reconcile_unknown(client, journal, run_id, item, exc)

    try:
        after = material_from_resource(payload)
    except (ValueError, KeyError, TypeError) as exc:
        journal.mark_error(run_id, sid, error=f"unexpected API response: {exc}")
        return {"status": "aborted", "abort": True, "error": str(exc)}

    problems = _verify_after(item, after)
    if problems:
        message = "; ".join(problems)
        journal.mark_error(run_id, sid, error=message, after=after.to_before())
        return {"status": "aborted", "abort": True, "error": message}

    if verify_get:
        try:
            live = fetch_material(client, after.material_id)
        except WaniKaniError as exc:
            journal.mark_applied(
                run_id, sid, after=after.to_before(), material_id=after.material_id,
                note=f"written (response-confirmed); verify GET failed: {exc}",
            )
            return {"status": "applied", "verified": False}
        if (
            live is None
            or live.synonyms != target
            or live.meaning_note != (before.get("meaning_note") or "")
            or live.reading_note != (before.get("reading_note") or "")
        ):
            journal.mark_error(
                run_id, sid, error="verify GET mismatch", after=live.to_before() if live else None
            )
            return {"status": "aborted", "abort": True, "error": "verify GET mismatch"}

    journal.mark_applied(run_id, sid, after=after.to_before(), material_id=after.material_id)
    return {"status": "applied", "verified": bool(verify_get)}


def _run_status(journal: Journal, run_id: str, *, aborted: bool) -> str:
    statuses = Counter(it["status"] for it in journal.list_items(run_id))
    if aborted:
        return "incomplete" if statuses.get("pending") else "aborted"
    if statuses.get("pending"):
        return "incomplete"
    if statuses.get("error") or statuses.get("conflict"):
        return "completed_with_errors"
    return "completed"


def apply_plan(
    client: WaniKaniClient,
    journal: Journal,
    plan: Mapping[str, Any],
    *,
    run_id: str | None = None,
    account_id: str | None = None,
    dataset_version: str | None = None,
    verify_get: bool = False,
    precheck: bool = False,
    progress: Callable[[int, int, Mapping[str, Any]], None] | None = None,
    pause_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Apply write items of a dry-run plan with a SQLite journal.

    The stale-plan guard is one **bulk preflight** before the first write: a
    single paginated collection GET of ``/study_materials``
    (``fetch_all_study_materials``, ``per_page=500``: ~19 GET for 9.4k
    materials, ~20 s at 48 RPM) indexed by ``subject_id``.  Every pending
    write item is decided against that snapshot with the same pure rules as
    ``resume_run``'s per-item live check; there is no GET per PUT/POST:

    * ``merge``: live synonyms must still contain every ``before`` synonym
      and the notes must be unchanged; the PUT target is recalculated from
      live (live + the plan's added values), so synonyms added by the user
      between dry-run and apply are preserved, and the journal's
      ``before``/``target`` are refreshed.  Otherwise the item becomes
      ``conflict`` and nothing is written.
    * ``replace`` / ``wipe`` / ``restore``: live must still equal ``before``
      (if live already equals ``target`` the item is an ``applied`` no-op);
      otherwise ``conflict`` and nothing is written.
    * ``create``: no material -> POST; an existing material already equal to
      ``target`` -> ``applied`` no-op (with the live state recorded as
      ``before`` and its ``material_id`` recorded, so a rollback does not wipe
      a pre-existing material); different synonyms -> ``conflict``.

    ``precheck=True`` is stricter: any change of the live state (changed
    notes, added synonyms for merge, a changed ``data_updated_at``) is a
    conflict.  It uses the same single bulk preflight, so it costs the same
    ~19 GETs and is not slower than a normal apply.

    Preflight-resolved items (``conflict`` / ``applied`` no-op) are journaled
    and counted as processed; only the remaining items are written, with no
    GET before PUT/POST.  A reconcile GET after timeout/5xx/409 and
    ``verify_get`` still run when needed; ``resume_run`` keeps its per-item
    GET for the (normally small) pending tail.

    The plan (``plan_version`` + item structure) is validated before the
    first network or journal operation; a bad plan raises ``ValueError``
    without writing anything.  If the preflight collection GET fails
    (``WaniKaniError``), nothing is written: all items stay ``pending``, the
    run is closed as ``incomplete``, and the error is raised as
    ``WaniKaniError``.

    ``pause_check`` (optional) is polled before the preflight and between
    writes; while it returns True the worker sleeps (0.5 s poll) without
    touching the account.
    """
    items = validate_plan(plan)
    mode = str(plan.get("mode"))
    plan_params = plan.get("params") if isinstance(plan.get("params"), Mapping) else {}
    casefold, fold_yo = _norm_flags(plan_params)
    write_items = [it for it in items if it["op"] in WRITE_OPS]
    actual_account = ensure_account(client, journal, account_id)
    run_id = run_id or new_run_id(mode)
    journal.create_run(
        run_id,
        mode,
        account_id=actual_account,
        dataset_version=dataset_version,
        params={
            "plan_generated_at": plan.get("generated_at"),
            "plan_summary": plan.get("summary"),
            "precheck": precheck,
            "verify_get": verify_get,
            "casefold": casefold,
            "fold_yo": fold_yo,
        },
    )
    # Journal every write item as ``pending`` up front: if the run stops early
    # (error, 429, crash, Ctrl+C), the remaining items are still known to the
    # journal, the run is reported as incomplete, and ``resume_run`` can
    # reconcile and continue them.
    for it in write_items:
        sid0 = int(it["subject_id"])
        journal.add_item(
            run_id,
            sid0,
            op=str(it["op"]),
            before=it.get("before") or empty_before(sid0),
            target=list(it.get("target") or []),
            desired=it.get("desired"),
            material_id=it.get("material_id"),
        )
    counts: Counter[str] = Counter()
    aborted = False
    abort_reason: str | None = None
    processed = 0
    preflight_error: WaniKaniError | None = None
    write_queue: list[dict[str, Any]] = []

    try:
        if write_items and pause_check is not None:
            while pause_check():
                time.sleep(0.5)
        if write_items:
            # Bulk stale-plan preflight: one paginated collection GET for the
            # whole account (per_page=500), not a GET per PUT/POST.  Decisions
            # use the same pure rules as resume's per-item live check.
            try:
                live_materials: list[Material] | None = fetch_all_study_materials(client)
            except WaniKaniError as exc:
                live_materials = None
                preflight_error = exc
                aborted = True
                abort_reason = (
                    f"preflight GET /study_materials failed: {exc}; nothing was written"
                )
            if live_materials is not None:
                live_by_subject = {m.subject_id: m for m in live_materials}
                pending_by_sid = {
                    int(jit["subject_id"]): jit
                    for jit in journal.list_items(run_id, status="pending")
                }
                for it in write_items:
                    sid = int(it["subject_id"])
                    db_item = pending_by_sid.get(sid)
                    assert db_item is not None
                    live = live_by_subject.get(sid)
                    if db_item["op"] == "update" and live is not None:
                        mid = db_item.get("material_id")
                        if mid is None:
                            mid = (db_item.get("before") or {}).get("material_id")
                        # fetch_material(item.material_id) would 404 if the id
                        # changed; keep the same semantics with the subject map.
                        if mid is not None and live.material_id != int(mid):
                            live = None
                    decision = _decide_live_action(
                        db_item,
                        live,
                        mode=mode,
                        precheck=precheck,
                        allow_live_additions=not precheck,
                        casefold=casefold,
                        fold_yo=fold_yo,
                        create_noop_records_live_before=True,
                    )
                    result = _apply_live_decision(journal, run_id, db_item, decision)
                    if result["action"] == "write":
                        write_queue.append(result["item"])
                        continue
                    status = result["status"]
                    processed += 1
                    counts[status] += 1
                    if progress is not None:
                        progress(
                            processed,
                            len(write_items),
                            {"status": status, "subject_id": sid},
                        )

        if preflight_error is None:
            for db_item in write_queue:
                if pause_check is not None:
                    while pause_check():
                        time.sleep(0.5)
                sid = int(db_item["subject_id"])
                outcome = _attempt_write(
                    client, journal, run_id, db_item, verify_get=verify_get
                )
                processed += 1
                status = outcome["status"]
                counts[status] += 1
                if progress is not None:
                    progress(
                        processed,
                        len(write_items),
                        {"status": status, "subject_id": sid},
                    )
                if outcome.get("abort"):
                    aborted = True
                    abort_reason = outcome.get("error") or status
                    break
    except BaseException as exc:
        # Crash / Ctrl+C: keep the journal truthful instead of leaving the run
        # "running" forever; untouched items stay pending for ``resume``.
        statuses = Counter(it["status"] for it in journal.list_items(run_id))
        journal.finish_run(
            run_id,
            "interrupted",
            {
                "run_id": run_id,
                "mode": mode,
                "account_id": actual_account,
                "planned_writes": len(write_items),
                "processed": processed,
                "not_attempted": len(write_items) - processed,
                "error": f"{type(exc).__name__}: {exc}",
                "item_statuses": dict(statuses),
                "status": "interrupted",
            },
        )
        raise

    statuses = Counter(it["status"] for it in journal.list_items(run_id))
    summary = {
        "run_id": run_id,
        "mode": mode,
        "account_id": actual_account,
        "planned_writes": len(write_items),
        "processed": processed,
        "not_attempted": len(write_items) - processed,
        "counts": {k: int(v) for k, v in counts.items()},
        "item_statuses": dict(statuses),
        "aborted": aborted,
        "abort_reason": abort_reason,
        "status": _run_status(journal, run_id, aborted=aborted),
    }
    journal.finish_run(run_id, summary["status"], summary)
    if preflight_error is not None:
        raise WaniKaniError(
            f"preflight GET /study_materials failed: {preflight_error}; nothing was written"
        ) from preflight_error
    return summary


# -- resume -----------------------------------------------------------------------


def resume_run(
    client: WaniKaniClient,
    journal: Journal,
    run_id: str,
    *,
    verify_get: bool = False,
    expected_account_id: str | None = None,
    max_items: int | None = None,
    progress: Callable[[int, int, Mapping[str, Any]], None] | None = None,
    pause_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Reconcile ``pending`` items of a run: GET first, write only when safe."""
    run = journal.get_run(run_id)
    if run is None:
        raise KeyError(f"Unknown run: {run_id}")
    actual_account = ensure_account(
        client, journal, expected_account_id or run.get("account_id")
    )
    mode = str(run.get("mode") or "unknown")
    run_params = run.get("params") if isinstance(run.get("params"), Mapping) else {}
    casefold, fold_yo = _norm_flags(run_params)
    pending = journal.list_items(run_id, status="pending")
    if max_items is not None:
        pending = pending[:max_items]
    counts: Counter[str] = Counter()
    aborted = False
    abort_reason: str | None = None
    resumed_total = len(pending)
    resumed_done = 0

    try:
        for item in pending:
            if pause_check is not None:
                while pause_check():
                    time.sleep(0.5)
            sid = int(item["subject_id"])
            # Resume stays strict: write only if live still equals the journal
            # ``before`` (or live already equals ``target`` -> applied no-op).
            check = _live_check_before_write(
                client,
                journal,
                run_id,
                item,
                mode=mode,
                precheck=False,
                allow_live_additions=False,
                casefold=casefold,
                fold_yo=fold_yo,
                missing_is_error=True,
                noop_note="reconciled on resume",
            )
            if check["action"] == "done":
                status = check["status"]
                if check.get("get_failed"):
                    counts["pending"] += 1
                    aborted = True
                    abort_reason = check.get("error") or "resume GET failed"
                    break
                counts[status] += 1
                resumed_done += 1
                if progress is not None:
                    progress(resumed_done, resumed_total, {"status": status, "subject_id": sid})
                if check.get("abort"):
                    aborted = True
                    abort_reason = check.get("error") or status
                    break
                continue
            item = check["item"]
            outcome = _attempt_write(client, journal, run_id, item, verify_get=verify_get)
            status = outcome["status"]
            counts[status] += 1
            resumed_done += 1
            if progress is not None:
                progress(resumed_done, resumed_total, {"status": status, "subject_id": sid})
            if outcome.get("abort"):
                aborted = True
                abort_reason = outcome.get("error") or status
                break
    except BaseException as exc:
        statuses = Counter(it["status"] for it in journal.list_items(run_id))
        journal.finish_run(
            run_id,
            "interrupted",
            {
                "run_id": run_id,
                "mode": run.get("mode"),
                "account_id": actual_account,
                "error": f"{type(exc).__name__}: {exc}",
                "item_statuses": dict(statuses),
                "status": "interrupted",
            },
        )
        raise

    statuses = Counter(it["status"] for it in journal.list_items(run_id))
    summary = {
        "run_id": run_id,
        "mode": run.get("mode"),
        "account_id": actual_account,
        "resumed_items": len(pending),
        "counts": {k: int(v) for k, v in counts.items()},
        "item_statuses": dict(statuses),
        "aborted": aborted,
        "abort_reason": abort_reason,
        "status": _run_status(journal, run_id, aborted=aborted),
    }
    journal.finish_run(run_id, summary["status"], summary)
    return summary


# -- rollback ---------------------------------------------------------------------


def rollback_run(
    client: WaniKaniClient,
    journal: Journal,
    source_run_id: str,
    *,
    partial: bool = False,
    verify_get: bool = False,
    expected_account_id: str | None = None,
) -> dict[str, Any]:
    """Roll back the applied items of ``source_run_id`` into a new rollback run.

    Default (report §9.4): if live state equals the recorded ``after``, restore
    ``before``; if live changed after our write, mark a conflict and do not
    overwrite user edits.  ``partial=True`` additionally allows removing only
    project-added values (confirmed additions from an add-only merge) from a
    changed live array, keeping the user's other values.
    """
    source = journal.get_run(source_run_id)
    if source is None:
        raise KeyError(f"Unknown run: {source_run_id}")
    account_id = ensure_account(
        client, journal, expected_account_id or source.get("account_id")
    )
    source_items = journal.list_items(source_run_id, status="applied")
    new_id = new_run_id("rollback")
    journal.create_run(
        new_id,
        "rollback",
        account_id=account_id,
        # planned_items: rollback adds journal items while it walks the source
        # run, so the GUI needs a stable total for progress/ETA.
        params={"source_run_id": source_run_id, "partial": partial, "planned_items": len(source_items)},
    )
    counts: Counter[str] = Counter()
    aborted = False
    abort_reason: str | None = None

    for src in source_items:
        sid = int(src["subject_id"])
        op = src["op"]
        before = src.get("before") or {}
        before_syn = list(before.get("meaning_synonyms") or [])
        after = src.get("after") or {}
        after_syn = list(after.get("meaning_synonyms")) if after.get("meaning_synonyms") is not None else list(src.get("target") or [])
        try:
            live = (
                fetch_material(client, int(src["material_id"]))
                if src.get("material_id")
                else find_material(client, sid)
            )
        except WaniKaniError as exc:
            journal.add_item(new_id, sid, op="update", before=empty_before(sid), target=before_syn,
                             desired=before_syn, material_id=src.get("material_id"))
            journal.mark_error(new_id, sid, error=f"rollback GET failed: {exc}")
            counts["error"] += 1
            aborted = True
            abort_reason = f"rollback GET failed for subject {sid}: {exc}"
            break

        if live is None:
            journal.add_item(new_id, sid, op="update", before=empty_before(sid), target=before_syn,
                             desired=before_syn, material_id=src.get("material_id"))
            journal.mark_error(new_id, sid, error="rollback: material not found", http_status=404)
            counts["error"] += 1
            continue

        live_before = live.to_before()
        rollback_target: list[str] | None = None
        conflict_message: str | None = None
        skip_reason: str | None = None

        if live.synonyms == after_syn:
            rollback_target = before_syn
        elif live.synonyms == before_syn:
            skip_reason = "already_before"
        elif op == "create" and not live.synonyms:
            skip_reason = "already_rolled_back"
        elif op == "create":
            conflict_message = "rollback: created material has user-added synonyms"
        elif not after_syn:
            # wipe run: live is neither the wiped [] nor the pre-wipe array.
            conflict_message = (
                "rollback: live state changed after wipe (synonyms added); user edits preserved"
            )
        else:
            before_keys = {normalize_key(x) for x in before_syn}
            after_keys = {normalize_key(x) for x in after_syn}
            project_keys = after_keys - before_keys
            add_only = before_keys <= after_keys and bool(project_keys)
            if not project_keys:
                skip_reason = "no_project_values"
            elif partial and add_only:
                proposed = [x for x in live.synonyms if normalize_key(x) not in project_keys]
                if proposed == live.synonyms:
                    skip_reason = "project_values_absent"
                else:
                    rollback_target = proposed
            else:
                proposed = [x for x in live.synonyms if normalize_key(x) not in project_keys] if add_only else None
                conflict_message = (
                    "rollback: live state changed after apply; user edits preserved"
                    + (f"; proposed without project values: {proposed!r}" if proposed is not None else "")
                )

        if skip_reason is not None:
            journal.add_item(new_id, sid, op="update", before=live_before, target=live.synonyms,
                             desired=before_syn, material_id=live.material_id)
            journal.mark_skipped(new_id, sid, error=skip_reason, after=live_before)
            counts["skipped"] += 1
            continue
        if conflict_message is not None:
            journal.add_item(new_id, sid, op="update", before=live_before, target=before_syn,
                             desired=before_syn, material_id=live.material_id)
            journal.mark_conflict(new_id, sid, error=conflict_message, after=live_before)
            counts["conflict"] += 1
            continue

        assert rollback_target is not None
        journal.add_item(
            new_id, sid, op="update", before=live_before, target=rollback_target,
            desired=before_syn, material_id=live.material_id,
        )
        db_item = journal.get_item(new_id, sid)
        assert db_item is not None
        outcome = _attempt_write(client, journal, new_id, db_item, verify_get=verify_get)
        counts[outcome["status"]] += 1
        if outcome.get("abort"):
            aborted = True
            abort_reason = outcome.get("error") or outcome["status"]
            break

    statuses = Counter(it["status"] for it in journal.list_items(new_id))
    summary = {
        "run_id": new_id,
        "mode": "rollback",
        "source_run_id": source_run_id,
        "account_id": account_id,
        "source_applied_items": len(source_items),
        "counts": {k: int(v) for k, v in counts.items()},
        "item_statuses": dict(statuses),
        "aborted": aborted,
        "abort_reason": abort_reason,
        "status": _run_status(journal, new_id, aborted=aborted),
    }
    journal.finish_run(new_id, summary["status"], summary)
    return summary


# -- restore from snapshot --------------------------------------------------------


def fetch_live_materials_for_subjects(
    client: WaniKaniClient, subject_ids: Iterable[int]
) -> dict[int, Material | None]:
    """Fresh GET for a small set of subjects (one filtered GET per subject)."""
    result: dict[int, Material | None] = {}
    for sid in sorted({int(s) for s in subject_ids}):
        result[sid] = find_material(client, sid)
    return result


def restore_from_snapshot(
    client: WaniKaniClient,
    journal: Journal,
    snapshot_materials: Mapping[int, Material],
    subject_ids: Iterable[int],
    *,
    subject_meta: Mapping[int, Mapping[str, Any]] | None = None,
    account_id: str | None = None,
    verify_get: bool = False,
    run_suffix: str = "",
) -> dict[str, Any]:
    """Explicit full restore of the listed subjects to the snapshot arrays."""
    ids = sorted({int(s) for s in subject_ids})
    live = fetch_live_materials_for_subjects(client, ids)
    plan = build_restore_plan(snapshot_materials, live, ids, subject_meta=subject_meta)
    if run_suffix:
        plan["params"]["run_suffix"] = run_suffix
    return apply_plan(
        client, journal, plan, account_id=account_id, verify_get=verify_get
    )


# -- verification -----------------------------------------------------------------


def verify_applied(
    client: WaniKaniClient,
    journal: Journal,
    run_id: str,
    *,
    expected_account_id: str | None = None,
) -> dict[str, Any]:
    """Fresh GET for every applied item and compare with the journal target."""
    run = journal.get_run(run_id)
    if run is None:
        raise KeyError(f"Unknown run: {run_id}")
    ensure_account(client, journal, expected_account_id or run.get("account_id"))
    items = journal.list_items(run_id, status="applied")
    matched = 0
    mismatches: list[dict[str, Any]] = []
    for item in items:
        sid = int(item["subject_id"])
        live = (
            fetch_material(client, int(item["material_id"]))
            if item.get("material_id")
            else find_material(client, sid)
        )
        before = item.get("before") or {}
        target = list(item.get("target") or [])
        problems: list[str] = []
        if live is None:
            problems.append("material not found")
        else:
            if live.synonyms != target:
                problems.append("meaning_synonyms differ from target")
            if live.meaning_note != (before.get("meaning_note") or ""):
                problems.append("meaning_note differs from before")
            if live.reading_note != (before.get("reading_note") or ""):
                problems.append("reading_note differs from before")
        if problems:
            mismatches.append(
                {
                    "subject_id": sid,
                    "material_id": live.material_id if live else item.get("material_id"),
                    "problems": problems,
                    "live": live.to_before() if live else None,
                    "target": target,
                }
            )
        else:
            matched += 1
    return {
        "run_id": run_id,
        "checked": len(items),
        "matched": matched,
        "mismatches": mismatches,
        "ok": matched == len(items),
    }


# -- consistency helper for plans against a live account --------------------------


def summarize_plan(plan: Mapping[str, Any]) -> str:
    """Short human-readable dry-run summary (never includes secrets)."""
    s = plan.get("summary") or {}
    lines = [
        f"mode={plan.get('mode')} generated={plan.get('generated_at')}",
        (
            "items={total_items} writes={writes} (PUT={put}, POST={post}) "
            "skip={skip} conflict={conflict} notes_in_writes={writes_with_notes} "
            "hidden_in_writes={writes_on_hidden_subjects} eta@48rpm={estimated_human_at_48rpm}"
        ).format(**{"total_items": s.get("total_items"), **s}),
    ]
    return "\n".join(lines)
