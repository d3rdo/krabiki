"""User import flow: dataset validation -> account/subscription checks -> plan/apply/verify.

This module wraps the safe write layer (``writer.py``) with the end-user
scenario of architecture.md §4.4/§5:

* token is read from a chmod-600 file or entered with a masked prompt and is
  never printed;
* ``GET /user`` checks ``subscription.active`` and ``max_level_granted``
  before any write;
* subjects above ``max_level_granted`` are skipped with an explicit reason;
* hidden subjects are skipped by default;
* plans are saved locally (never published) and applied only with
  ``--execute`` plus the journal lock.
"""

from __future__ import annotations

import getpass
import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence, TextIO

from .api import (
    DEFAULT_WRITE_TOKEN_PATH,
    WaniKaniClient,
    WaniKaniError,
    load_token,
    token_file_permission_warning,
)
from .dataset import answers_from_dataset
from .journal import Journal
from .writer import (
    DEFAULT_RPM,
    Material,
    apply_plan,
    build_merge_plan,
    build_replace_plan,
    build_wipe_plan,
    ensure_account,
    estimate_seconds,
    fetch_all_study_materials,
    format_duration,
    hidden_subject_ids,
    rollback_run,
    resume_run,
    restore_from_snapshot,
    validate_plan,
)


class SubscriptionError(WaniKaniError):
    """The token's account has no active subscription or no level grant."""


class TokenInputError(ValueError):
    """Token could not be resolved from file or masked prompt."""


# -- token / filters --------------------------------------------------------------


def resolve_token(
    token_file: str | Path | None = None,
    *,
    default_path: str | Path = DEFAULT_WRITE_TOKEN_PATH,
    prompt_fn: Callable[[str], str] = getpass.getpass,
    allow_prompt: bool = True,
) -> str:
    """Resolve token from an explicit file, default file, or masked prompt.

    The token value is never logged or echoed.
    """
    if token_file is not None:
        path = Path(token_file).expanduser()
        try:
            token = load_token(path)
        except (FileNotFoundError, ValueError) as exc:
            raise TokenInputError(str(exc)) from None
        _warn_token_permissions(path)
        return token
    default = Path(default_path).expanduser()
    if default.exists():
        try:
            token = load_token(default)
        except (FileNotFoundError, ValueError) as exc:
            raise TokenInputError(str(exc)) from None
        _warn_token_permissions(default)
        return token
    if not allow_prompt:
        raise TokenInputError(f"Token file not found: {default}")
    try:
        token = prompt_fn("WaniKani personal API token (input hidden): ").strip()
    except (EOFError, KeyboardInterrupt):
        raise TokenInputError("token input cancelled") from None
    if not token:
        raise TokenInputError("empty token")
    return token


def _warn_token_permissions(path: Path) -> None:
    """Warn (stderr) when the token file is readable by other users."""
    message = token_file_permission_warning(path)
    if message:
        sys.stderr.write(f"WARNING: {message}\n")


def parse_levels(spec: str | None) -> set[int] | None:
    """Parse ``1-10,12,20-30`` into a set of levels (1..60).

    Dashes typed as en/em dash or minus (``1–10``, ``1—10``, ``1−10``) are
    accepted as range separators too.
    """
    if spec is None or str(spec).strip() == "":
        return None
    normalized = str(spec)
    for dash in ("\u2013", "\u2014", "\u2212"):
        normalized = normalized.replace(dash, "-")
    levels: set[int] = set()
    for part in normalized.replace(" ", "").split(","):
        if not part:
            continue
        if "-" in part:
            lo_s, hi_s = part.split("-", 1)
            try:
                lo, hi = int(lo_s), int(hi_s)
            except ValueError:
                raise ValueError(f"invalid level range: {part!r}") from None
            if lo > hi or lo < 1 or hi > 60:
                raise ValueError(f"level range out of bounds: {part!r}")
            levels.update(range(lo, hi + 1))
        else:
            try:
                value = int(part)
            except ValueError:
                raise ValueError(f"invalid level: {part!r}") from None
            if not 1 <= value <= 60:
                raise ValueError(f"level out of bounds: {value}")
            levels.add(value)
    return levels or None


def parse_subject_ids(spec: str | None) -> list[int] | None:
    if spec is None or str(spec).strip() == "":
        return None
    ids: list[int] = []
    for part in str(spec).replace(" ", "").split(","):
        if not part:
            continue
        try:
            value = int(part)
        except ValueError:
            raise ValueError(f"invalid subject id: {part!r}") from None
        if value <= 0:
            raise ValueError(f"subject id must be positive: {value}")
        ids.append(value)
    return sorted(set(ids)) or None


# -- account checks ---------------------------------------------------------------


def check_account_subscription(client: WaniKaniClient) -> dict[str, Any]:
    """GET /user and enforce active subscription + max_level_granted."""
    payload = client.get_user()
    data = payload.get("data") or {}
    account_id = data.get("id")
    if not account_id:
        raise WaniKaniError("GET /user returned no account id")
    sub = data.get("subscription") or {}
    if sub.get("active") is not True:
        raise SubscriptionError(
            "WaniKani subscription is not active; activate it and retry (nothing was written)"
        )
    max_level = sub.get("max_level_granted")
    if not isinstance(max_level, int) or isinstance(max_level, bool) or not 1 <= max_level <= 60:
        raise SubscriptionError(
            "GET /user returned no valid max_level_granted; refusing to write (nothing was written)"
        )
    return {
        "account_id": str(account_id),
        "subscription": {
            "active": True,
            "type": sub.get("type"),
            "max_level_granted": max_level,
            "period_ends_at": sub.get("period_ends_at"),
        },
        "max_level_granted": max_level,
        "data_updated_at": payload.get("data_updated_at"),
    }


# -- subjects metadata ------------------------------------------------------------


def fetch_subjects_meta(
    client: WaniKaniClient,
    *,
    levels: Iterable[int] | None = None,
    progress: Callable[[str], None] | None = None,
) -> dict[int, dict[str, Any]]:
    """GET /subjects and return minimal metadata keyed by subject id."""
    params: dict[str, Any] = {"per_page": 500}
    if levels is not None:
        level_list = sorted({int(x) for x in levels})
        if level_list:
            params["levels"] = ",".join(str(x) for x in level_list)
    result: dict[int, dict[str, Any]] = {}
    pages = 0
    total_pages: int | None = None
    for page in client.iter_pages("/subjects", params=params):
        pages += 1
        if total_pages is None and page.total_count:
            per = len(page.data) or 500
            total_pages = max(1, (int(page.total_count) + per - 1) // per)
        if progress is not None:
            suffix = f" из {total_pages}" if total_pages else ""
            progress(f"читаю subjects: стр. {pages}{suffix} · предметов {len(result)}…")
        for item in page.data:
            data = item.get("data") or {}
            sid = item.get("id")
            if sid is None:
                continue
            result[int(sid)] = {
                "id": int(sid),
                "object": item.get("object"),
                "level": data.get("level"),
                "characters": data.get("characters"),
                "slug": data.get("slug"),
                "hidden_at": data.get("hidden_at"),
            }
    return result


def filter_desired_for_account(
    records: Sequence[Mapping[str, Any]],
    subject_meta: Mapping[int, Mapping[str, Any]],
    *,
    max_level_granted: int,
    levels: set[int] | None = None,
    subject_ids: Iterable[int] | None = None,
) -> tuple[dict[int, list[str]], dict[str, int]]:
    """Combine dataset answers with account limits; return desired + skip counters."""
    answers = answers_from_dataset(records)
    wanted_ids = {int(x) for x in subject_ids} if subject_ids is not None else None
    desired: dict[int, list[str]] = {}
    skipped: Counter[str] = Counter()
    for sid in sorted(answers):
        if wanted_ids is not None and sid not in wanted_ids:
            skipped["filtered_by_subject_id"] += 1
            continue
        meta = subject_meta.get(sid)
        if meta is None:
            if levels is not None:
                skipped["outside_selected_levels"] += 1
            else:
                skipped["unknown_subject"] += 1
            continue
        level = meta.get("level")
        if not isinstance(level, int):
            skipped["unknown_subject"] += 1
            continue
        if level > max_level_granted:
            skipped["above_max_level"] += 1
            continue
        if levels is not None and level not in levels:
            skipped["outside_selected_levels"] += 1
            continue
        desired[sid] = list(answers[sid])
    return desired, dict(sorted(skipped.items()))


# -- planning ---------------------------------------------------------------------


def build_import_plan(
    client: WaniKaniClient,
    records: Sequence[Mapping[str, Any]] | None,
    *,
    mode: str = "replace",
    levels: set[int] | None = None,
    subject_ids: Iterable[int] | None = None,
    limit: int = 8,
    hidden_policy: str = "skip",
    dataset_path: str | Path | None = None,
    dataset_version: str | None = None,
    dataset_sha256: str | None = None,
    subject_meta: Mapping[int, Mapping[str, Any]] | None = None,
    materials: Sequence[Material] | None = None,
    account_info: Mapping[str, Any] | None = None,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Read-only plan for the user's account (GET /user + subjects + materials)."""

    def report(text: str) -> None:
        if progress is not None:
            progress(text)

    if mode not in ("replace", "merge", "wipe"):
        raise ValueError("mode must be replace, merge or wipe")
    if hidden_policy not in ("skip", "include", "wipe"):
        raise ValueError("hidden_policy must be 'skip', 'include' or 'wipe'")
    if mode in ("replace", "merge") and hidden_policy not in ("skip", "include"):
        raise ValueError("hidden_policy must be 'skip' or 'include' for replace/merge")
    if account_info is None:
        report("проверяю аккаунт (GET /user)…")
        account = check_account_subscription(client)
    else:
        account = dict(account_info)
    max_level = int(account["max_level_granted"])
    if materials is None:
        report("читаю study materials…")
        materials = fetch_all_study_materials(client, progress=progress)
    else:
        materials = list(materials)
    if subject_meta is None:
        # If only selected levels are requested, fetch only those levels (the
        # account limit is enforced below so above_max_level is counted).
        report("читаю subjects…")
        subject_meta = fetch_subjects_meta(client, levels=levels, progress=progress)
    report("строю план…")
    meta_map = {int(k): dict(v) for k, v in subject_meta.items()}
    hidden_ids = hidden_subject_ids(meta_map)

    skipped: dict[str, int] = {}
    if mode == "wipe":
        wipe_hidden = "wipe" if hidden_policy in ("wipe", "include") else "skip"
        wipe_materials = materials
        if levels is not None:
            # ``--levels`` must never widen a wipe: keep only materials whose
            # subject is known to be in the selected levels.
            wipe_materials = [
                m
                for m in materials
                if isinstance((meta_map.get(m.subject_id) or {}).get("level"), int)
                and meta_map[m.subject_id]["level"] in levels
            ]
        plan = build_wipe_plan(
            wipe_materials,
            hidden_policy=wipe_hidden,
            hidden_subject_ids=hidden_ids,
            subject_meta=meta_map,
            include_subject_ids=subject_ids,
        )
    else:
        if records is None:
            raise ValueError("records/dataset is required for replace/merge")
        desired, skipped = filter_desired_for_account(
            records,
            meta_map,
            max_level_granted=max_level,
            levels=levels,
            subject_ids=subject_ids,
        )
        materials_by_subject = {m.subject_id: m for m in materials}
        if mode == "merge":
            plan = build_merge_plan(
                materials_by_subject,
                desired,
                subject_meta=meta_map,
                hidden_subject_ids=hidden_ids,
                hidden_policy=hidden_policy,
                limit=limit,
                subject_ids=subject_ids,
            )
        else:
            plan = build_replace_plan(
                materials_by_subject,
                desired,
                subject_meta=meta_map,
                hidden_subject_ids=hidden_ids,
                hidden_policy=hidden_policy,
                limit=limit,
                subject_ids=subject_ids,
            )
    plan["source"] = {
        "dataset": str(dataset_path) if dataset_path is not None else None,
        "dataset_version": dataset_version,
        "dataset_sha256": dataset_sha256,
    }
    plan["params"]["limit"] = limit
    plan["params"]["hidden_policy"] = hidden_policy
    plan["params"]["levels"] = sorted(levels) if levels is not None else None
    plan["params"]["max_level_granted"] = max_level
    plan["summary"]["dataset_version"] = dataset_version
    plan["summary"]["account_max_level_granted"] = max_level
    plan["summary"]["skipped"] = skipped
    plan["summary"]["skipped_above_max_level"] = int(skipped.get("above_max_level", 0))
    plan["summary"]["skipped_outside_selected_levels"] = int(skipped.get("outside_selected_levels", 0))
    plan["summary"]["skipped_unknown_subject"] = int(skipped.get("unknown_subject", 0))
    plan["summary"]["estimated_human_at_48rpm"] = format_duration(
        estimate_seconds(int(plan["summary"].get("writes", 0)), DEFAULT_RPM)
    )
    return plan


def write_plan(path: str | Path, plan: Mapping[str, Any]) -> Path:
    """Write a plan (private: created 0600 from the start, atomic replace)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(plan, ensure_ascii=False, indent=2) + "\n"
    tmp = target.with_name(target.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, target)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
    return target


# -- progress ---------------------------------------------------------------------


def make_progress_callback(
    total: int,
    *,
    stream: TextIO | None = None,
    every: int | None = None,
) -> Callable[[int, int, Mapping[str, Any]], None]:
    """Progress + ETA printer without secrets (status counts only)."""
    out = stream if stream is not None else sys.stderr
    step = every if every is not None else max(1, int(total) // 20 if total else 1)
    seen = 0
    statuses: Counter[str] = Counter()

    def callback(done: int, current_total: int, info: Mapping[str, Any]) -> None:
        nonlocal seen
        statuses[str(info.get("status") or "unknown")] += 1
        seen += 1
        if seen % step != 0 and done < current_total:
            return
        remaining = max(0, current_total - done)
        eta_seconds = estimate_seconds(remaining, DEFAULT_RPM)
        pct = (done / current_total * 100.0) if current_total else 100.0
        counts_txt = " ".join(f"{k}={v}" for k, v in sorted(statuses.items()))
        try:
            out.write(
                f"progress {done}/{current_total} ({pct:.1f}%) "
                f"eta={format_duration(eta_seconds)} {counts_txt}\n"
            )
            out.flush()
        except (OSError, ValueError):
            pass

    return callback


# -- verification -----------------------------------------------------------------


def verify_run_collection(
    client: WaniKaniClient,
    journal: Journal,
    run_id: str,
    *,
    expected_account_id: str | None = None,
) -> dict[str, Any]:
    """Post-verify a run via one full GET /study_materials collection."""
    run = journal.get_run(run_id)
    if run is None:
        raise KeyError(f"Unknown run: {run_id}")
    ensure_account(client, journal, expected_account_id or run.get("account_id"))
    materials = fetch_all_study_materials(client)
    by_subject = {m.subject_id: m for m in materials}
    items = journal.list_items(run_id, status="applied")
    matched = 0
    mismatches: list[dict[str, Any]] = []
    for item in items:
        sid = int(item["subject_id"])
        live = by_subject.get(sid)
        before = item.get("before") or {}
        target = list(item.get("target") or [])
        problems: list[str] = []
        if live is None:
            problems.append("material not found in collection")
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
                    "target": target,
                }
            )
        else:
            matched += 1
    return {
        "run_id": run_id,
        "method": "collection_get",
        "checked": len(items),
        "matched": matched,
        "mismatches": mismatches,
        "ok": matched == len(items),
    }


def apply_import_plan(
    client: WaniKaniClient,
    journal: Journal,
    plan: Mapping[str, Any],
    *,
    verify_get: bool = False,
    precheck: bool = False,
    progress_stream: TextIO | None = None,
    pause_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    validate_plan(plan)
    writes = int((plan.get("summary") or {}).get("writes") or 0)
    cb = make_progress_callback(writes, stream=progress_stream) if writes else None
    return apply_plan(
        client,
        journal,
        plan,
        dataset_version=(plan.get("source") or {}).get("dataset_version"),
        verify_get=verify_get,
        precheck=precheck,
        progress=cb,
        pause_check=pause_check,
    )


__all__ = [
    "SubscriptionError",
    "TokenInputError",
    "apply_import_plan",
    "build_import_plan",
    "check_account_subscription",
    "fetch_subjects_meta",
    "filter_desired_for_account",
    "make_progress_callback",
    "parse_levels",
    "parse_subject_ids",
    "resolve_token",
    "verify_run_collection",
    "write_plan",
]
