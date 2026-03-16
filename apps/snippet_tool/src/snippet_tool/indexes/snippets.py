from __future__ import annotations

from redis.commands.search.field import Field, TextField, VectorField
from redis.commands.search.index_definition import IndexDefinition, IndexType

DEFAULT_SNIPPET_INDEX_NAME = "idx:snippets"
DEFAULT_SNIPPET_KEY_PREFIX = "snippet:"
DEFAULT_SNIPPET_EMBEDDING_DIM = 768


def build_snippet_index_fields(
    *, embedding_dim: int = DEFAULT_SNIPPET_EMBEDDING_DIM
) -> list[Field]:
    if embedding_dim < 1:
        raise ValueError("embedding_dim must be >= 1.")

    return [
        TextField("display", weight=1.5),
        TextField("text", weight=1.0),
        TextField("groups", weight=0.5),
        VectorField(
            "embedding",
            "FLAT",
            {"TYPE": "FLOAT32", "DIM": embedding_dim, "DISTANCE_METRIC": "COSINE"},
        ),
    ]


def build_snippet_index_definition(
    *, key_prefix: str = DEFAULT_SNIPPET_KEY_PREFIX
) -> IndexDefinition:
    if not key_prefix:
        raise ValueError("key_prefix must not be empty.")
    # GOTCHA: redis-py Search constructors are not fully typed, so strict mypy
    # treats IndexDefinition(...) as an untyped call.
    return IndexDefinition(prefix=[key_prefix], index_type=IndexType.HASH)  # type: ignore[no-untyped-call]
