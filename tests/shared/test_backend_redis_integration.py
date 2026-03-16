from __future__ import annotations

import os
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from uuid import uuid4

import pytest
from redis import Redis
from redis.exceptions import RedisError, ResponseError
from snippet_tool.backend import SnippetBackend
from snippet_tool.domain import SnippetUpsert

DEFAULT_TEST_REDIS_URL = "redis://127.0.0.1:6380/0"


def _redis_execute(client: Redis, *args: str) -> object:
    # GOTCHA: redis-py keeps execute_command untyped, so strict mypy needs a typed shim.
    return client.execute_command(*args)  # type: ignore[no-untyped-call]


class StubEmbeddingBackend:
    def __init__(self, vectors: dict[str, list[float]]) -> None:
        self._vectors = vectors

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        embeddings: list[list[float]] = []
        for text in texts:
            vector = self._vectors.get(text)
            if vector is None:
                raise AssertionError(f"Missing test embedding for '{text}'.")
            embeddings.append(vector)
        return embeddings


@dataclass
class RedisBackendHarness:
    backend: SnippetBackend
    vectors: dict[str, list[float]]


@pytest.fixture
def redis_client() -> Iterator[Redis]:
    redis_url = os.getenv("STS_TEST_REDIS_URL", DEFAULT_TEST_REDIS_URL)
    client = Redis.from_url(redis_url)
    try:
        client.ping()
    except RedisError as error:
        pytest.skip(f"Real Redis integration test skipped: {error}")

    try:
        _redis_execute(client, "FT._LIST")
    except ResponseError as error:
        pytest.skip(f"Real Redis integration test skipped (search index unavailable): {error}")

    yield client


@pytest.fixture
def redis_backend(redis_client: Redis) -> Iterator[RedisBackendHarness]:
    token = uuid4().hex
    index_name = f"idx:itest:{token}"
    key_prefix = f"itest:{token}:"
    vectors: dict[str, list[float]] = {}

    backend = SnippetBackend(
        redis=redis_client,
        embedding_backend=StubEmbeddingBackend(vectors),
        index_name=index_name,
        key_prefix=key_prefix,
    )

    yield RedisBackendHarness(backend=backend, vectors=vectors)

    keys = list(redis_client.scan_iter(match=f"{key_prefix}*"))
    if keys:
        redis_client.delete(*keys)

    try:
        _redis_execute(redis_client, "FT.DROPINDEX", index_name, "DD")
    except ResponseError as error:
        error_message = str(error).casefold()
        if "unknown index name" not in error_message and "no such index" not in error_message:
            raise


def test_suggest_orders_best_first_with_mixed_dataset(redis_backend: RedisBackendHarness) -> None:
    backend = redis_backend.backend
    vectors = redis_backend.vectors
    vectors.update(
        {
            "alpha alpha alpha best": [1.0, 0.0, 0.0],
            "alpha second": [0.8, 0.2, 0.0],
            "alpha archived": [1.0, 0.0, 0.0],
            "beta unrelated": [0.0, 1.0, 0.0],
        }
    )

    backend.bulk_upsert(
        snippets=[
            SnippetUpsert(id="snippet:best", text="alpha alpha alpha best", name="alpha best"),
            SnippetUpsert(id="snippet:second", text="alpha second", name="alpha second"),
            SnippetUpsert(id="snippet:archived", text="alpha archived", archived=True),
            SnippetUpsert(id="snippet:beta", text="beta unrelated"),
        ]
    )

    response = backend.suggest(query="alpha", limit=5)

    assert [candidate.id for candidate in response.candidates] == [
        "snippet:best",
        "snippet:second",
    ]


def test_search_orders_best_first_with_mixed_dataset(redis_backend: RedisBackendHarness) -> None:
    backend = redis_backend.backend
    vectors = redis_backend.vectors
    vectors.update(
        {
            "alpha alpha alpha best": [1.0, 0.0, 0.0],
            "alpha second": [0.8, 0.2, 0.0],
            "alpha archived": [1.0, 0.0, 0.0],
            "beta unrelated": [0.0, 1.0, 0.0],
            "alpha": [1.0, 0.0, 0.0],
        }
    )

    backend.bulk_upsert(
        snippets=[
            SnippetUpsert(id="snippet:best", text="alpha alpha alpha best", name="alpha best"),
            SnippetUpsert(id="snippet:second", text="alpha second", name="alpha second"),
            SnippetUpsert(id="snippet:archived", text="alpha archived", archived=True),
            SnippetUpsert(id="snippet:beta", text="beta unrelated"),
        ]
    )

    response = backend.search(query="alpha", limit=2)

    assert [candidate.id for candidate in response.candidates] == [
        "snippet:best",
        "snippet:second",
    ]
