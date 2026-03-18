# Setup: Claude Code

Add MCP server config that launches:
- command: `python`
- args: absolute path to `server/godot_mcp_server.py`

Example:
```json
{
  "mcpServers": {
    "godot": {
      "command": "python",
      "args": ["C:/path/to/godot_mcp/server/godot_mcp_server.py"],
      "env": {
        "GODOT_WS_URL": "ws://127.0.0.1:49631",
        "GODOT_MCP_ENABLE_GUARDS": "1",
        "GODOT_MCP_BUILD_COMMAND_ALLOWLIST": "dotnet,godot,godot4"
      }
    }
  }
}
```

Requirements:
- Godot editor opened with project
- Plugin `Godot MCP Bridge` enabled

Verification flow:
1. Ask Claude Code to call `godot_ping` (bridge connectivity).
2. Ask Claude Code to call `godot_capabilities` (runtime methods + feature flags).
3. Optionally run `godot_preflight_check` before larger workflows.

Tool discovery:
- Claude Code learns available operations from MCP `tools/list`.
- At runtime it should rely on `godot_capabilities` to confirm what the current editor session supports.
