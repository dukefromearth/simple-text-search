from __future__ import annotations

from collections.abc import Sequence
from types import SimpleNamespace
from typing import Any, cast

import orjson
from redis.exceptions import ResponseError
from snippet_tool.backend import SnippetBackend, _build_bm25_suggest_query
from snippet_tool.domain import StoredSnippet


class DummyEmbeddingBackend:
    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        raise AssertionError("suggest() must not call embedding backend")


class FakeSearchResult:
    def __init__(self, docs: list[Any]) -> None:
        self.docs = docs


class FakeFTClient:
    def __init__(self, *, docs: list[Any], error: Exception | None = None) -> None:
        self._docs = docs
        self._error = error
        self.last_query: Any = None
        self.last_query_params: dict[str, Any] | None = None

    def search(self, query: Any, query_params: dict[str, Any] | None = None) -> FakeSearchResult:
        self.last_query = query
        self.last_query_params = query_params
        if self._error is not None:
            raise self._error
        return FakeSearchResult(self._docs)


class FakeRedis:
    def __init__(self, ft_client: FakeFTClient) -> None:
        self._ft_client = ft_client
        self.last_index_name: str | None = None

    def ft(self, index_name: str) -> FakeFTClient:
        self.last_index_name = index_name
        return self._ft_client


def _doc_for(snippet: StoredSnippet) -> SimpleNamespace:
    payload = orjson.dumps(snippet.model_dump(by_alias=True, mode="json")).decode("utf-8")
    return SimpleNamespace(snippet_payload=payload)


def test_build_bm25_suggest_query_uses_prefix_on_last_token() -> None:
    assert _build_bm25_suggest_query("picker-smo") == "picker smo*"
    assert _build_bm25_suggest_query("go on vaca") == "go on vaca*"


def test_build_bm25_suggest_query_preserves_completed_trailing_token() -> None:
    assert _build_bm25_suggest_query("go on vaca ") == "go on vaca"
    assert _build_bm25_suggest_query("...") is None


def test_suggest_returns_non_archived_candidates_without_embeddings() -> None:
    active = StoredSnippet.model_validate(
        {"id": "snippet:1", "name": "picker-smoke", "text": "picker-smoke-1"}
    )
    archived = StoredSnippet.model_validate(
        {"id": "snippet:2", "name": "picker-smoke", "text": "picker-smoke-2", "archived": True}
    )

    ft_client = FakeFTClient(docs=[_doc_for(active), _doc_for(archived)])
    redis = FakeRedis(ft_client)
    backend = SnippetBackend(
        redis=cast(Any, redis),
        embedding_backend=cast(Any, DummyEmbeddingBackend()),
    )

    response = backend.suggest(query="picker-smo", limit=5)

    assert [candidate.id for candidate in response.candidates] == ["snippet:1"]
    assert redis.last_index_name == "idx:snippets"
    assert ft_client.last_query is not None
    assert ft_client.last_query_params is None


def test_suggest_returns_empty_when_index_is_missing() -> None:
    ft_client = FakeFTClient(docs=[], error=ResponseError("Unknown Index name"))
    backend = SnippetBackend(
        redis=cast(Any, FakeRedis(ft_client)),
        embedding_backend=cast(Any, DummyEmbeddingBackend()),
    )

    response = backend.suggest(query="picker", limit=5)
    assert response.candidates == []
