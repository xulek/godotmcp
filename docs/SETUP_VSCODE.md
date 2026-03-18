# Setup: VSCode MCP Client

Configure MCP server entry to run:
- executable: `python`
- argument: absolute path to `server/godot_mcp_server.py`

Set optional env vars:
- `GODOT_WS_URL=ws://127.0.0.1:49631`
- `GODOT_MCP_ENABLE_GUARDS=1`
- `GODOT_MCP_BUILD_COMMAND_ALLOWLIST=dotnet,godot,godot4`
