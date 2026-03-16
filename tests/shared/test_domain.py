from __future__ import annotations

from datetime import datetime

import pytest
from snippet_tool.domain import (
    merge_upsert_patch,
    parse_bulk_delete_payload,
    parse_bulk_upsert_payload,
)


def test_parse_bulk_upsert_payload_accepts_object_shape() -> None:
    snippets = parse_bulk_upsert_payload(
        {"snippets": [{"text": "Hello", "groups": [" Work ", "work", ""]}]}
    )
    assert len(snippets) == 1
    assert snippets[0].groups == ["Work"]


def test_parse_bulk_upsert_payload_rejects_invalid_entries() -> None:
    with pytest.raises(ValueError, match="Invalid snippet at index 0"):
        parse_bulk_upsert_payload({"snippets": [{"id": "no-text"}]})


def test_parse_bulk_delete_payload_dedupes_and_validates() -> None:
    ids = parse_bulk_delete_payload({"ids": ["snippet:1", " snippet:1 ", "snippet:2"]})
    assert ids == ["snippet:1", "snippet:2"]

    with pytest.raises(ValueError, match="id must be a string"):
        parse_bulk_delete_payload({"ids": [123]})


def test_merge_upsert_patch_preserves_created_at_on_update() -> None:
    existing = merge_upsert_patch(
        patch=parse_bulk_upsert_payload([{"id": "snippet:1", "text": "Original"}])[0],
        existing=None,
        now=datetime.fromisoformat("2026-03-15T10:00:00+00:00"),
    )

    updated = merge_upsert_patch(
        patch=parse_bulk_upsert_payload([{"id": "snippet:1", "text": "Updated"}])[0],
        existing=existing,
        now=datetime.fromisoformat("2026-03-15T12:00:00+00:00"),
    )

    assert updated.id == "snippet:1"
    assert updated.text == "Updated"
    assert updated.created_at == datetime.fromisoformat("2026-03-15T10:00:00+00:00")
    assert updated.updated_at == datetime.fromisoformat("2026-03-15T12:00:00+00:00")


def test_merge_upsert_patch_ignores_none_fields() -> None:
    created = merge_upsert_patch(
        patch=parse_bulk_upsert_payload([{"id": "snippet:1", "text": "Original"}])[0],
        existing=None,
        now=datetime.fromisoformat("2026-03-15T10:00:00+00:00"),
    )
    patch = parse_bulk_upsert_payload(
        [{"id": "snippet:1", "text": "Original", "contentType": None}]
    )[0]
    updated = merge_upsert_patch(
        patch=patch,
        existing=created,
        now=datetime.fromisoformat("2026-03-15T12:00:00+00:00"),
    )
    assert updated.content_type == "text/plain"
