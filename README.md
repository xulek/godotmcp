# Godot MCP

> Local [Model Context Protocol](https://modelcontextprotocol.io) bridge for controlling the **Godot 4.6** editor from AI clients.

[![CI](https://github.com/your-username/godot_mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/your-username/godot_mcp/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![Godot](https://img.shields.io/badge/godot-4.6-478CBF)
![MCP](https://img.shields.io/badge/MCP-1.0-green)
![License](https://img.shields.io/badge/license-MIT-lightgrey)

Godot MCP exposes ~70 editor tools over the MCP protocol, letting AI clients like **Claude Code**, **VS Code Copilot**, and **OpenAI Codex** read and modify scenes, scripts, animations, resources, and inspector properties — and observe live runtime behavior — without leaving the editor.

---

## How It Works

```
AI Client  ──stdio──►  Python FastMCP Server  ──WebSocket JSON-RPC 2.0──►  Godot EditorPlugin
(Claude, VSCode…)      server/godot_mcp_server.py                           addons/godot_mcp/
```

- The **Godot addon** (`addons/godot_mcp/`) runs inside the editor as an `EditorPlugin` and listens on `ws://127.0.0.1:49631`.
- The **Python server** (`server/godot_mcp_server.py`) connects to that socket and exposes every editor operation as an MCP tool.
- The **AI client** calls tools over stdio — no GUI automation, no scripting workarounds.

---

## Features

| Category | Capabilities |
|---|---|
| **Scene & Node** | Open / save / create scenes, traverse tree, add / update / remove / reparent / rename nodes |
| **Animation** | Create AnimationPlayers and animations, manage tracks and keys, preview playback |
| **Scripts & Files** | Create / read / write scripts, find symbols, rename symbols, organize regions, search project |
| **Resources** | Dependency graph, orphan detection, batch path replacement, move / rename / duplicate |
| **Inspector** | Read / patch / diff property values, capture and apply presets, batch edits |
| **Editor Wiring** | Signal connect/disconnect, node groups, InputMap, autoloads, editor layout snapshots |
| **Run & Diagnostics** | Play / stop / build project, undo/redo, capture screenshots, tail runtime logs, get diagnostics |
| **Workflows** | Agentic test loop, observe-and-verify runtime behavior, workflow checkpoints |

---

## Requirements

- **Python 3.11+**
- **Godot 4.6** (editor, not just runtime)
- `mcp >= 1.0.0`, `websockets >= 12.0`

---

## Installation

### 1. Clone and install Python dependencies

```bash
git clone https://github.com/your-username/godot_mcp.git
cd godot_mcp
pip install -r requirements.txt
```

### 2. Add the Godot addon to your project

Copy `addons/godot_mcp/` into your Godot project's `addons/` folder:

```bash
cp -r addons/godot_mcp /path/to/your/godot_project/addons/
```

Then enable **Godot MCP Bridge** in your project: `Project → Project Settings → Plugins`.

### 3. Configure your AI client

The server is started via stdio by the client. Add the following to your client's MCP config:

```json
{
  "mcpServers": {
    "godot": {
      "command": "python",
      "args": ["/absolute/path/to/godot_mcp/server/godot_mcp_server.py"],
      "env": {
        "GODOT_WS_URL": "ws://127.0.0.1:49631",
        "GODOT_MCP_ENABLE_GUARDS": "1",
        "GODOT_MCP_BUILD_COMMAND_ALLOWLIST": "dotnet,godot,godot4"
      }
    }
  }
}
```

See [`docs/SETUP_CLAUDE_CODE.md`](docs/SETUP_CLAUDE_CODE.md), [`docs/SETUP_VSCODE.md`](docs/SETUP_VSCODE.md), and [`docs/SETUP_CODEX.md`](docs/SETUP_CODEX.md) for client-specific instructions.

---

## Verification

With Godot open and the plugin enabled, ask your AI client to call these tools:

```
godot_ping          → bridge connectivity check
godot_capabilities  → lists all available methods and feature flags
godot_session_state → current editor session diagnostics
```

---

## Configuration

All options are set via environment variables passed to the server process.

| Variable | Default | Description |
|---|---|---|
| `GODOT_WS_URL` | `ws://127.0.0.1:49631` | WebSocket endpoint of the Godot bridge |
| `GODOT_MCP_ENABLE_GUARDS` | `1` | Enable guarded-action confirmation flow (`0` to disable) |
| `GODOT_MCP_BUILD_COMMAND_ALLOWLIST` | `dotnet,godot,godot4` | Allowed executables for `backend=command` builds |
| `GODOT_MCP_WORKFLOW_CACHE_TTL` | `900` | Workflow cache TTL in seconds |

---

## Security

The bridge is designed for **local use only**:

- Binds to `127.0.0.1` — never exposed to the network.
- All file paths are normalized to `res://`; path traversal (`..`) and absolute paths are blocked.
- A **method allowlist** in the addon prevents calling anything outside the defined API.
- **Guarded actions** (destructive or hard-to-reverse operations) require an explicit confirmation token before they execute. Call the tool with `dry_run=true` first to inspect the plan, then confirm with `godot_confirm_and_execute(token, action, payload)`.

Guarded operations include: node deletion, file overwrites, scene instance replacement, batch resource path rewrites, script symbol renames, inspector batch/preset application, undo rollback, and project builds.

See [`docs/SECURITY.md`](docs/SECURITY.md) for the full security model.

---

## Tool Reference

The complete list of ~70 tools is in [`docs/TOOLS.md`](docs/TOOLS.md). The protocol spec (JSON-RPC 2.0, error codes, response shape) is in [`docs/PROTOCOL.md`](docs/PROTOCOL.md).

Every response includes `trace_id`, `duration_ms`, and `phase` for observability. Errors include `error_category` (`guard`, `validation`, `context`, `transport`, `timeout`, `rpc`, `internal`) and a `retryable` flag.

---

## Development & Testing

```bash
# Run unit tests (no Godot required — GodotClient is mocked)
pytest tests/unit_py

# Run a single test file
pytest tests/unit_py/test_core_tools.py -v

# Run integration tests (requires Godot editor with bridge enabled)
GODOT_MCP_RUN_INTEGRATION=1 pytest tests/integration -v
```

CI runs unit tests on every push against `windows-latest` (Python 3.12). Integration smoke tests run on a self-hosted Windows runner via manual `workflow_dispatch`.

---

## Project Structure

```
godot_mcp/
├── addons/godot_mcp/          # Godot EditorPlugin (GDScript)
│   ├── mcp_bridge.gd          # WebSocket server, connection management
│   ├── mcp_router.gd          # JSON-RPC dispatcher (150+ methods)
│   ├── mcp_guard.gd           # Method allowlist + confirmation enforcement
│   ├── mcp_state.gd           # Session error/log state
│   └── mcp_runtime_autoload.gd / mcp_debugger_plugin.gd
├── server/
│   ├── godot_mcp_server.py    # FastMCP server — all @mcp.tool() definitions
│   ├── godot_client.py        # Async WebSocket client (circuit breaker, retries)
│   └── tool_specs.py          # Schemas, guard rules, ConfirmationStore
├── tests/
│   ├── unit_py/               # 10 pytest files, no Godot needed
│   └── integration/           # 16 pytest files, requires live editor
└── docs/                      # Protocol, security, tools, and setup guides
```

---

## Documentation

| Doc | Contents |
|---|---|
| [`docs/PROTOCOL.md`](docs/PROTOCOL.md) | WebSocket JSON-RPC 2.0 spec, error codes |
| [`docs/TOOLS.md`](docs/TOOLS.md) | Complete tool reference with parameters |
| [`docs/SECURITY.md`](docs/SECURITY.md) | Security model, guarded actions, operational guidance |
| [`docs/SETUP_CLAUDE_CODE.md`](docs/SETUP_CLAUDE_CODE.md) | Claude Code setup |
| [`docs/SETUP_VSCODE.md`](docs/SETUP_VSCODE.md) | VS Code setup |
| [`docs/SETUP_CODEX.md`](docs/SETUP_CODEX.md) | OpenAI Codex setup |
