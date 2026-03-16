from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import orjson
import typer
from redis import Redis
from sts_contracts import (
    ErrorDetail,
    ErrorResponse,
    ResolveRequest,
    SearchRequest,
)
from sts_shared import ModelRunnerEmbeddingClient, Settings

from .backend import SnippetBackend, SnippetBackendError, SnippetNotFoundError
from .domain import (
    BulkDeleteResult,
    BulkUpsertResult,
    SnippetUpsert,
    parse_bulk_delete_payload,
    parse_bulk_upsert_payload,
)

app = typer.Typer(no_args_is_help=True, add_completion=False)


def _emit(payload: Any) -> None:
    if hasattr(payload, "model_dump"):
        body = payload.model_dump(by_alias=True)
    else:
        body = payload
    sys.stdout.buffer.write(orjson.dumps(body))
    sys.stdout.buffer.write(b"\n")


def _exit_error(code: str, message: str, exit_code: int = 1) -> None:
    _emit(ErrorResponse(error=ErrorDetail(code=code, message=message)))
    raise typer.Exit(code=exit_code)


def _emit_diagnostic(message: str) -> None:
    sys.stderr.write(message)
    sys.stderr.write("\n")


def _backend() -> SnippetBackend:
    settings = Settings()
    redis_client = Redis.from_url(settings.redis_url)
    embedding_client = ModelRunnerEmbeddingClient(
        base_url=settings.model_runner_base_url,
        model=settings.embedding_model,
    )
    return SnippetBackend(redis=redis_client, embedding_backend=embedding_client)


def _read_input_payload(source: str) -> bytes:
    if source == "-":
        return sys.stdin.buffer.read()
    path = Path(source).expanduser()
    return path.read_bytes()


def _parse_json_payload(
    *, source: str, operation: str, empty_message: str, invalid_message: str
) -> Any:
    try:
        raw_payload = _read_input_payload(source)
    except OSError as error:
        _emit_diagnostic(str(error))
        _exit_error(code="INPUT_READ_ERROR", message=f"Unable to read {operation} payload.")

    if not raw_payload.strip():
        _exit_error(code="INVALID_REQUEST", message=empty_message)

    try:
        return orjson.loads(raw_payload)
    except orjson.JSONDecodeError as error:
        _emit_diagnostic(str(error))
        _exit_error(code="INVALID_REQUEST", message=invalid_message)


@app.command("search")
def search(query: str, limit: int = typer.Option(20, min=1, max=100)) -> None:
    request = SearchRequest(query=query, limit=limit)
    try:
        response = _backend().search(query=request.query, limit=request.limit)
    except SnippetBackendError as error:
        if error.diagnostic:
            _emit_diagnostic(error.diagnostic)
        _exit_error(code=error.code, message=error.message)
    except Exception as error:  # pragma: no cover
        _emit_diagnostic(str(error))
        _exit_error(code="INTERNAL_ERROR", message="Unexpected backend failure.")
    _emit(response)


@app.command("resolve")
def resolve(id: str) -> None:
    request = ResolveRequest(id=id)
    try:
        response = _backend().resolve(snippet_id=request.id)
    except SnippetNotFoundError:
        _exit_error(
            code="NOT_FOUND",
            message=f"No snippet found for id '{request.id}'.",
            exit_code=2,
        )
    except SnippetBackendError as error:
        if error.diagnostic:
            _emit_diagnostic(error.diagnostic)
        _exit_error(code=error.code, message=error.message)
    except Exception as error:  # pragma: no cover
        _emit_diagnostic(str(error))
        _exit_error(code="INTERNAL_ERROR", message="Unexpected backend failure.")
    _emit(response)


@app.command("add")
def add(
    source: str = typer.Argument(
        "-", help="JSON payload source for a snippet upsert. Use '-' to read from stdin."
    )
) -> None:
    decoded_payload = _parse_json_payload(
        source=source,
        operation="add",
        empty_message="Add payload is empty.",
        invalid_message="Add payload is not valid JSON.",
    )

    try:
        snippet = SnippetUpsert.model_validate(decoded_payload)
    except ValueError as error:
        _emit_diagnostic(str(error))
        _exit_error(code="INVALID_REQUEST", message="Add payload is invalid.")

    try:
        created = _backend().add(snippet=snippet)
    except SnippetBackendError as error:
        if error.diagnostic:
            _emit_diagnostic(error.diagnostic)
        _exit_error(code=error.code, message=error.message)
    except Exception as error:  # pragma: no cover
        _emit_diagnostic(str(error))
        _exit_error(code="INTERNAL_ERROR", message="Unexpected backend failure.")
    _emit(created)


@app.command("delete")
def delete(id: str, hard: bool = typer.Option(False, "--hard")) -> None:
    request = ResolveRequest(id=id)
    try:
        response = _backend().delete(snippet_id=request.id, hard=hard)
    except SnippetNotFoundError:
        _exit_error(
            code="NOT_FOUND",
            message=f"No snippet found for id '{request.id}'.",
            exit_code=2,
        )
    except SnippetBackendError as error:
        if error.diagnostic:
            _emit_diagnostic(error.diagnostic)
        _exit_error(code=error.code, message=error.message)
    except Exception as error:  # pragma: no cover
        _emit_diagnostic(str(error))
        _exit_error(code="INTERNAL_ERROR", message="Unexpected backend failure.")
    _emit(response)


@app.command("bulk-upsert")
def bulk_upsert(
    source: str = typer.Argument(
        "-", help="JSON payload source. Use '-' to read from stdin."
    )
) -> None:
    decoded_payload = _parse_json_payload(
        source=source,
        operation="bulk-upsert",
        empty_message="Bulk-upsert payload is empty.",
        invalid_message="Bulk-upsert payload is not valid JSON.",
    )

    try:
        snippets = parse_bulk_upsert_payload(decoded_payload)
    except ValueError as error:
        _emit_diagnostic(str(error))
        _exit_error(code="INVALID_REQUEST", message=str(error))

    try:
        result: BulkUpsertResult = _backend().bulk_upsert(snippets=snippets)
    except SnippetBackendError as error:
        if error.diagnostic:
            _emit_diagnostic(error.diagnostic)
        _exit_error(code=error.code, message=error.message)
    except Exception as error:  # pragma: no cover
        _emit_diagnostic(str(error))
        _exit_error(code="INTERNAL_ERROR", message="Unexpected backend failure.")
    _emit(result)


@app.command("bulk-delete")
def bulk_delete(
    source: str = typer.Argument(
        "-", help="JSON payload source. Use '-' to read from stdin."
    ),
    hard: bool = typer.Option(False, "--hard"),
) -> None:
    decoded_payload = _parse_json_payload(
        source=source,
        operation="bulk-delete",
        empty_message="Bulk-delete payload is empty.",
        invalid_message="Bulk-delete payload is not valid JSON.",
    )

    try:
        ids = parse_bulk_delete_payload(decoded_payload)
    except ValueError as error:
        _emit_diagnostic(str(error))
        _exit_error(code="INVALID_REQUEST", message=str(error))

    try:
        result: BulkDeleteResult = _backend().bulk_delete(ids=ids, hard=hard)
    except SnippetBackendError as error:
        if error.diagnostic:
            _emit_diagnostic(error.diagnostic)
        _exit_error(code=error.code, message=error.message)
    except Exception as error:  # pragma: no cover
        _emit_diagnostic(str(error))
        _exit_error(code="INTERNAL_ERROR", message="Unexpected backend failure.")
    _emit(result)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
