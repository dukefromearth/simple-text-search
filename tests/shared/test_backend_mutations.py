from __future__ import annotations

from collections.abc import Sequence
from fnmatch import fnmatch
from typing import Any, cast

import pytest
from snippet_tool.backend import SnippetBackend, SnippetBackendError
from snippet_tool.domain import SnippetUpsert


class DummyEmbeddingBackend:
    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [[0.1, 0.2, 0.3] for _ in texts]


class FakePipeline:
    def __init__(self, redis: FakeRedis) -> None:
        self._redis = redis
        self._ops: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    def hset(self, key: str, *args: Any, **kwargs: Any) -> FakePipeline:
        self._ops.append(("hset", (key, *args), kwargs))
        return self

    def execute(self) -> list[Any]:
        results: list[Any] = []
        for op, args, kwargs in self._ops:
            if op == "hset":
                results.append(self._redis.hset(*args, **kwargs))
        self._ops = []
        return results


class FakeRedis:
    def __init__(self) -> None:
        self._hashes: dict[str, dict[str, bytes | str]] = {}

    def hget(self, key: str, field: str) -> bytes | str | None:
        return self._hashes.get(key, {}).get(field)

    def hset(self, key: str, *args: Any, **kwargs: Any) -> int:
        target = self._hashes.setdefault(key, {})
        mapping = kwargs.get("mapping")
        if mapping is not None:
            for field, value in mapping.items():
                target[str(field)] = cast(bytes | str, value)
            return 1
        if len(args) == 2:
            field, value = args
            target[str(field)] = cast(bytes | str, value)
            return 1
        raise ValueError("Unsupported hset call shape in FakeRedis.")

    def delete(self, *keys: str) -> int:
        deleted = 0
        for key in keys:
            if key in self._hashes:
                deleted += 1
                del self._hashes[key]
        return deleted

    def scan_iter(self, match: str) -> list[str]:
        return [key for key in self._hashes.keys() if fnmatch(key, match)]

    def pipeline(self, transaction: bool = False) -> FakePipeline:
        return FakePipeline(self)


class StubSnippetBackend(SnippetBackend):
    def _ensure_index(self, *, embedding_dim: int) -> None:
        _ = embedding_dim


def _build_backend() -> SnippetBackend:
    backend = StubSnippetBackend(
        redis=cast(Any, FakeRedis()),
        embedding_backend=cast(Any, DummyEmbeddingBackend()),
    )
    return backend


def test_bulk_upsert_rejects_duplicate_text() -> None:
    backend = _build_backend()
    backend.bulk_upsert(snippets=[SnippetUpsert(id="snippet:1", text="Same text")])

    with pytest.raises(SnippetBackendError, match="already exists"):
        backend.bulk_upsert(snippets=[SnippetUpsert(id="snippet:2", text="Same text")])


def test_soft_delete_is_default_and_archives_snippet() -> None:
    backend = _build_backend()
    backend.bulk_upsert(snippets=[SnippetUpsert(id="snippet:1", text="Keep key")])

    result = backend.delete(snippet_id="snippet:1")

    assert result.deleted == 1
    stored = backend._load_snippet_by_id("snippet:1")
    assert stored is not None
    assert stored.archived is True


def test_hard_delete_removes_snippet_key() -> None:
    backend = _build_backend()
    backend.bulk_upsert(snippets=[SnippetUpsert(id="snippet:1", text="Hard delete me")])

    result = backend.delete(snippet_id="snippet:1", hard=True)

    assert result.deleted == 1
    assert backend._load_snippet_by_id("snippet:1") is None


def test_soft_delete_allows_readding_same_text() -> None:
    backend = _build_backend()
    backend.bulk_upsert(snippets=[SnippetUpsert(id="snippet:1", text="Re-usable text")])
    backend.delete(snippet_id="snippet:1")

    second = backend.bulk_upsert(snippets=[SnippetUpsert(id="snippet:2", text="Re-usable text")])

    assert second.inserted == 1
