from __future__ import annotations

import pytest
from redis.commands.search.field import TextField, VectorField
from redis.commands.search.index_definition import IndexDefinition
from snippet_tool.indexes import build_snippet_index_definition, build_snippet_index_fields


def test_snippet_index_uses_native_redis_field_types() -> None:
    fields = build_snippet_index_fields(embedding_dim=3)
    assert len(fields) == 4
    assert isinstance(fields[0], TextField)
    assert isinstance(fields[1], TextField)
    assert isinstance(fields[2], TextField)
    assert isinstance(fields[3], VectorField)
    assert fields[0].name == "display"
    assert fields[0].args == ["TEXT", "WEIGHT", 1.5]
    assert fields[3].name == "embedding"
    assert fields[3].args == [
        "VECTOR",
        "FLAT",
        6,
        "TYPE",
        "FLOAT32",
        "DIM",
        3,
        "DISTANCE_METRIC",
        "COSINE",
    ]


def test_snippet_index_definition_targets_hash_prefix() -> None:
    definition = build_snippet_index_definition(key_prefix="snippet:")
    assert isinstance(definition, IndexDefinition)
    assert definition.args[0:5] == ["ON", "HASH", "PREFIX", 1, "snippet:"]


def test_snippet_index_rejects_invalid_inputs() -> None:
    with pytest.raises(ValueError, match="embedding_dim"):
        build_snippet_index_fields(embedding_dim=0)
    with pytest.raises(ValueError, match="key_prefix"):
        build_snippet_index_definition(key_prefix="")
