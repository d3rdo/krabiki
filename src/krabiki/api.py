"""WaniKani API v2 client (revision 20170710).

HTTP client used for snapshots (Phase 1) and for writing study materials
(Phase 3+):

* ``Authorization: Bearer <token>`` and ``Wanikani-Revision: 20170710``;
* process-wide rate limiter (default 48 requests per minute, below the
  documented 60 RPM ceiling);
* retries on HTTP 429 (honouring ``RateLimit-Reset``); for idempotent
  (GET) requests also on 5xx, timeouts and transport errors with
  exponential backoff and jitter;
* writes (``POST``/``PUT``) are sent with ``idempotent=False``: they are
  never blindly retried after a timeout/5xx because the server may have
  applied them. The caller must reconcile with a fresh GET first
  (report §9.3). 429 is still retried: a rate-limited request was not
  processed;
* cursor pagination through ``pages.next_url``.

The token is never logged and is scrubbed from every exception message.
"""

from __future__ import annotations

import logging
import os
import random
import re
import stat
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Sequence
from urllib.parse import urlparse

import httpx

from . import __version__

API_BASE_URL = "https://api.wanikani.com/v2"
API_REVISION = "20170710"
DEFAULT_TOKEN_PATH = Path.home() / ".config" / "wanikani-ru" / "ro.token"
DEFAULT_WRITE_TOKEN_PATH = Path.home() / ".config" / "wanikani-ru" / "rw.token"
DEFAULT_RPM = 48.0
USER_AGENT = f"krabiki/{__version__}"

logger = logging.getLogger(__name__)

_BEARER_RE = re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]+")
_RATE_LIMIT_PREFIX = "ratelimit-"


class WaniKaniError(Exception):
    """Base class for all client errors. Messages never contain the token."""


class WaniKaniAuthError(WaniKaniError):
    """401/403: token is missing, invalid or lacks permissions."""


class WaniKaniRequestError(WaniKaniError):
    """Non-retryable 4xx response."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class WaniKaniNotFoundError(WaniKaniRequestError):
    """HTTP 404: the resource does not exist (e.g. a missing study material)."""


class WaniKaniConflictError(WaniKaniRequestError):
    """HTTP 409: the server reported a conflict; reconcile with a fresh GET."""


class WaniKaniValidationError(WaniKaniRequestError):
    """HTTP 422: payload rejected (duplicates, limit, invalid value)."""

    def __init__(self, message: str, status_code: int | None = 422, *, body: str | None = None):
        super().__init__(message, status_code=status_code)
        self.body = body


class WaniKaniRateLimitError(WaniKaniError):
    """HTTP 429 persisted after all retries."""


class WaniKaniServerError(WaniKaniError):
    """HTTP 5xx persisted after all retries."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class WaniKaniNetworkError(WaniKaniError):
    """Timeout or transport error persisted after all retries."""


def load_token(path: str | os.PathLike[str] | None = None) -> str:
    """Read the API token from a file (default: ``~/.config/wanikani-ru/ro.token``)."""
    token_path = Path(path).expanduser() if path is not None else DEFAULT_TOKEN_PATH
    try:
        token = token_path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        raise FileNotFoundError(f"Token file not found: {token_path}") from None
    if not token:
        raise ValueError(f"Token file is empty: {token_path}")
    return token


def load_write_token(path: str | os.PathLike[str] | None = None) -> str:
    """Read the write token (default: ``~/.config/wanikani-ru/rw.token``)."""
    token_path = Path(path).expanduser() if path is not None else DEFAULT_WRITE_TOKEN_PATH
    return load_token(token_path)


def token_file_permission_warning(path: str | os.PathLike[str]) -> str | None:
    """Return a warning when a token file is readable by other users (POSIX).

    The token file should be 0600 (owner read/write only).  We only warn: a
    loose mode is the user's choice, but it should never pass silently.
    """
    if os.name != "posix":
        return None
    token_path = Path(path).expanduser()
    try:
        mode = stat.S_IMODE(token_path.stat().st_mode)
    except OSError:
        return None
    if mode & 0o077:
        return (
            f"token file {token_path} is accessible by other users (mode {mode:04o}); "
            f"run: chmod 600 {token_path}"
        )
    return None


def _url_origin(url: str) -> tuple[str, str, int | None] | None:
    """(scheme, hostname, port) for an absolute http(s) URL, else None."""
    try:
        parsed = urlparse(url)
        scheme = (parsed.scheme or "").lower()
        hostname = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError:
        return None
    if scheme not in ("http", "https") or not hostname:
        return None
    if port is None:
        port = 443 if scheme == "https" else 80
    return scheme, hostname, int(port)


class RateLimiter:
    """Thread-safe spacing limiter (requests per minute).

    The clock, wall clock and sleep function are injectable for tests.
    """

    def __init__(
        self,
        max_per_minute: float = DEFAULT_RPM,
        *,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not 0 < max_per_minute <= 60:
            raise ValueError("max_per_minute must be in (0, 60]")
        self.max_per_minute = float(max_per_minute)
        self.interval = 60.0 / self.max_per_minute
        self._clock = clock
        self._wall_clock = wall_clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._next_at = 0.0

    def acquire(self) -> None:
        """Block until the next request slot is available."""
        with self._lock:
            now = self._clock()
            start = max(now, self._next_at)
            delay = start - now
            self._next_at = start + self.interval
        if delay > 0:
            self._sleep(delay)

    def observe(self, headers: Mapping[str, str]) -> None:
        """React to ``RateLimit-*`` response headers when the server sends them.

        If ``RateLimit-Remaining`` is zero, no request is allowed before
        ``RateLimit-Reset`` (Unix seconds).
        """
        remaining = headers.get("RateLimit-Remaining")
        reset = headers.get("RateLimit-Reset")
        if remaining is None or reset is None:
            return
        try:
            remaining_n = int(remaining)
            reset_n = float(reset)
        except (TypeError, ValueError):
            return
        if remaining_n <= 0:
            delay = reset_n - self._wall_clock() + 0.25  # small safety margin
            if delay > 0:
                with self._lock:
                    self._next_at = max(self._next_at, self._clock() + delay)


_GLOBAL_LIMITER_LOCK = threading.Lock()
_GLOBAL_LIMITER: RateLimiter | None = None


def get_default_rate_limiter() -> RateLimiter:
    """Return the process-wide rate limiter shared by all clients."""
    global _GLOBAL_LIMITER
    with _GLOBAL_LIMITER_LOCK:
        if _GLOBAL_LIMITER is None:
            _GLOBAL_LIMITER = RateLimiter(DEFAULT_RPM)
        return _GLOBAL_LIMITER


@dataclass
class Page:
    """One parsed collection page."""

    url: str
    data: list[dict[str, Any]]
    total_count: int | None
    pages: dict[str, Any] = field(default_factory=dict)
    data_updated_at: str | None = None
    status_code: int = 200
    headers: dict[str, str] = field(default_factory=dict)
    payload: dict[str, Any] = field(default_factory=dict)

    @property
    def next_url(self) -> str | None:
        nxt = self.pages.get("next_url") if isinstance(self.pages, dict) else None
        return str(nxt) if nxt else None

    @property
    def rate_limit_headers(self) -> dict[str, str]:
        return {k: v for k, v in self.headers.items() if k.lower().startswith(_RATE_LIMIT_PREFIX)}


class WaniKaniClient:
    """Minimal synchronous WaniKani API v2 client."""

    def __init__(
        self,
        token: str | None = None,
        *,
        token_path: str | os.PathLike[str] | None = None,
        base_url: str = API_BASE_URL,
        rate_limiter: RateLimiter | None = None,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 30.0,
        max_retries: int = 5,
        backoff_base: float = 1.0,
        backoff_cap: float = 60.0,
        sleep: Callable[[float], None] = time.sleep,
        wall_clock: Callable[[], float] = time.time,
        rng: random.Random | None = None,
    ) -> None:
        if token is None:
            token = load_token(token_path)
        if not token:
            raise ValueError("WaniKani token is empty")
        self._token = token
        self._base_url = base_url.rstrip("/")
        base_origin = _url_origin(self._base_url)
        if base_origin is None:
            raise ValueError(f"base_url must be an absolute http(s) URL: {base_url!r}")
        self._base_origin = base_origin
        self._max_retries = max(0, int(max_retries))
        self._backoff_base = float(backoff_base)
        self._backoff_cap = float(backoff_cap)
        self._sleep = sleep
        self._wall_clock = wall_clock
        self._rng = rng or random.Random()
        self._limiter = rate_limiter or get_default_rate_limiter()
        self._http = httpx.Client(
            headers={
                "Authorization": f"Bearer {token}",
                "Wanikani-Revision": API_REVISION,
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
            },
            timeout=httpx.Timeout(timeout),
            transport=transport,
            # Never follow redirects automatically: the client-level
            # Authorization header must not be replayed to another origin.
            follow_redirects=False,
        )

    # -- lifecycle ---------------------------------------------------------

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "WaniKaniClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def __repr__(self) -> str:
        return f"WaniKaniClient(base_url={self._base_url!r}, revision={API_REVISION!r})"

    # -- safety ------------------------------------------------------------

    def scrub(self, text: str) -> str:
        """Remove the token and any Bearer credentials from text."""
        if self._token:
            text = text.replace(self._token, "[REDACTED]")
        return _BEARER_RE.sub("Bearer [REDACTED]", text)

    def _url(self, path_or_url: str) -> str:
        if path_or_url.startswith(("http://", "https://")):
            # Absolute URLs only come from pagination (``pages.next_url``) or
            # callers; the request carries ``Authorization: Bearer <token>``,
            # so a foreign origin (or plain http when the base is https) must
            # be refused instead of leaking the token.
            if _url_origin(path_or_url) != self._base_origin:
                raise WaniKaniError(
                    f"refusing to request a URL outside the API origin "
                    f"({self._base_origin[0]}://{self._base_origin[1]}): {self.scrub(path_or_url)[:200]}"
                )
            return path_or_url
        if path_or_url.startswith(("http:", "https:", "//")):
            raise WaniKaniError(f"unsupported URL scheme: {self.scrub(path_or_url)[:100]}")
        return f"{self._base_url}/{path_or_url.lstrip('/')}"

    # -- retry helpers -----------------------------------------------------

    def _backoff_delay(self, attempt: int) -> float:
        ceiling = min(self._backoff_cap, self._backoff_base * (2 ** attempt))
        # Equal jitter: half fixed, half random.
        return ceiling * (0.5 + 0.5 * self._rng.random())

    def _retry_after_429(self, response: httpx.Response, attempt: int) -> float:
        reset = response.headers.get("RateLimit-Reset")
        delay: float | None = None
        if reset is not None:
            try:
                delay = float(reset) - self._wall_clock()
            except ValueError:
                delay = None
        if delay is None or delay <= 0:
            delay = self._backoff_delay(attempt)
        else:
            # Small jitter after the reset moment so parallel clients do not sync.
            delay = delay + 0.1 + 0.4 * self._rng.random()
        return max(0.0, delay)

    # -- core request ------------------------------------------------------

    def request(
        self,
        method: str,
        path_or_url: str,
        *,
        params: Mapping[str, Any] | None = None,
        json: Any = None,
        idempotent: bool = True,
    ) -> httpx.Response:
        """Perform one HTTP request with rate limiting and retries.

        ``idempotent=False`` is used for POST/PUT: 429 is retried (the request
        was rejected, not applied), but 5xx and timeouts raise immediately so
        the caller can reconcile with a fresh GET instead of blindly repeating
        a write.

        Raises subclasses of :class:`WaniKaniError` with scrubbed messages.
        """
        url = self._url(path_or_url)
        attempts = self._max_retries + 1
        last_problem = "unknown error"
        for attempt in range(attempts):
            self._limiter.acquire()
            try:
                response = self._http.request(method, url, params=params, json=json)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_problem = self.scrub(f"{type(exc).__name__}: {exc}")
                if not idempotent:
                    raise WaniKaniNetworkError(
                        f"{method} {url}: {last_problem} (write outcome unknown; reconcile with GET)"
                    ) from None
                if attempt + 1 >= attempts:
                    raise WaniKaniNetworkError(
                        f"{method} {url} failed after {attempts} attempts: {last_problem}"
                    ) from None
                delay = self._backoff_delay(attempt)
                logger.warning(
                    "%s %s: %s; retry %d/%d in %.2fs",
                    method, url, type(exc).__name__, attempt + 1, self._max_retries, delay,
                )
                self._sleep(delay)
                continue

            self._limiter.observe(response.headers)
            status = response.status_code

            if status == 429:
                delay = self._retry_after_429(response, attempt)
                if attempt + 1 >= attempts:
                    raise WaniKaniRateLimitError(
                        f"{method} {url}: HTTP 429 after {attempts} attempts"
                    )
                logger.warning(
                    "%s %s: HTTP 429; retry %d/%d in %.2fs",
                    method, url, attempt + 1, self._max_retries, delay,
                )
                self._sleep(delay)
                continue

            if 500 <= status <= 599:
                body = self.scrub(response.text[:300])
                if not idempotent or attempt + 1 >= attempts:
                    suffix = f" after {attempts} attempts" if idempotent else ""
                    raise WaniKaniServerError(
                        f"{method} {url}: HTTP {status}{suffix}: {body}",
                        status_code=status,
                    )
                delay = self._backoff_delay(attempt)
                logger.warning(
                    "%s %s: HTTP %d; retry %d/%d in %.2fs",
                    method, url, status, attempt + 1, self._max_retries, delay,
                )
                self._sleep(delay)
                continue

            if status in (401, 403):
                raise WaniKaniAuthError(
                    f"{method} {url}: HTTP {status} (check the token / its permissions)"
                )

            if status >= 400:
                body = self.scrub(response.text[:500])
                if status == 404:
                    raise WaniKaniNotFoundError(
                        f"{method} {url}: HTTP 404: {body}", status_code=404
                    )
                if status == 409:
                    raise WaniKaniConflictError(
                        f"{method} {url}: HTTP 409: {body}", status_code=409
                    )
                if status == 422:
                    raise WaniKaniValidationError(
                        f"{method} {url}: HTTP 422: {body}", status_code=422, body=body
                    )
                raise WaniKaniRequestError(
                    f"{method} {url}: HTTP {status}: {body}", status_code=status
                )

            return response

        # The loop always returns or raises; this is a defensive fallback.
        raise WaniKaniError(f"{method} {url}: {last_problem}")

    # -- high-level API ----------------------------------------------------

    def get(self, path_or_url: str, *, params: Mapping[str, Any] | None = None) -> dict[str, Any]:
        response = self.request("GET", path_or_url, params=params)
        return response.json()

    def get_user(self) -> dict[str, Any]:
        """GET /v2/user."""
        return self.get("/user")

    def get_page(
        self, path_or_url: str, *, params: Mapping[str, Any] | None = None
    ) -> Page:
        response = self.request("GET", path_or_url, params=params)
        payload = response.json()
        return Page(
            url=str(response.request.url),
            data=list(payload.get("data") or []),
            total_count=payload.get("total_count"),
            pages=payload.get("pages") or {},
            data_updated_at=payload.get("data_updated_at"),
            status_code=response.status_code,
            headers={k: v for k, v in response.headers.items()},
            payload=payload,
        )

    def iter_pages(
        self, path_or_url: str, *, params: Mapping[str, Any] | None = None
    ) -> Iterator[Page]:
        """Yield collection pages, following ``pages.next_url``."""
        url: str | None = self._url(path_or_url)
        query: Mapping[str, Any] | None = params
        seen: set[str] = set()
        while url:
            if url in seen:
                raise WaniKaniError(f"Pagination loop detected at {url}")
            seen.add(url)
            page = self.get_page(url, params=query)
            yield page
            query = None
            url = page.next_url

    def iter_collection(
        self, path_or_url: str, *, params: Mapping[str, Any] | None = None
    ) -> Iterator[dict[str, Any]]:
        """Yield all items of a paginated collection."""
        for page in self.iter_pages(path_or_url, params=params):
            yield from page.data

    def iter_subjects(self, *, params: Mapping[str, Any] | None = None) -> Iterator[dict[str, Any]]:
        return self.iter_collection("/subjects", params=params)

    def iter_study_materials(
        self, *, params: Mapping[str, Any] | None = None
    ) -> Iterator[dict[str, Any]]:
        return self.iter_collection("/study_materials", params=params)

    # -- study materials: reads -------------------------------------------------

    def get_study_material(self, material_id: int) -> dict[str, Any] | None:
        """GET /study_materials/{id}; returns ``None`` on 404."""
        try:
            payload = self.get(f"/study_materials/{int(material_id)}")
        except WaniKaniNotFoundError:
            return None
        if payload.get("object") != "study_material":
            raise WaniKaniError(
                f"GET /study_materials/{material_id}: unexpected object {payload.get('object')!r}"
            )
        return payload

    def find_study_material(self, subject_id: int) -> dict[str, Any] | None:
        """Find the account's study material for one subject (GET with subject_ids)."""
        items = list(
            self.iter_collection("/study_materials", params={"subject_ids": str(int(subject_id))})
        )
        for item in items:
            if (item.get("data") or {}).get("subject_id") == int(subject_id):
                return item
        return None

    # -- study materials: writes ------------------------------------------------

    def create_study_material(
        self, subject_id: int, meaning_synonyms: Sequence[str]
    ) -> dict[str, Any]:
        """POST /study_materials (never retried after timeout/5xx: reconcile first)."""
        body = {
            "study_material": {
                "subject_id": int(subject_id),
                "meaning_synonyms": list(meaning_synonyms),
            }
        }
        response = self.request("POST", "/study_materials", json=body, idempotent=False)
        return response.json()

    def update_study_material(
        self, material_id: int, fields: Mapping[str, Any]
    ) -> dict[str, Any]:
        """PUT /study_materials/{id} with a partial field set (e.g. only meaning_synonyms)."""
        body = {"study_material": dict(fields)}
        response = self.request(
            "PUT", f"/study_materials/{int(material_id)}", json=body, idempotent=False
        )
        return response.json()
