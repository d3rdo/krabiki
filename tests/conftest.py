"""Shared fakes for the write-layer tests (not a Phase 1–2 fixture)."""

from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from urllib.parse import urlencode

import httpx

from krabiki.api import WaniKaniClient

TOKEN = "test-token-0123456789abcdef"


class NoWaitLimiter:
    """Rate limiter stub: counts acquire calls without sleeping."""

    def __init__(self) -> None:
        self.calls = 0

    def acquire(self) -> None:
        self.calls += 1

    def observe(self, headers: Any) -> None:
        return None


def make_client(handler: Callable[[httpx.Request], httpx.Response], **kwargs: Any) -> WaniKaniClient:
    kwargs.setdefault("rate_limiter", NoWaitLimiter())
    kwargs.setdefault("sleep", lambda seconds: None)
    kwargs.setdefault("rng", random.Random(42))
    return WaniKaniClient(TOKEN, transport=httpx.MockTransport(handler), **kwargs)


def material_resource(
    mid: int,
    subject_id: int,
    synonyms: list[str] | None = None,
    *,
    meaning_note: str = "",
    reading_note: str = "",
    updated: str = "2026-12-30T00:00:00.000000Z",
    hidden: bool = False,
    subject_type: str = "vocabulary",
) -> dict[str, Any]:
    return {
        "id": mid,
        "object": "study_material",
        "url": f"https://api.wanikani.com/v2/study_materials/{mid}",
        "data_updated_at": updated,
        "data": {
            "created_at": "2026-01-01T00:00:00.000000Z",
            "subject_id": subject_id,
            "subject_type": subject_type,
            "meaning_note": meaning_note,
            "reading_note": reading_note,
            "meaning_synonyms": list(synonyms or []),
            "hidden": hidden,
        },
    }


def _parse_body(request: httpx.Request) -> Any:
    if not request.content:
        return None
    try:
        return json.loads(request.content.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


class FakeWaniKani:
    """In-memory WaniKani API for httpx.MockTransport.

    Supports GET /user, paginated GET /study_materials (``subject_ids`` filter,
    ``page_after_id`` paging), GET/PUT /study_materials/{id}, POST
    /study_materials.  Optional 422 rules: ``max_synonyms`` and
    ``reject_duplicates``.
    """

    BASE = "https://api.wanikani.com/v2"

    def __init__(
        self,
        materials: list[dict[str, Any]] | None = None,
        *,
        account_id: str = "acct-test-0001",
        max_synonyms: int | None = None,
        reject_duplicates: bool = False,
        page_size: int = 2,
        subjects: list[dict[str, Any]] | None = None,
        subscription: dict[str, Any] | None = None,
    ) -> None:
        self.account_id = account_id
        self.max_synonyms = max_synonyms
        self.reject_duplicates = reject_duplicates
        self.page_size = page_size
        self.subscription: dict[str, Any] = {
            "active": True,
            "type": "lifetime",
            "max_level_granted": 60,
            "period_ends_at": None,
        }
        if subscription:
            self.subscription.update(subscription)
        self.subjects: dict[int, dict[str, Any]] = {}
        for spec in subjects or []:
            self.add_subject(spec)
        self.materials: dict[int, dict[str, Any]] = {}
        self.by_subject: dict[int, int] = {}
        self.requests: list[dict[str, Any]] = []
        self.interceptors: dict[tuple[str, int | None], list[Callable[..., Any]]] = {}
        self._next_material_id = 900000
        self._clock = 0
        self._base = datetime(2026, 12, 30, 18, 0, 0, tzinfo=timezone.utc)
        for spec in materials or []:
            self.add_material(spec)

    # -- state helpers -----------------------------------------------------

    def add_subject(self, spec: dict[str, Any]) -> dict[str, Any]:
        sid = int(spec["id"])
        resource = {
            "id": sid,
            "object": spec.get("object", "vocabulary"),
            "url": f"{self.BASE}/subjects/{sid}",
            "data_updated_at": spec.get("data_updated_at", "2026-12-30T00:00:00.000000Z"),
            "data": {
                "level": int(spec.get("level", 1)),
                "characters": spec.get("characters"),
                "slug": spec.get("slug", spec.get("characters") or f"s{sid}"),
                "hidden_at": spec.get("hidden_at"),
                "meanings": spec.get("meanings") or [],
                "auxiliary_meanings": spec.get("auxiliary_meanings") or [],
                "readings": spec.get("readings") or [],
                "parts_of_speech": spec.get("parts_of_speech") or [],
            },
        }
        self.subjects[sid] = resource
        return resource

    def add_material(self, spec: dict[str, Any]) -> dict[str, Any]:
        if spec.get("id") is not None:
            mid = int(spec["id"])
        else:
            self._next_material_id += 1
            mid = self._next_material_id
        resource = material_resource(
            mid,
            int(spec["subject_id"]),
            spec.get("synonyms"),
            meaning_note=spec.get("meaning_note", ""),
            reading_note=spec.get("reading_note", ""),
            updated=spec.get("updated", "2026-12-30T00:00:00.000000Z"),
            hidden=bool(spec.get("hidden", False)),
            subject_type=spec.get("subject_type", "vocabulary"),
        )
        self.materials[mid] = resource
        self.by_subject[int(spec["subject_id"])] = mid
        return resource

    def synonyms(self, subject_id: int) -> list[str] | None:
        mid = self.by_subject.get(int(subject_id))
        if mid is None:
            return None
        return list(self.materials[mid]["data"]["meaning_synonyms"])

    def notes(self, subject_id: int) -> tuple[str, str] | None:
        mid = self.by_subject.get(int(subject_id))
        if mid is None:
            return None
        data = self.materials[mid]["data"]
        return data["meaning_note"], data["reading_note"]

    def material_id(self, subject_id: int) -> int | None:
        return self.by_subject.get(int(subject_id))

    def _touch(self, mid: int) -> None:
        self._clock += 1
        stamp = self._base + timedelta(seconds=self._clock)
        self.materials[mid]["data_updated_at"] = stamp.isoformat(timespec="microseconds").replace("+00:00", "Z")

    def intercept(self, method: str, key: int | None, fn: Callable[..., Any]) -> None:
        """One-shot interceptor: called before normal handling.

        ``fn(fake, method, key, body)`` may mutate the fake, return an
        ``httpx.Response`` to short-circuit, or raise (e.g. ReadTimeout).
        """
        self.interceptors.setdefault((method.upper(), key), []).append(fn)

    def _take_interceptor(self, method: str, key: int | None) -> Callable[..., Any] | None:
        for k in ((method, key), (method, None)):
            bucket = self.interceptors.get(k)
            if bucket:
                return bucket.pop(0)
        return None

    # -- request log / counting -------------------------------------------

    def count(self, method: str | None = None, *, path_prefix: str | None = None) -> int:
        n = 0
        for req in self.requests:
            if method is not None and req["method"] != method.upper():
                continue
            if path_prefix is not None and not req["path"].startswith(path_prefix):
                continue
            n += 1
        return n

    def writes(self) -> int:
        return self.count("PUT") + self.count("POST")

    # -- validation --------------------------------------------------------

    def _validate_synonyms(self, synonyms: Any) -> str | None:
        if not isinstance(synonyms, list) or any(not isinstance(x, str) for x in synonyms):
            return "meaning_synonyms must be an array of strings"
        if self.max_synonyms is not None and len(synonyms) > self.max_synonyms:
            return f"meaning_synonyms must contain at most {self.max_synonyms} items"
        if self.reject_duplicates and len(set(synonyms)) != len(synonyms):
            return "meaning_synonyms contains duplicates"
        return None

    # -- handler -----------------------------------------------------------

    def _subjects_collection(self, request: httpx.Request) -> httpx.Response:
        params = request.url.params
        items = sorted(self.subjects.values(), key=lambda x: int(x["id"]))
        levels = params.get("levels")
        if levels:
            allowed = {int(x) for x in levels.split(",") if x.strip()}
            items = [x for x in items if int(x["data"]["level"]) in allowed]
        requested_per_page = int(params.get("per_page", 100))
        per_page = max(1, min(requested_per_page, self.page_size))
        after = int(params.get("page_after_id", 0))
        remaining = [x for x in items if int(x["id"]) > after]
        page = remaining[:per_page]
        next_url = None
        if len(remaining) > per_page and page:
            query: dict[str, Any] = {"per_page": requested_per_page, "page_after_id": page[-1]["id"]}
            if levels:
                query["levels"] = levels
            next_url = f"{self.BASE}/subjects?{urlencode(query)}"
        payload = {
            "object": "collection",
            "url": f"{self.BASE}/subjects",
            "pages": {"per_page": per_page, "next_url": next_url, "previous_url": None},
            "total_count": len(items),
            "data_updated_at": self._base.isoformat().replace("+00:00", "Z"),
            "data": page,
        }
        return httpx.Response(200, json=payload)

    def _collection(self, items: list[dict[str, Any]], request: httpx.Request) -> httpx.Response:
        params = request.url.params
        subject_ids = params.get("subject_ids")
        if subject_ids:
            allowed = {int(x) for x in subject_ids.split(",") if x.strip()}
            items = [x for x in items if int(x["data"]["subject_id"]) in allowed]
        items = sorted(items, key=lambda x: int(x["id"]))
        total = len(items)
        requested_per_page = int(params.get("per_page", 100))
        per_page = max(1, min(requested_per_page, self.page_size))
        after = int(params.get("page_after_id", 0))
        remaining = [x for x in items if int(x["id"]) > after]
        page = remaining[:per_page]
        next_url = None
        if len(remaining) > per_page and page:
            query: dict[str, Any] = {"per_page": requested_per_page, "page_after_id": page[-1]["id"]}
            if subject_ids:
                query["subject_ids"] = subject_ids
            next_url = f"{self.BASE}/study_materials?{urlencode(query)}"
        payload = {
            "object": "collection",
            "url": f"{self.BASE}/study_materials",
            "pages": {"per_page": per_page, "next_url": next_url, "previous_url": None},
            "total_count": total,
            "data_updated_at": self._base.isoformat().replace("+00:00", "Z"),
            "data": page,
        }
        return httpx.Response(200, json=payload)

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        method = request.method.upper()
        body = _parse_body(request)
        self.requests.append(
            {"method": method, "path": path, "params": dict(request.url.params), "body": body}
        )

        if method == "GET" and path == "/v2/user":
            mid = self._take_interceptor(method, None)
            if mid is not None:
                res = mid(self, method, None, body)
                if isinstance(res, httpx.Response):
                    return res
            return httpx.Response(
                200,
                json={
                    "object": "user",
                    "data": {
                        "id": self.account_id,
                        "subscription": dict(self.subscription),
                    },
                    "data_updated_at": "2026-12-30T06:59:14.382521Z",
                },
            )

        if method == "GET" and path == "/v2/subjects":
            return self._subjects_collection(request)

        if method == "GET" and path == "/v2/study_materials":
            return self._collection(list(self.materials.values()), request)

        if path.startswith("/v2/study_materials/"):
            try:
                mid = int(path.rsplit("/", 1)[-1])
            except ValueError:
                return httpx.Response(404, json={"error": "not found"})
            if method == "GET":
                res = self.materials.get(mid)
                if res is None:
                    return httpx.Response(404, json={"error": "not found"})
                return httpx.Response(200, json=res)
            if method == "PUT":
                interceptor = self._take_interceptor("PUT", mid)
                if interceptor is not None:
                    result = interceptor(self, "PUT", mid, body)
                    if isinstance(result, httpx.Response):
                        return result
                return self._handle_put(mid, body)
            return httpx.Response(404, json={"error": "not found"})

        if method == "POST" and path == "/v2/study_materials":
            payload = (body or {}).get("study_material") or {}
            sid = payload.get("subject_id")
            interceptor = self._take_interceptor("POST", int(sid) if sid is not None else None)
            if interceptor is not None:
                result = interceptor(self, "POST", sid, body)
                if isinstance(result, httpx.Response):
                    return result
            return self._handle_post(body)

        return httpx.Response(404, json={"error": "not found"})

    def _handle_put(self, mid: int, body: Any) -> httpx.Response:
        resource = self.materials.get(mid)
        if resource is None:
            return httpx.Response(404, json={"error": "not found"})
        payload = (body or {}).get("study_material")
        if not isinstance(payload, dict):
            return httpx.Response(422, json={"error": "invalid body"})
        if "meaning_synonyms" in payload:
            problem = self._validate_synonyms(payload["meaning_synonyms"])
            if problem:
                return httpx.Response(422, json={"error": problem, "errors": [problem]})
            resource["data"]["meaning_synonyms"] = list(payload["meaning_synonyms"])
        for field in ("meaning_note", "reading_note"):
            if field in payload:
                resource["data"][field] = payload[field]
        self._touch(mid)
        return httpx.Response(200, json=resource)

    def _handle_post(self, body: Any) -> httpx.Response:
        payload = (body or {}).get("study_material")
        if not isinstance(payload, dict) or "subject_id" not in payload:
            return httpx.Response(422, json={"error": "subject_id is required"})
        sid = int(payload["subject_id"])
        if sid in self.by_subject:
            return httpx.Response(422, json={"error": "study material already exists for this subject"})
        synonyms = payload.get("meaning_synonyms", [])
        problem = self._validate_synonyms(synonyms)
        if problem:
            return httpx.Response(422, json={"error": problem, "errors": [problem]})
        self._next_material_id += 1
        mid = self._next_material_id
        self._clock += 1
        stamp = (self._base + timedelta(seconds=self._clock)).isoformat(timespec="microseconds").replace("+00:00", "Z")
        resource = material_resource(
            mid,
            sid,
            list(synonyms),
            meaning_note=payload.get("meaning_note", ""),
            reading_note=payload.get("reading_note", ""),
            updated=stamp,
            hidden=False,
            subject_type=payload.get("subject_type", "vocabulary"),
        )
        self.materials[mid] = resource
        self.by_subject[sid] = mid
        return httpx.Response(201, json=resource)
