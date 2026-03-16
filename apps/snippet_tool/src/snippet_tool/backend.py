from __future__ import annotations

import hashlib
import re
import struct
from collections.abc import Sequence
from typing import Any, cast

import orjson
from redis import Redis
from redis.commands.search.query import Query
from redis.exceptions import RedisError, ResponseError
from sts_contracts import ResolveResponse, SearchCandidate, SearchResponse
from sts_shared import EmbeddingBackend

from .domain import (
    BulkDeleteResult,
    BulkUpsertResult,
    SnippetUpsert,
    StoredSnippet,
    merge_upsert_patch,
    utc_now,
)
from .indexes import (
    DEFAULT_SNIPPET_EMBEDDING_DIM,
    DEFAULT_SNIPPET_INDEX_NAME,
    DEFAULT_SNIPPET_KEY_PREFIX,
    build_snippet_index_definition,
    build_snippet_index_fields,
)

TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_]+")
PREVIEW_LIMIT = 160
DISPLAY_LIMIT = 80
KNN_MULTIPLIER = 5
SUGGEST_MIN_PREFIX_CHARS = 2
PAYLOAD_FIELD = "snippet_payload"
LEGACY_PAYLOAD_FIELD = "payload"


class SnippetBackendError(RuntimeError):
    def __init__(self, *, code: str, message: str, diagnostic: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.diagnostic = diagnostic


class SnippetNotFoundError(LookupError):
    def __init__(self, snippet_id: str) -> None:
        super().__init__(f"No snippet found for id '{snippet_id}'.")
        self.snippet_id = snippet_id


class SnippetBackend:
    def __init__(
        self,
        *,
        redis: Redis,
        embedding_backend: EmbeddingBackend,
        index_name: str = DEFAULT_SNIPPET_INDEX_NAME,
        key_prefix: str = DEFAULT_SNIPPET_KEY_PREFIX,
        default_embedding_dim: int = DEFAULT_SNIPPET_EMBEDDING_DIM,
    ) -> None:
        self._redis = redis
        self._embedding_backend = embedding_backend
        self._index_name = index_name
        self._key_prefix = key_prefix
        self._default_embedding_dim = default_embedding_dim
        self._index_ready = False

    def suggest(self, *, query: str, limit: int) -> SearchResponse:
        normalized_query = query.strip()
        if not normalized_query:
            return SearchResponse(candidates=[])

        docs = self._run_bm25_suggest_query(query=normalized_query, limit=limit)

        candidates: list[SearchCandidate] = []
        for doc in docs:
            snippet = _parse_stored_snippet_from_payload(_doc_payload(doc))
            if snippet.archived:
                continue
            candidates.append(_to_search_candidate(snippet))
            if len(candidates) >= limit:
                break
        return SearchResponse(candidates=candidates)

    def search(self, *, query: str, limit: int) -> SearchResponse:
        normalized_query = query.strip()
        if not normalized_query:
            return SearchResponse(candidates=[])

        embedding = self._embed_texts([normalized_query])[0]
        self._ensure_index(embedding_dim=len(embedding))
        vector_blob = _vector_to_blob(embedding)

        docs = self._run_hybrid_query(
            query=normalized_query,
            vector_blob=vector_blob,
            limit=limit,
        )

        candidates: list[SearchCandidate] = []
        for doc in docs:
            snippet = _parse_stored_snippet_from_payload(_doc_payload(doc))
            if snippet.archived:
                continue
            candidates.append(_to_search_candidate(snippet))
            if len(candidates) >= limit:
                break
        return SearchResponse(candidates=candidates)

    def resolve(self, *, snippet_id: str) -> ResolveResponse:
        snippet = self._load_snippet_by_id(snippet_id)
        if snippet is None:
            raise SnippetNotFoundError(snippet_id)
        return ResolveResponse(
            text=snippet.text,
            contentType=snippet.content_type,
            metadata=_resolve_metadata(snippet),
        )

    def add(self, *, snippet: SnippetUpsert) -> StoredSnippet:
        if snippet.id is not None and self._load_snippet_by_id(snippet.id) is not None:
            raise SnippetBackendError(
                code="ALREADY_EXISTS",
                message=f"Snippet '{snippet.id}' already exists.",
            )

        result = self.bulk_upsert(snippets=[snippet])
        created_id = result.ids[0]
        created = self._load_snippet_by_id(created_id)
        if created is None:
            raise SnippetBackendError(
                code="DATA_INTEGRITY_ERROR",
                message="Snippet write succeeded but could not be read back.",
            )
        return created

    def delete(self, *, snippet_id: str, hard: bool = False) -> BulkDeleteResult:
        result = self.bulk_delete(ids=[snippet_id], hard=hard)
        if result.deleted == 0:
            raise SnippetNotFoundError(snippet_id)
        return result

    def bulk_upsert(self, *, snippets: list[SnippetUpsert]) -> BulkUpsertResult:
        if not snippets:
            return BulkUpsertResult(inserted=0, updated=0, total=0, ids=[])

        merged_snippets: list[StoredSnippet] = []
        existing_snippets: list[StoredSnippet | None] = []
        was_update: list[bool] = []
        for patch in snippets:
            existing = self._load_snippet_by_id(patch.id) if patch.id is not None else None
            merged = merge_upsert_patch(patch=patch, existing=existing)
            merged_snippets.append(merged)
            existing_snippets.append(existing)
            was_update.append(existing is not None)

        active_text_index = self._build_active_text_index()
        for merged, existing in zip(merged_snippets, existing_snippets, strict=True):
            if existing is not None and not existing.archived:
                existing_fingerprint = _text_fingerprint(existing.text)
                if active_text_index.get(existing_fingerprint) == existing.id:
                    del active_text_index[existing_fingerprint]

            if merged.archived:
                continue

            new_fingerprint = _text_fingerprint(merged.text)
            conflict_id = active_text_index.get(new_fingerprint)
            if conflict_id is not None and conflict_id != merged.id:
                raise SnippetBackendError(
                    code="DUPLICATE_TEXT",
                    message=f"Snippet text already exists (id '{conflict_id}').",
                )
            active_text_index[new_fingerprint] = merged.id

        embeddings = self._embed_texts([snippet.text for snippet in merged_snippets])
        self._ensure_index(embedding_dim=len(embeddings[0]))

        try:
            pipeline = self._redis.pipeline(transaction=False)
            for snippet, embedding in zip(merged_snippets, embeddings, strict=True):
                pipeline.hset(
                    self._snippet_key(snippet.id),
                    mapping=_snippet_hash(snippet, embedding),
                )
            pipeline.execute()
        except RedisError as error:
            raise SnippetBackendError(
                code="REDIS_COMMAND_ERROR",
                message="Failed to write snippets to Redis.",
                diagnostic=str(error),
            ) from error

        inserted = sum(1 for flag in was_update if not flag)
        updated = sum(1 for flag in was_update if flag)
        return BulkUpsertResult(
            inserted=inserted,
            updated=updated,
            total=len(merged_snippets),
            ids=[snippet.id for snippet in merged_snippets],
        )

    def bulk_delete(self, *, ids: list[str], hard: bool = False) -> BulkDeleteResult:
        deduped_ids = _dedupe_ids(ids)
        if not deduped_ids:
            return BulkDeleteResult(
                deleted=0,
                missing=0,
                total=0,
                deleted_ids=[],
                missing_ids=[],
            )

        deleted_ids: list[str] = []
        missing_ids: list[str] = []
        existing_by_id: dict[str, StoredSnippet] = {}
        for snippet_id in deduped_ids:
            snippet = self._load_snippet_by_id(snippet_id)
            if snippet is not None:
                deleted_ids.append(snippet_id)
                existing_by_id[snippet_id] = snippet
            else:
                missing_ids.append(snippet_id)

        if deleted_ids:
            if hard:
                keys_to_delete = [self._snippet_key(snippet_id) for snippet_id in deleted_ids]
                try:
                    self._redis.delete(*keys_to_delete)
                except RedisError as error:
                    raise SnippetBackendError(
                        code="REDIS_COMMAND_ERROR",
                        message="Failed to hard-delete snippets from Redis.",
                        diagnostic=str(error),
                    ) from error
            else:
                deleted_at = utc_now()
                try:
                    pipeline = self._redis.pipeline(transaction=False)
                    for snippet_id in deleted_ids:
                        existing = existing_by_id[snippet_id]
                        if existing.archived:
                            continue
                        updated_payload = existing.model_dump(by_alias=True, mode="json")
                        updated_payload["archived"] = True
                        updated_payload["updatedAt"] = deleted_at
                        payload_json = orjson.dumps(updated_payload).decode("utf-8")
                        pipeline.hset(self._snippet_key(snippet_id), PAYLOAD_FIELD, payload_json)
                    pipeline.execute()
                except RedisError as error:
                    raise SnippetBackendError(
                        code="REDIS_COMMAND_ERROR",
                        message="Failed to soft-delete snippets in Redis.",
                        diagnostic=str(error),
                    ) from error

        return BulkDeleteResult(
            deleted=len(deleted_ids),
            missing=len(missing_ids),
            total=len(deduped_ids),
            deleted_ids=deleted_ids,
            missing_ids=missing_ids,
        )

    def _build_active_text_index(self) -> dict[str, str]:
        active: dict[str, str] = {}
        pattern = f"{self._key_prefix}*"
        try:
            for raw_key in self._redis.scan_iter(match=pattern):
                key = _to_text(cast(bytes | str, raw_key))
                raw_payload = self._redis.hget(key, PAYLOAD_FIELD)
                if raw_payload is None:
                    raw_payload = self._redis.hget(key, LEGACY_PAYLOAD_FIELD)
                payload = cast(bytes | str | None, raw_payload)
                if payload is None:
                    continue

                snippet = _parse_stored_snippet_from_payload(payload)
                if snippet.archived:
                    continue
                fingerprint = _text_fingerprint(snippet.text)
                active.setdefault(fingerprint, snippet.id)
        except RedisError as error:
            raise SnippetBackendError(
                code="REDIS_COMMAND_ERROR",
                message="Failed to scan snippets for duplicate text checks.",
                diagnostic=str(error),
            ) from error
        return active

    def _load_snippet_by_id(self, snippet_id: str | None) -> StoredSnippet | None:
        if snippet_id is None:
            return None
        try:
            key = self._snippet_key(snippet_id)
            raw_payload = self._redis.hget(key, PAYLOAD_FIELD)
            if raw_payload is None:
                raw_payload = self._redis.hget(key, LEGACY_PAYLOAD_FIELD)
        except RedisError as error:
            raise SnippetBackendError(
                code="REDIS_COMMAND_ERROR",
                message="Failed to load snippet from Redis.",
                diagnostic=str(error),
            ) from error
        payload = cast(bytes | str | None, raw_payload)
        if payload is None:
            return None
        return _parse_stored_snippet_from_payload(payload)

    def _run_hybrid_query(self, *, query: str, vector_blob: bytes, limit: int) -> list[Any]:
        knn_count = max(limit * KNN_MULTIPLIER, limit)
        hybrid_query = _build_hybrid_query(query=query, knn_count=knn_count)

        try:
            # GOTCHA: redis-py Search API is only partially typed, so strict mypy
            # treats Query(...) chaining and ft(...).search(...) calls as untyped.
            search_query = (
                Query(hybrid_query)
                .return_fields(PAYLOAD_FIELD)
                .sort_by("__vector_score")
                .paging(0, knn_count)
                .dialect(2)
            )
            search_result = self._redis.ft(self._index_name).search(
                search_query,
                query_params={"vector": vector_blob},
            )
        except RedisError as error:
            raise SnippetBackendError(
                code="REDIS_SEARCH_ERROR",
                message="Redis hybrid search failed.",
                diagnostic=str(error),
            ) from error

        docs: list[Any] = list(search_result.docs)
        if docs:
            return docs

        try:
            fallback_query = (
                Query(f"*=>[KNN {knn_count} @embedding $vector AS __vector_score]")
                .return_fields(PAYLOAD_FIELD)
                .sort_by("__vector_score")
                .paging(0, knn_count)
                .dialect(2)
            )
            fallback_result = self._redis.ft(self._index_name).search(
                fallback_query,
                query_params={"vector": vector_blob},
            )
            return list(fallback_result.docs)
        except RedisError as error:
            raise SnippetBackendError(
                code="REDIS_SEARCH_ERROR",
                message="Redis vector fallback search failed.",
                diagnostic=str(error),
            ) from error

    def _run_bm25_suggest_query(self, *, query: str, limit: int) -> list[Any]:
        suggest_query = _build_bm25_suggest_query(query)
        if suggest_query is None:
            return []

        try:
            search_query = (
                Query(suggest_query)
                .scorer("BM25")
                .return_fields(PAYLOAD_FIELD)
                .paging(0, limit)
                .dialect(2)
            )
            search_result = self._redis.ft(self._index_name).search(search_query)
            return list(search_result.docs)
        except ResponseError as error:
            error_message = str(error)
            if (
                "Unknown Index name" in error_message
                or "no such index" in error_message.casefold()
            ):
                # GOTCHA: suggest can be called before any snippet has been upserted.
                # In that case the index may not exist yet, and empty results are correct.
                return []
            raise SnippetBackendError(
                code="REDIS_SEARCH_ERROR",
                message="Redis BM25 suggest search failed.",
                diagnostic=str(error),
            ) from error
        except RedisError as error:
            raise SnippetBackendError(
                code="REDIS_SEARCH_ERROR",
                message="Redis BM25 suggest search failed.",
                diagnostic=str(error),
            ) from error

    def _ensure_index(self, *, embedding_dim: int) -> None:
        if self._index_ready:
            return
        try:
            self._redis.ft(self._index_name).info()  # type: ignore[no-untyped-call]
            self._index_ready = True
            return
        except ResponseError as error:
            error_message = str(error)
            if (
                "Unknown Index name" not in error_message
                and "no such index" not in error_message.casefold()
            ):
                raise SnippetBackendError(
                    code="REDIS_INDEX_ERROR",
                    message="Failed checking Redis index.",
                    diagnostic=str(error),
                ) from error
        except RedisError as error:
            raise SnippetBackendError(
                code="REDIS_UNAVAILABLE",
                message="Redis is unavailable.",
                diagnostic=str(error),
            ) from error

        try:
            self._redis.ft(self._index_name).create_index(
                build_snippet_index_fields(embedding_dim=embedding_dim),
                definition=build_snippet_index_definition(key_prefix=self._key_prefix),
            )
            self._index_ready = True
            return
        except ResponseError as error:
            if "Index already exists" in str(error):
                self._index_ready = True
                return
            raise SnippetBackendError(
                code="REDIS_INDEX_ERROR",
                message="Failed creating Redis index.",
                diagnostic=str(error),
            ) from error
        except RedisError as error:
            raise SnippetBackendError(
                code="REDIS_UNAVAILABLE",
                message="Redis is unavailable.",
                diagnostic=str(error),
            ) from error

    def _embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        try:
            embeddings = self._embedding_backend.embed(texts)
        except Exception as error:
            raise SnippetBackendError(
                code="EMBEDDING_UNAVAILABLE",
                message="Embedding backend is unavailable.",
                diagnostic=str(error),
            ) from error
        if len(embeddings) != len(texts):
            raise SnippetBackendError(
                code="EMBEDDING_ERROR",
                message="Embedding backend returned an unexpected response shape.",
            )
        return embeddings

    def _snippet_key(self, snippet_id: str) -> str:
        return f"{self._key_prefix}{snippet_id}"


def _parse_stored_snippet_from_payload(payload: bytes | str) -> StoredSnippet:
    try:
        raw_payload = orjson.loads(_to_text(payload))
        return StoredSnippet.model_validate(raw_payload)
    except Exception as error:
        raise SnippetBackendError(
            code="DATA_INTEGRITY_ERROR",
            message="Stored snippet payload is invalid.",
            diagnostic=str(error),
        ) from error


def _doc_payload(document: Any) -> bytes | str:
    payload = getattr(document, PAYLOAD_FIELD, None)
    if payload is None:
        payload = getattr(document, LEGACY_PAYLOAD_FIELD, None)
    if payload is None or not isinstance(payload, (bytes, str)):
        raise SnippetBackendError(
            code="DATA_INTEGRITY_ERROR",
            message="Redis search result is missing payload field.",
        )
    return cast(bytes | str, payload)


def _snippet_hash(snippet: StoredSnippet, embedding: Sequence[float]) -> dict[str, bytes | str]:
    payload = orjson.dumps(snippet.model_dump(by_alias=True, mode="json")).decode("utf-8")
    return {
        "display": _display_text(snippet),
        "text": snippet.text,
        "groups": " ".join(snippet.groups),
        PAYLOAD_FIELD: payload,
        "embedding": _vector_to_blob(embedding),
    }


def _vector_to_blob(vector: Sequence[float]) -> bytes:
    return struct.pack(f"<{len(vector)}f", *vector)


def _text_fingerprint(text: str) -> str:
    normalized_text = text.replace("\r\n", "\n").strip()
    return hashlib.sha256(normalized_text.encode("utf-8")).hexdigest()


def _display_text(snippet: StoredSnippet) -> str:
    if snippet.name:
        return snippet.name
    first_line = snippet.text.strip().splitlines()[0] if snippet.text.strip() else snippet.text
    condensed = " ".join(first_line.split())
    return _truncate(condensed, DISPLAY_LIMIT)


def _build_hybrid_query(*, query: str, knn_count: int) -> str:
    tokens = TOKEN_PATTERN.findall(query)
    if not tokens:
        return f"*=>[KNN {knn_count} @embedding $vector AS __vector_score]"
    lexical_query = " ".join(tokens)
    return f"({lexical_query})=>[KNN {knn_count} @embedding $vector AS __vector_score]"


def _build_bm25_suggest_query(query: str) -> str | None:
    tokens = TOKEN_PATTERN.findall(query)
    if not tokens:
        return None

    trailing_char = query[-1]
    trailing_is_token = trailing_char.isalnum() or trailing_char == "_"
    parts: list[str] = []
    for index, token in enumerate(tokens):
        is_last_token = index == len(tokens) - 1
        if (
            is_last_token
            and trailing_is_token
            and len(token) >= SUGGEST_MIN_PREFIX_CHARS
        ):
            parts.append(f"{token}*")
            continue
        parts.append(token)
    return " ".join(parts)


def _to_search_candidate(snippet: StoredSnippet) -> SearchCandidate:
    subtitle = snippet.description or (", ".join(snippet.groups) if snippet.groups else None)
    metadata: dict[str, Any] = {
        "contentType": snippet.content_type,
        "favorite": snippet.favorite,
    }
    if snippet.tags:
        metadata["tags"] = snippet.tags

    return SearchCandidate(
        id=snippet.id,
        display=_display_text(snippet),
        subtitle=subtitle,
        preview=_preview_text(snippet.text),
        groups=snippet.groups or None,
        metadata=metadata,
    )


def _resolve_metadata(snippet: StoredSnippet) -> dict[str, Any] | None:
    metadata: dict[str, Any] = {}
    if snippet.name is not None:
        metadata["name"] = snippet.name
    if snippet.groups:
        metadata["groups"] = snippet.groups
    if snippet.tags:
        metadata["tags"] = snippet.tags
    return metadata or None


def _preview_text(text: str) -> str:
    return _truncate(" ".join(text.split()), PREVIEW_LIMIT)


def _truncate(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    return f"{value[: limit - 3]}..."


def _to_text(value: bytes | str) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8")
    return value


def _dedupe_ids(ids: Sequence[str]) -> list[str]:
    deduped: list[str] = []
    seen: set[str] = set()
    for raw_id in ids:
        snippet_id = raw_id.strip()
        if not snippet_id or snippet_id in seen:
            continue
        seen.add(snippet_id)
        deduped.append(snippet_id)
    return deduped
