# simple-text-search

Snippet backend stack for Redis hybrid search + native launcher.

```bash
make up
```

```bash
make up-if-down
```

```bash
make check
```

```bash
make bench-suggest
```

## snippet-tool contract

Public CLI operations:

```bash
snippet-tool search "<query>" --limit 20
snippet-tool resolve "<id>"
cat add-payload.json | snippet-tool add -
snippet-tool delete "<id>"
snippet-tool delete "<id>" --hard
cat upsert-payload.json | snippet-tool bulk-upsert -
cat delete-payload.json | snippet-tool bulk-delete -
cat delete-payload.json | snippet-tool bulk-delete - --hard
```

Wrapper startup command:

```bash
make up-if-down
```

`make up-if-down` now also ensures the local Snippet API is running on `127.0.0.1:8765` (configurable via `SNIPPET_API_PORT`).

Snippet API endpoints (for native/web clients):

- `GET /health`
- `GET /compat` returns a stable compatibility marker payload (`snippet-api/v1`)
- `POST /suggest` with `{"query": "...", "limit": 20}` (BM25 fast suggest for typeahead)
- `POST /search` with `{"query": "...", "limit": 20}`
- `POST /resolve` with `{"id": "..."}`
- `POST /add` with snippet payload (`text` required)
- `POST /delete` with `{"id": "...", "hard": false}` (`hard` optional; default soft-delete/archive)
- `POST /bulk-upsert` with `{"snippets": [...]}`
- `POST /bulk-delete` with `{"ids": [...], "hard": false}` (`hard` optional; default soft-delete/archive)

Fast suggest latency target (local, warm cache): p95 < 50ms.
Use `make bench-suggest` to measure and enforce this target.

Native macOS picker (recommended):

```bash
./scripts/launch-snippet-picker
# or
make picker
```

This opens a native SwiftUI window with live autocomplete (BM25 `/suggest`), keyboard navigation, add snippet, and copy-to-clipboard on selection.
The native picker is API-only (`STS_API_BASE_URL`), with no CLI fallback.

Picker controls:

- `↑/↓` move through results and enter navigation mode.
- `Space` toggles the highlighted snippet into/out of the multi-select chain while in navigation mode.
- Typing (including spaces) stays normal query input and returns to typing mode.
- `Enter` copies the chain in selection order with blank lines between snippets (`\n\n`); if chain is empty, it copies the highlighted snippet.
- Selected chain items appear in a pinned row under the search bar with numbered order badges.

Smoke test the native picker integration (non-UI):

```bash
./scripts/launch-snippet-picker --smoke-test
```

Expected output:

```text
SMOKE_TEST_OK
```

Hotkey setup (macOS):

1. Create a Shortcut named `Snippet Tool Launcher`.
2. Add a `Run Shell Script` action:
   `/Users/duke/Documents/github/simple-text-search/scripts/launch-snippet-picker`
3. Set `Input` to `None` for that action.
4. Assign a keyboard shortcut to that Shortcut.
5. If you want a two-step chord like `Cmd+Shift+6` then `9`, use a hotkey tool such as Keyboard Maestro/Karabiner to trigger the same command.

AppleScript router:

```bash
osascript scripts/applescript/snippet_tool_router.applescript
osascript scripts/applescript/snippet_tool_router.applescript search "follow up" 20
osascript scripts/applescript/snippet_tool_router.applescript resolve "snippet:abc"
osascript scripts/applescript/snippet_tool_router.applescript add '{"text":"hello"}'
osascript scripts/applescript/snippet_tool_router.applescript delete "snippet:abc"
```

The AppleScript router always runs `make up-if-down` before forwarding to `snippet-tool`.
Running with no arguments opens an interactive prompt for search/add and copies the selected snippet text to clipboard.

AppleScript wrapper path should use `search` + `resolve`.
`add`, `delete`, `bulk-upsert`, and `bulk-delete` are for independent snippet management workflows.

`make up-if-down` ensures everything required for runtime is available:

- local model-runner endpoint
- embedding model pulled locally
- Redis service running
- Snippet API daemon running
- Python workspace dependencies synced

Bulk operations:

```bash
snippet-tool bulk-upsert /path/to/upsert-payload.json
# or
cat payload.json | snippet-tool bulk-upsert -

snippet-tool bulk-delete /path/to/delete-payload.json
# or
cat delete.json | snippet-tool bulk-delete -
```

Add operation payload is the same schema as an upsert snippet object:

```json
{
  "text": "Some reusable block of text.",
  "name": "optional",
  "groups": ["optional"]
}
```

Deduping rule: active snippets cannot share the same text payload.
If an upsert/add tries to reuse text from another active snippet, the backend returns:

```json
{
  "error": {
    "code": "DUPLICATE_TEXT",
    "message": "Snippet text already exists (id '...')."
  }
}
```

Delete behavior:

- default delete is soft-delete (`archived=true`) so the record remains in Redis.
- pass `hard=true` (API) or `--hard` (CLI) to permanently remove the snippet key.

All commands emit UTF-8 JSON on stdout. Failures emit a stable machine-readable error payload:

```json
{
  "error": {
    "code": "SOME_CODE",
    "message": "Human-readable message"
  }
}
```

`bulk-upsert` accepts either:

- a top-level snippet array
- or an object with `{"snippets": [...]}`.

`bulk-delete` accepts either:

- a top-level string ID array
- or an object with `{"ids": [...]}`.

## Redis-backed snippets

Canonical snippet data is stored in Redis hash keys with the `snippet:` prefix, and search is powered by a Redis vector+lexical hybrid index.
