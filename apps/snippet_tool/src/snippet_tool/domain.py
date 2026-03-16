from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator


def utc_now() -> datetime:
    return datetime.now(UTC)


def normalize_optional_string(value: str | None) -> str | None:
    if value is None:
        return None
    trimmed = value.strip()
    return trimmed or None


def normalize_string_list(values: list[str] | None, *, dedupe_case_insensitive: bool) -> list[str]:
    if not values:
        return []
    normalized: list[str] = []
    seen: set[str] = set()
    for raw_value in values:
        trimmed = raw_value.strip()
        if not trimmed:
            continue
        dedupe_key = trimmed.casefold() if dedupe_case_insensitive else trimmed
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        normalized.append(trimmed)
    return normalized


class SnippetVariable(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    name: str = Field(..., min_length=1)
    label: str | None = None
    type: Literal["text", "multiline", "number", "date", "choice"] = "text"
    required: bool = False
    default_value: Any = Field(default=None, alias="defaultValue")
    choices: list[str] = Field(default_factory=list)

    @field_validator("name", "label", mode="before")
    @classmethod
    def _trim_optional_fields(cls, value: str | None) -> str | None:
        return normalize_optional_string(value)

    @field_validator("choices", mode="before")
    @classmethod
    def _trim_choices(cls, value: list[str] | None) -> list[str]:
        return normalize_string_list(value, dedupe_case_insensitive=False)


class StoredSnippet(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    id: str = Field(default_factory=lambda: str(uuid4()), min_length=1)
    text: str = Field(..., min_length=1)
    name: str | None = None
    groups: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    description: str | None = None
    content_type: Literal["text/plain", "text/markdown"] = Field(
        default="text/plain", alias="contentType"
    )
    tags: list[str] = Field(default_factory=list)
    archived: bool = False
    favorite: bool = False
    sort_order: int = Field(default=0, alias="sortOrder")
    created_at: datetime = Field(default_factory=utc_now, alias="createdAt")
    updated_at: datetime = Field(default_factory=utc_now, alias="updatedAt")
    variables: list[SnippetVariable] = Field(default_factory=list)
    extensions: dict[str, Any] = Field(default_factory=dict)

    @field_validator("id", mode="before")
    @classmethod
    def _normalize_id(cls, value: str | None) -> str:
        normalized = normalize_optional_string(value)
        if normalized is None:
            return str(uuid4())
        return normalized

    @field_validator("text", mode="before")
    @classmethod
    def _normalize_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("text must contain non-whitespace characters.")
        return value

    @field_validator("name", "description", mode="before")
    @classmethod
    def _normalize_optional_metadata(cls, value: str | None) -> str | None:
        return normalize_optional_string(value)

    @field_validator("groups", mode="before")
    @classmethod
    def _normalize_groups(cls, value: list[str] | None) -> list[str]:
        return normalize_string_list(value, dedupe_case_insensitive=True)

    @field_validator("aliases", "tags", mode="before")
    @classmethod
    def _normalize_aliases_and_tags(cls, value: list[str] | None) -> list[str]:
        return normalize_string_list(value, dedupe_case_insensitive=False)

    @model_validator(mode="after")
    def _normalize_temporal_fields(self) -> StoredSnippet:
        if self.updated_at < self.created_at:
            self.updated_at = self.created_at
        return self


class SnippetUpsert(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    id: str | None = Field(default=None, min_length=1)
    text: str = Field(..., min_length=1)
    name: str | None = None
    groups: list[str] | None = None
    aliases: list[str] | None = None
    description: str | None = None
    content_type: Literal["text/plain", "text/markdown"] | None = Field(
        default=None, alias="contentType"
    )
    tags: list[str] | None = None
    archived: bool | None = None
    favorite: bool | None = None
    sort_order: int | None = Field(default=None, alias="sortOrder")
    created_at: datetime | None = Field(default=None, alias="createdAt")
    updated_at: datetime | None = Field(default=None, alias="updatedAt")
    variables: list[SnippetVariable] | None = None
    extensions: dict[str, Any] | None = None

    @field_validator("id", mode="before")
    @classmethod
    def _normalize_id(cls, value: str | None) -> str | None:
        return normalize_optional_string(value)

    @field_validator("text", mode="before")
    @classmethod
    def _normalize_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("text must contain non-whitespace characters.")
        return value

    @field_validator("name", "description", mode="before")
    @classmethod
    def _normalize_optional_metadata(cls, value: str | None) -> str | None:
        return normalize_optional_string(value)

    @field_validator("groups", mode="before")
    @classmethod
    def _normalize_groups(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return normalize_string_list(value, dedupe_case_insensitive=True)

    @field_validator("aliases", "tags", mode="before")
    @classmethod
    def _normalize_aliases_and_tags(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return normalize_string_list(value, dedupe_case_insensitive=False)


class BulkUpsertResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    inserted: int = Field(..., ge=0)
    updated: int = Field(..., ge=0)
    total: int = Field(..., ge=0)
    ids: list[str] = Field(default_factory=list)


class BulkDeleteResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    deleted: int = Field(..., ge=0)
    missing: int = Field(..., ge=0)
    total: int = Field(..., ge=0)
    deleted_ids: list[str] = Field(default_factory=list)
    missing_ids: list[str] = Field(default_factory=list)


def parse_bulk_upsert_payload(payload: Any) -> list[SnippetUpsert]:
    if isinstance(payload, list):
        raw_snippets: Any = payload
    elif isinstance(payload, dict):
        raw_snippets = payload.get("snippets")
    else:
        raw_snippets = None

    if not isinstance(raw_snippets, list):
        raise ValueError("Bulk upsert payload must be a list or an object with 'snippets'.")

    snippets: list[SnippetUpsert] = []
    for index, raw_snippet in enumerate(raw_snippets):
        try:
            snippets.append(SnippetUpsert.model_validate(raw_snippet))
        except ValidationError as error:
            raise ValueError(f"Invalid snippet at index {index}: {error}") from error
    return snippets


def parse_bulk_delete_payload(payload: Any) -> list[str]:
    if isinstance(payload, list):
        raw_ids: Any = payload
    elif isinstance(payload, dict):
        raw_ids = payload.get("ids")
    else:
        raw_ids = None

    if not isinstance(raw_ids, list):
        raise ValueError("Bulk delete payload must be a list or an object with 'ids'.")

    deduped_ids: list[str] = []
    seen_ids: set[str] = set()
    for index, raw_id in enumerate(raw_ids):
        if not isinstance(raw_id, str):
            raise ValueError(f"Invalid id at index {index}: id must be a string.")
        normalized_id = normalize_optional_string(raw_id)
        if normalized_id is None:
            raise ValueError(f"Invalid id at index {index}: id must not be empty.")
        if normalized_id in seen_ids:
            continue
        seen_ids.add(normalized_id)
        deduped_ids.append(normalized_id)
    return deduped_ids


def merge_upsert_patch(
    *, patch: SnippetUpsert, existing: StoredSnippet | None, now: datetime | None = None
) -> StoredSnippet:
    effective_now = now or utc_now()
    patch_payload = patch.model_dump(
        by_alias=True,
        mode="json",
        exclude_unset=True,
        exclude_none=True,
    )
    if existing is None:
        patch_payload.setdefault("createdAt", effective_now)
        patch_payload.setdefault("updatedAt", effective_now)
        return StoredSnippet.model_validate(patch_payload)

    merged_payload = existing.model_dump(by_alias=True, mode="json")
    merged_payload.update(patch_payload)
    merged_payload["id"] = existing.id
    merged_payload["createdAt"] = patch_payload.get("createdAt", existing.created_at)
    merged_payload["updatedAt"] = patch_payload.get("updatedAt", effective_now)
    return StoredSnippet.model_validate(merged_payload)
