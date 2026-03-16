from __future__ import annotations

from sts_contracts import (
    ErrorResponse,
    ResolveResponse,
    SearchCandidate,
    SearchRequest,
    SearchResponse,
)


def test_search_request_defaults() -> None:
    request = SearchRequest(query="hello")
    assert request.limit == 20


def test_search_response_requires_id_and_display() -> None:
    response = SearchResponse(candidates=[SearchCandidate(id="abc", display="Hello")])
    assert response.candidates[0].id == "abc"


def test_resolve_response_serializes_content_type_alias() -> None:
    response = ResolveResponse(text="value", contentType="text/plain")
    dumped = response.model_dump(by_alias=True)
    assert dumped["contentType"] == "text/plain"


def test_error_response_shape_is_stable() -> None:
    payload = ErrorResponse.model_validate(
        {"error": {"code": "NOT_FOUND", "message": "No snippet found."}}
    )
    assert payload.error.code == "NOT_FOUND"
