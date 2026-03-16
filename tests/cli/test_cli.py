from __future__ import annotations

import json
from typing import Any

import pytest
from snippet_tool.backend import SnippetBackendError, SnippetNotFoundError
from snippet_tool.domain import BulkDeleteResult, BulkUpsertResult, SnippetUpsert, StoredSnippet
from sts_contracts import ResolveResponse, SearchCandidate, SearchResponse
from typer.testing import CliRunner

from snippet_tool import cli as cli_module

runner = CliRunner()


class FakeBackend:
    def __init__(self) -> None:
        self.search_result = SearchResponse(candidates=[])
        self.resolve_result = ResolveResponse(text="ok")
        self.add_result = StoredSnippet.model_validate(
            {
                "id": "snippet:new",
                "text": "New",
                "name": "New",
            }
        )
        self.bulk_upsert_result = BulkUpsertResult(inserted=0, updated=0, total=0, ids=[])
        self.bulk_delete_result = BulkDeleteResult(
            deleted=0,
            missing=0,
            total=0,
            deleted_ids=[],
            missing_ids=[],
        )

        self.search_error: Exception | None = None
        self.resolve_error: Exception | None = None
        self.add_error: Exception | None = None
        self.delete_error: Exception | None = None
        self.bulk_upsert_error: Exception | None = None
        self.bulk_delete_error: Exception | None = None

        self.last_search: tuple[str, int] | None = None
        self.last_resolve_id: str | None = None
        self.last_add: SnippetUpsert | None = None
        self.last_delete_one: str | None = None
        self.last_delete_one_hard: bool | None = None
        self.last_upsert: list[SnippetUpsert] | None = None
        self.last_delete: list[str] | None = None
        self.last_delete_hard: bool | None = None

    def search(self, *, query: str, limit: int) -> SearchResponse:
        self.last_search = (query, limit)
        if self.search_error is not None:
            raise self.search_error
        return self.search_result

    def resolve(self, *, snippet_id: str) -> ResolveResponse:
        self.last_resolve_id = snippet_id
        if self.resolve_error is not None:
            raise self.resolve_error
        return self.resolve_result

    def add(self, *, snippet: SnippetUpsert) -> Any:
        self.last_add = snippet
        if self.add_error is not None:
            raise self.add_error
        return self.add_result

    def delete(self, *, snippet_id: str, hard: bool = False) -> BulkDeleteResult:
        self.last_delete_one = snippet_id
        self.last_delete_one_hard = hard
        if self.delete_error is not None:
            raise self.delete_error
        return self.bulk_delete_result

    def bulk_upsert(self, *, snippets: list[SnippetUpsert]) -> BulkUpsertResult:
        self.last_upsert = snippets
        if self.bulk_upsert_error is not None:
            raise self.bulk_upsert_error
        return self.bulk_upsert_result

    def bulk_delete(self, *, ids: list[str], hard: bool = False) -> BulkDeleteResult:
        self.last_delete = ids
        self.last_delete_hard = hard
        if self.bulk_delete_error is not None:
            raise self.bulk_delete_error
        return self.bulk_delete_result


@pytest.fixture
def fake_backend(monkeypatch: pytest.MonkeyPatch) -> FakeBackend:
    backend = FakeBackend()
    monkeypatch.setattr(cli_module, "_backend", lambda: backend)
    return backend


def test_search_returns_ranked_candidates(fake_backend: FakeBackend) -> None:
    fake_backend.search_result = SearchResponse(
        candidates=[SearchCandidate(id="snippet:1", display="Follow Up")]
    )
    result = runner.invoke(cli_module.app, ["search", "follow", "--limit", "5"])
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["candidates"][0]["id"] == "snippet:1"
    assert fake_backend.last_search == ("follow", 5)


def test_resolve_not_found_returns_contract_error(fake_backend: FakeBackend) -> None:
    fake_backend.resolve_error = SnippetNotFoundError("missing")
    result = runner.invoke(cli_module.app, ["resolve", "missing"])
    assert result.exit_code == 2
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "NOT_FOUND"


def test_add_creates_snippet(fake_backend: FakeBackend) -> None:
    result = runner.invoke(
        cli_module.app,
        ["add", "-"],
        input='{"text":"Hello there","name":"Greeting","groups":["work","inbox"]}',
    )
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["id"] == "snippet:new"
    assert fake_backend.last_add is not None
    assert fake_backend.last_add.name == "Greeting"
    assert fake_backend.last_add.groups == ["work", "inbox"]


def test_delete_not_found_returns_contract_error(fake_backend: FakeBackend) -> None:
    fake_backend.delete_error = SnippetNotFoundError("missing")
    result = runner.invoke(cli_module.app, ["delete", "missing"])
    assert result.exit_code == 2
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "NOT_FOUND"


def test_delete_success_returns_deleted_flag(fake_backend: FakeBackend) -> None:
    fake_backend.bulk_delete_result = BulkDeleteResult(
        deleted=1,
        missing=0,
        total=1,
        deleted_ids=["snippet:1"],
        missing_ids=[],
    )
    result = runner.invoke(cli_module.app, ["delete", "snippet:1"])
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload == {
        "deleted": 1,
        "missing": 0,
        "total": 1,
        "deleted_ids": ["snippet:1"],
        "missing_ids": [],
    }
    assert fake_backend.last_delete_one == "snippet:1"


def test_delete_hard_flag_is_forwarded(fake_backend: FakeBackend) -> None:
    result = runner.invoke(cli_module.app, ["delete", "snippet:1", "--hard"])
    assert result.exit_code == 0
    assert fake_backend.last_delete_one == "snippet:1"
    assert fake_backend.last_delete_one_hard is True


def test_backend_error_maps_to_stable_error_shape(fake_backend: FakeBackend) -> None:
    fake_backend.search_error = SnippetBackendError(
        code="REDIS_UNAVAILABLE",
        message="Redis is unavailable.",
    )
    result = runner.invoke(cli_module.app, ["search", "hello"])
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload == {
        "error": {
            "code": "REDIS_UNAVAILABLE",
            "message": "Redis is unavailable.",
        }
    }


def test_add_conflict_returns_stable_error_shape(fake_backend: FakeBackend) -> None:
    fake_backend.add_error = SnippetBackendError(
        code="ALREADY_EXISTS",
        message="Snippet 'snippet:1' already exists.",
    )
    result = runner.invoke(
        cli_module.app,
        ["add", "-"],
        input='{"id":"snippet:1","text":"Hello"}',
    )
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "ALREADY_EXISTS"


def test_bulk_upsert_parses_and_forwards_payload(fake_backend: FakeBackend) -> None:
    fake_backend.bulk_upsert_result = BulkUpsertResult(
        inserted=1,
        updated=1,
        total=2,
        ids=["snippet:new", "snippet:existing"],
    )

    request_payload = (
        '{"snippets":[{"text":"  Hello  ","groups":[" Work ","work",""]},'
        '{"id":"snippet:existing","text":"Updated"}]}'
    )
    result = runner.invoke(
        cli_module.app,
        ["bulk-upsert", "-"],
        input=request_payload,
    )
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["inserted"] == 1
    assert fake_backend.last_upsert is not None
    assert fake_backend.last_upsert[0].groups == ["Work"]
    assert fake_backend.last_upsert[1].id == "snippet:existing"


def test_bulk_delete_parses_and_forwards_payload(fake_backend: FakeBackend) -> None:
    fake_backend.bulk_delete_result = BulkDeleteResult(
        deleted=1,
        missing=1,
        total=2,
        deleted_ids=["snippet:1"],
        missing_ids=["snippet:missing"],
    )
    result = runner.invoke(
        cli_module.app,
        ["bulk-delete", "-"],
        input='{"ids":["snippet:1","snippet:missing","snippet:1"]}',
    )
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["deleted"] == 1
    assert fake_backend.last_delete == ["snippet:1", "snippet:missing"]


def test_bulk_delete_hard_flag_is_forwarded(fake_backend: FakeBackend) -> None:
    result = runner.invoke(
        cli_module.app,
        ["bulk-delete", "-", "--hard"],
        input='{"ids":["snippet:1"]}',
    )
    assert result.exit_code == 0
    assert fake_backend.last_delete == ["snippet:1"]
    assert fake_backend.last_delete_hard is True


def test_bulk_delete_rejects_invalid_payload(fake_backend: FakeBackend) -> None:
    result = runner.invoke(
        cli_module.app,
        ["bulk-delete", "-"],
        input='{"ids":[123]}',
    )
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "INVALID_REQUEST"
    assert fake_backend.last_delete is None


def test_cli_exposes_full_operation_surface() -> None:
    result = runner.invoke(cli_module.app, ["--help"])
    assert result.exit_code == 0
    assert "search" in result.stdout
    assert "resolve" in result.stdout
    assert "add" in result.stdout
    assert "delete" in result.stdout
    assert "bulk-upsert" in result.stdout
    assert "bulk-delete" in result.stdout
