from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
from snippet_tool.backend import SnippetBackendError, SnippetNotFoundError
from snippet_tool.domain import BulkDeleteResult, SnippetUpsert
from sts_contracts import ResolveResponse, SearchCandidate, SearchResponse

from snippet_api import app as app_module


class FakeBackend:
    def __init__(self) -> None:
        self.search_result = SearchResponse(candidates=[])
        self.suggest_result = SearchResponse(candidates=[])
        self.resolve_result = ResolveResponse(text="ok")
        self.add_result: dict[str, Any] = {"id": "snippet:new", "text": "hello"}
        self.delete_result = BulkDeleteResult(
            deleted=1,
            missing=0,
            total=1,
            deleted_ids=["snippet:1"],
            missing_ids=[],
        )

        self.search_error: Exception | None = None
        self.suggest_error: Exception | None = None
        self.resolve_error: Exception | None = None
        self.add_error: Exception | None = None
        self.delete_error: Exception | None = None
        self.bulk_upsert_error: Exception | None = None
        self.bulk_delete_error: Exception | None = None
        self.last_delete_hard: bool | None = None
        self.last_bulk_delete_hard: bool | None = None

    def search(self, *, query: str, limit: int) -> SearchResponse:
        if self.search_error is not None:
            raise self.search_error
        return self.search_result

    def suggest(self, *, query: str, limit: int) -> SearchResponse:
        if self.suggest_error is not None:
            raise self.suggest_error
        return self.suggest_result

    def resolve(self, *, snippet_id: str) -> ResolveResponse:
        if self.resolve_error is not None:
            raise self.resolve_error
        return self.resolve_result

    def add(self, *, snippet: SnippetUpsert) -> Any:
        if self.add_error is not None:
            raise self.add_error
        return self.add_result

    def delete(self, *, snippet_id: str, hard: bool = False) -> BulkDeleteResult:
        self.last_delete_hard = hard
        if self.delete_error is not None:
            raise self.delete_error
        return self.delete_result

    def bulk_upsert(self, *, snippets: list[SnippetUpsert]) -> Any:
        if self.bulk_upsert_error is not None:
            raise self.bulk_upsert_error
        return {"inserted": len(snippets), "updated": 0, "total": len(snippets), "ids": ["x"]}

    def bulk_delete(self, *, ids: list[str], hard: bool = False) -> BulkDeleteResult:
        self.last_bulk_delete_hard = hard
        if self.bulk_delete_error is not None:
            raise self.bulk_delete_error
        return BulkDeleteResult(
            deleted=len(ids),
            missing=0,
            total=len(ids),
            deleted_ids=ids,
            missing_ids=[],
        )


def test_search_returns_candidates(monkeypatch: Any) -> None:
    backend = FakeBackend()
    backend.search_result = SearchResponse(
        candidates=[SearchCandidate(id="snippet:1", display="One")]
    )
    monkeypatch.setattr(app_module, "get_backend", lambda: backend)

    client = TestClient(app_module.app)
    response = client.post("/search", json={"query": "one", "limit": 5})
    assert response.status_code == 200
    payload = response.json()
    assert payload["candidates"][0]["id"] == "snippet:1"


def test_suggest_returns_candidates(monkeypatch: Any) -> None:
    backend = FakeBackend()
    backend.suggest_result = SearchResponse(
        candidates=[SearchCandidate(id="snippet:1", display="One")]
    )
    monkeypatch.setattr(app_module, "get_backend", lambda: backend)

    client = TestClient(app_module.app)
    response = client.post("/suggest", json={"query": "one", "limit": 5})
    assert response.status_code == 200
    payload = response.json()
    assert payload["candidates"][0]["id"] == "snippet:1"


def test_compatibility_marker_endpoint() -> None:
    client = TestClient(app_module.app)
    response = client.get("/compat")
    assert response.status_code == 200
    payload = response.json()
    assert payload["service"] == "snippet-api"
    assert payload["compatibility"] == "snippet-api/v1"
    assert isinstance(payload["version"], str)


def test_suggest_backend_error_is_stable(monkeypatch: Any) -> None:
    backend = FakeBackend()
    backend.suggest_error = SnippetBackendError(
        code="REDIS_SEARCH_ERROR",
        message="Redis BM25 suggest search failed.",
    )
    monkeypatch.setattr(app_module, "get_backend", lambda: backend)

    client = TestClient(app_module.app)
    response = client.post("/suggest", json={"query": "one", "limit": 5})
    assert response.status_code == 503
    payload = response.json()
    assert payload["error"]["code"] == "REDIS_SEARCH_ERROR"


def test_resolve_not_found_returns_stable_error(monkeypatch: Any) -> None:
    backend = FakeBackend()
    backend.resolve_error = SnippetNotFoundError("missing")
    monkeypatch.setattr(app_module, "get_backend", lambda: backend)

    client = TestClient(app_module.app)
    response = client.post("/resolve", json={"id": "missing"})
    assert response.status_code == 404
    payload = response.json()
    assert payload["error"]["code"] == "NOT_FOUND"


def test_add_conflict_returns_stable_error(monkeypatch: Any) -> None:
    backend = FakeBackend()
    backend.add_error = SnippetBackendError(code="ALREADY_EXISTS", message="exists")
    monkeypatch.setattr(app_module, "get_backend", lambda: backend)

    client = TestClient(app_module.app)
    response = client.post("/add", json={"id": "snippet:1", "text": "hello"})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ALREADY_EXISTS"


def test_add_duplicate_text_returns_conflict(monkeypatch: Any) -> None:
    backend = FakeBackend()
    backend.add_error = SnippetBackendError(code="DUPLICATE_TEXT", message="duplicate")
    monkeypatch.setattr(app_module, "get_backend", lambda: backend)

    client = TestClient(app_module.app)
    response = client.post("/add", json={"text": "hello"})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "DUPLICATE_TEXT"


def test_delete_success(monkeypatch: Any) -> None:
    backend = FakeBackend()
    monkeypatch.setattr(app_module, "get_backend", lambda: backend)

    client = TestClient(app_module.app)
    response = client.post("/delete", json={"id": "snippet:1"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["deleted"] == 1
    assert backend.last_delete_hard is False


def test_delete_hard_flag_is_forwarded(monkeypatch: Any) -> None:
    backend = FakeBackend()
    monkeypatch.setattr(app_module, "get_backend", lambda: backend)

    client = TestClient(app_module.app)
    response = client.post("/delete", json={"id": "snippet:1", "hard": True})
    assert response.status_code == 200
    assert backend.last_delete_hard is True


def test_bulk_upsert_duplicate_text_returns_conflict(monkeypatch: Any) -> None:
    backend = FakeBackend()
    backend.bulk_upsert_error = SnippetBackendError(code="DUPLICATE_TEXT", message="duplicate")
    monkeypatch.setattr(app_module, "get_backend", lambda: backend)

    client = TestClient(app_module.app)
    response = client.post("/bulk-upsert", json={"snippets": [{"text": "hello"}]})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "DUPLICATE_TEXT"


def test_bulk_delete_hard_flag_is_forwarded(monkeypatch: Any) -> None:
    backend = FakeBackend()
    monkeypatch.setattr(app_module, "get_backend", lambda: backend)

    client = TestClient(app_module.app)
    response = client.post("/bulk-delete", json={"ids": ["snippet:1"], "hard": True})
    assert response.status_code == 200
    assert backend.last_bulk_delete_hard is True
