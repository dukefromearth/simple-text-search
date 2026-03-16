from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(..., description="User-entered query", min_length=1)
    limit: int = Field(default=20, ge=1, le=100)


class SearchCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., min_length=1)
    display: str = Field(..., min_length=1)
    subtitle: str | None = None
    preview: str | None = None
    groups: list[str] | None = None
    metadata: dict[str, Any] | None = None


class SearchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidates: list[SearchCandidate] = Field(default_factory=list)


class ResolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., min_length=1)


class ResolveResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    text: str = Field(..., min_length=1)
    content_type: str | None = Field(default=None, alias="contentType")
    metadata: dict[str, Any] | None = None


class ErrorDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(..., min_length=1)
    message: str = Field(..., min_length=1)


class ErrorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    error: ErrorDetail
