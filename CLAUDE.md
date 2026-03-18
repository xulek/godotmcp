# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Project Does

Godot MCP is a local MCP (Model Context Protocol) stack that lets AI clients (Claude Code, VSCode, Codex) control the Godot 4.6 editor. It exposes ~70 MCP tools covering scenes, nodes, scripts, animations, resources, inspector operations, and runtime behavior.

## Commands

```bash
# Install dependencies
pip install -r requirements.txt

# Run unit tests
pytest tests/unit_py

# Run a single test file
pytest tests/unit_py/test_core_tools.py -v

# Run integration tests (requires live Godot editor with bridge enabled)
GODOT_MCP_RUN_INTEGRATION=1 pytest tests/integration -v

# Start the MCP server
python server/godot_mcp_server.py
```

CI runs unit tests on every push via GitHub Actions (Windows runner). Integration tests are manually triggered via `workflow_dispatch` on a self-hosted runner.

## Architecture

Two components communicate over WebSocket JSON-RPC 2.0:

```
AI Client (stdio/MCP)
    ↓
server/godot_mcp_server.py   ← FastMCP, ~70 @mcp.tool() definitions
    ↓ ws://127.0.0.1:49631
addons/godot_mcp/            ← Godot EditorPlugin (GDScript)
    ↓
Godot 4.6 Editor
```

### Python Server (`server/`)

- **`godot_mcp_server.py`** — Entry point. All MCP tools defined here with `@mcp.tool()`. Core helpers:
  - `_execute(method, params)` — Guard check → WebSocket call → error classification
  - `_safe_call(method, params)` — Wraps `_execute` with timing, `trace_id`, and `phase` metadata
- **`godot_client.py`** — Async WebSocket client with circuit breaker (3-failure threshold, 5s cooldown) and retry logic (2 retries, 0.15s backoff)
- **`tool_specs.py`** — Dataclasses, `GUARDED_ACTIONS` set (18 high-impact ops), `ConfirmationStore`, `GUARD_RULES`, and path validation helpers

### Godot Addon (`addons/godot_mcp/`)

- **`mcp_bridge.gd`** — `EditorPlugin`. Manages `TCPServer` + `WebSocketPeer`, routes requests to the router
- **`mcp_router.gd`** — 204KB file. Routes 150+ JSON-RPC methods via a `match` statement. Handles undo/redo snapshots
- **`mcp_guard.gd`** — Method allowlist enforcement and confirmation requirements
- **`mcp_state.gd`** — Circular buffer for errors/warnings, auto-capture settings, error baselines
- **`mcp_runtime_autoload.gd`** / **`mcp_debugger_plugin.gd`** — Debugger integration for runtime control and script execution

## Security Model

- Bridge binds to `127.0.0.1` only
- All file paths normalized to `res://`; `..` traversal and absolute paths are blocked
- Method allowlist enforced in the addon (`mcp_guard.gd`)
- **Guarded actions** (18 ops like `node.remove`, `filesystem.write_text`, `undo.rollback`, `project.build`) require either `dry_run=true` first or a confirmation token via `godot_confirm_and_execute()`
- Build command allowlist controlled by `GODOT_MCP_BUILD_COMMAND_ALLOWLIST` env var (default: `dotnet,godot,godot4`)

## Error Handling

Every response includes `trace_id`, `duration_ms`, and `phase`. Errors include `error_category`:
- `guard` — Blocked until confirmation token consumed
- `validation` — Invalid input/path/payload
- `context` — Editor state unavailable (no open scene, etc.)
- `transport` / `timeout` — WebSocket connectivity issues
- `rpc` / `internal` — Bridge or server failures

## Key Configuration (Environment Variables)

| Variable | Default | Purpose |
|---|---|---|
| `GODOT_WS_URL` | `ws://127.0.0.1:49631` | Bridge endpoint |
| `GODOT_MCP_ENABLE_GUARDS` | `1` | Toggle guard enforcement |
| `GODOT_MCP_BUILD_COMMAND_ALLOWLIST` | `dotnet,godot,godot4` | Allowed build executables |
| `GODOT_MCP_WORKFLOW_CACHE_TTL` | `900` | Workflow cache TTL (seconds) |
| `GODOT_MCP_RUN_INTEGRATION` | unset | Set to `1` to enable integration tests |

## Testing Approach

- **Unit tests** mock `GodotClient` — no live Godot required. Test guard logic, validation, error classification, workflow caching.
- **Integration tests** require Godot 4.6 running with the `Godot MCP Bridge` plugin enabled (Project Settings → Plugins).
- Test fixture project lives in `fixtures/godot_project/`.
