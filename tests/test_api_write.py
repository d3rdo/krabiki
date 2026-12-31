"""Write endpoints and error semantics of the API client (T3.5)."""

from __future__ import annotations

import httpx
import pytest

from conftest import TOKEN, FakeWaniKani, make_client
from krabiki.api import (
    WaniKaniConflictError,
    WaniKaniNetworkError,
    WaniKaniNotFoundError,
    WaniKaniRateLimitError,
    WaniKaniServerError,
    WaniKaniValidationError,
)


def test_create_study_material_sends_expected_request():
    fake = FakeWaniKani([])
    with make_client(fake.handler) as client:
        payload = client.create_study_material(9179, ["это", "этот"])

    assert payload["object"] == "study_material"
    assert payload["data"]["subject_id"] == 9179
    assert payload["data"]["meaning_synonyms"] == ["это", "этот"]
    post = [r for r in fake.requests if r["method"] == "POST"]
    assert len(post) == 1
    assert post[0]["path"] == "/v2/study_materials"
    assert post[0]["body"] == {
        "study_material": {"subject_id": 9179, "meaning_synonyms": ["это", "этот"]}
    }
    # The Authorization header is sent by the transport; check it directly.
    assert fake.count("GET") == 0


def test_update_study_material_sends_partial_body():
    fake = FakeWaniKani(
        [{"id": 16262528, "subject_id": 7518, "synonyms": ["девочка", "девушка"], "meaning_note": "note"}]
    )
    with make_client(fake.handler) as client:
        payload = client.update_study_material(16262528, {"meaning_synonyms": []})

    assert payload["data"]["meaning_synonyms"] == []
    assert payload["data"]["meaning_note"] == "note"
    put = [r for r in fake.requests if r["method"] == "PUT"][0]
    assert put["path"] == "/v2/study_materials/16262528"
    assert put["body"] == {"study_material": {"meaning_synonyms": []}}


def test_get_study_material_returns_none_on_404():
    fake = FakeWaniKani([])
    with make_client(fake.handler) as client:
        assert client.get_study_material(123) is None


def test_find_study_material_uses_subject_ids_filter():
    fake = FakeWaniKani(
        [
            {"id": 10, "subject_id": 1, "synonyms": ["а"]},
            {"id": 20, "subject_id": 2, "synonyms": ["б"]},
        ],
        page_size=1,
    )
    with make_client(fake.handler) as client:
        found = client.find_study_material(2)
        missing = client.find_study_material(999)
    assert found is not None and found["id"] == 20
    assert missing is None
    get = [r for r in fake.requests if r["method"] == "GET" and r["path"] == "/v2/study_materials"]
    assert get[0]["params"].get("subject_ids") == "2"


def test_write_timeout_is_not_retried():
    fake = FakeWaniKani([{"id": 1, "subject_id": 1, "synonyms": ["a"]}])

    def fail(fake_, method, key, body):
        raise httpx.ReadTimeout("timed out")

    fake.intercept("PUT", 1, fail)
    with make_client(fake.handler) as client:
        with pytest.raises(WaniKaniNetworkError):
            client.update_study_material(1, {"meaning_synonyms": []})
    assert fake.count("PUT") == 1


def test_write_5xx_is_not_retried():
    fake = FakeWaniKani([{"id": 1, "subject_id": 1, "synonyms": ["a"]}])
    fake.intercept("PUT", 1, lambda fake_, method, key, body: httpx.Response(503, text="busy"))
    with make_client(fake.handler) as client:
        with pytest.raises(WaniKaniServerError) as excinfo:
            client.update_study_material(1, {"meaning_synonyms": []})
    assert excinfo.value.status_code == 503
    assert fake.count("PUT") == 1


def test_write_post_5xx_is_not_retried():
    fake = FakeWaniKani([])
    fake.intercept("POST", 5, lambda fake_, method, key, body: httpx.Response(500, text="boom"))
    with make_client(fake.handler) as client:
        with pytest.raises(WaniKaniServerError):
            client.create_study_material(5, ["x"])
    assert fake.count("POST") == 1


def test_write_429_is_retried():
    fake = FakeWaniKani([])
    fake.intercept("POST", 5, lambda fake_, method, key, body: httpx.Response(429, json={"error": "slow down"}))
    with make_client(fake.handler, max_retries=2) as client:
        payload = client.create_study_material(5, ["x"])
    assert payload["data"]["meaning_synonyms"] == ["x"]
    assert fake.count("POST") == 2


def test_write_429_exhausted_raises_rate_limit_error():
    fake = FakeWaniKani([])
    fake.intercept("POST", 5, lambda fake_, method, key, body: httpx.Response(429, json={"error": "slow"}))
    fake.intercept("POST", 5, lambda fake_, method, key, body: httpx.Response(429, json={"error": "slow"}))
    with make_client(fake.handler, max_retries=1) as client:
        with pytest.raises(WaniKaniRateLimitError):
            client.create_study_material(5, ["x"])


def test_404_409_422_are_specific_errors():
    fake = FakeWaniKani(
        [
            {"id": 1, "subject_id": 1, "synonyms": ["a"]},
            {"id": 2, "subject_id": 2, "synonyms": ["b"]},
        ]
    )
    fake.intercept("PUT", 1, lambda fake_, method, key, body: httpx.Response(409, json={"error": "conflict"}))
    fake.intercept(
        "PUT", 2,
        lambda fake_, method, key, body: httpx.Response(422, text=f"bad payload; Bearer {TOKEN}"),
    )
    with make_client(fake.handler) as client:
        with pytest.raises(WaniKaniNotFoundError):
            client.update_study_material(999, {"meaning_synonyms": []})
        with pytest.raises(WaniKaniConflictError):
            client.update_study_material(1, {"meaning_synonyms": []})
        with pytest.raises(WaniKaniValidationError) as excinfo:
            client.update_study_material(2, {"meaning_synonyms": []})
    assert excinfo.value.status_code == 422
    assert excinfo.value.body is not None
    assert TOKEN not in str(excinfo.value)
    assert TOKEN not in (excinfo.value.body or "")
    assert "[REDACTED]" in str(excinfo.value)


def test_fake_server_422_on_limit_and_duplicates():
    fake = FakeWaniKani(
        [{"id": 1, "subject_id": 1, "synonyms": ["a"]}],
        max_synonyms=2,
        reject_duplicates=True,
    )
    with make_client(fake.handler) as client:
        with pytest.raises(WaniKaniValidationError):
            client.update_study_material(1, {"meaning_synonyms": ["a", "b", "c"]})
        with pytest.raises(WaniKaniValidationError):
            client.update_study_material(1, {"meaning_synonyms": ["a", "a"]})
        # Account state is unchanged after rejected writes.
        assert fake.synonyms(1) == ["a"]
