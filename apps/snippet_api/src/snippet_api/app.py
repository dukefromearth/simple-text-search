from __future__ import annotations

from functools import lru_cache

from fastapi import FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from redis import Redis
from snippet_tool.backend import SnippetBackend, SnippetBackendError, SnippetNotFoundError
from snippet_tool.domain import BulkDeleteResult, BulkUpsertResult, SnippetUpsert, StoredSnippet
from sts_contracts import (
    ErrorDetail,
    ErrorResponse,
    ResolveRequest,
    ResolveResponse,
    SearchRequest,
    SearchResponse,
)
from sts_shared import ModelRunnerEmbeddingClient, Settings

API_COMPATIBILITY_MARKER = "snippet-api/v1"


class DeleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., min_length=1)
    hard: bool = False


class BulkUpsertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snippets: list[SnippetUpsert]


class BulkDeleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ids: list[str]
    hard: bool = False


class CompatibilityMarkerResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    service: str
    version: str
    compatibility: str


app = FastAPI(
    title="Snippet API",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@lru_cache(maxsize=1)
def get_backend() -> SnippetBackend:
    settings = Settings()
    redis_client = Redis.from_url(settings.redis_url)
    embedding_client = ModelRunnerEmbeddingClient(
        base_url=settings.model_runner_base_url,
        model=settings.embedding_model,
    )
    return SnippetBackend(redis=redis_client, embedding_backend=embedding_client)


def _error_response(*, code: str, message: str, status_code: int) -> JSONResponse:
    payload = ErrorResponse(error=ErrorDetail(code=code, message=message)).model_dump(by_alias=True)
    return JSONResponse(status_code=status_code, content=payload)


@app.get("/health")
def health() -> dict[str, bool]:
    return {"ok": True}


@app.get("/compat", response_model=CompatibilityMarkerResponse)
def compatibility_marker() -> CompatibilityMarkerResponse:
    return CompatibilityMarkerResponse(
        service="snippet-api",
        version=app.version,
        compatibility=API_COMPATIBILITY_MARKER,
    )


@app.post("/search", response_model=SearchResponse)
def search(request: SearchRequest) -> SearchResponse | JSONResponse:
    try:
        return get_backend().search(query=request.query, limit=request.limit)
    except SnippetBackendError as error:
        return _error_response(
            code=error.code,
            message=error.message,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )


@app.post("/suggest", response_model=SearchResponse)
def suggest(request: SearchRequest) -> SearchResponse | JSONResponse:
    try:
        return get_backend().suggest(query=request.query, limit=request.limit)
    except SnippetBackendError as error:
        return _error_response(
            code=error.code,
            message=error.message,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )


@app.post("/resolve", response_model=ResolveResponse)
def resolve(request: ResolveRequest) -> ResolveResponse | JSONResponse:
    try:
        return get_backend().resolve(snippet_id=request.id)
    except SnippetNotFoundError:
        return _error_response(
            code="NOT_FOUND",
            message=f"No snippet found for id '{request.id}'.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    except SnippetBackendError as error:
        return _error_response(
            code=error.code,
            message=error.message,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )


@app.post("/add", response_model=StoredSnippet)
def add(snippet: SnippetUpsert) -> StoredSnippet | JSONResponse:
    try:
        return get_backend().add(snippet=snippet)
    except SnippetBackendError as error:
        if error.code in {"ALREADY_EXISTS", "DUPLICATE_TEXT"}:
            return _error_response(
                code=error.code,
                message=error.message,
                status_code=status.HTTP_409_CONFLICT,
            )
        return _error_response(
            code=error.code,
            message=error.message,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )


@app.post("/delete", response_model=BulkDeleteResult)
def delete(request: DeleteRequest) -> BulkDeleteResult | JSONResponse:
    try:
        return get_backend().delete(snippet_id=request.id, hard=request.hard)
    except SnippetNotFoundError:
        return _error_response(
            code="NOT_FOUND",
            message=f"No snippet found for id '{request.id}'.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    except SnippetBackendError as error:
        return _error_response(
            code=error.code,
            message=error.message,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )


@app.post("/bulk-upsert", response_model=BulkUpsertResult)
def bulk_upsert(request: BulkUpsertRequest) -> BulkUpsertResult | JSONResponse:
    try:
        return get_backend().bulk_upsert(snippets=request.snippets)
    except SnippetBackendError as error:
        if error.code == "DUPLICATE_TEXT":
            return _error_response(
                code=error.code,
                message=error.message,
                status_code=status.HTTP_409_CONFLICT,
            )
        return _error_response(
            code=error.code,
            message=error.message,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )


@app.post("/bulk-delete", response_model=BulkDeleteResult)
def bulk_delete(request: BulkDeleteRequest) -> BulkDeleteResult | JSONResponse:
    try:
        return get_backend().bulk_delete(ids=request.ids, hard=request.hard)
    except SnippetBackendError as error:
        return _error_response(
            code=error.code,
            message=error.message,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
