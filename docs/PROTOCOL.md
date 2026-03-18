# Godot MCP Bridge Protocol

## Transport
- WebSocket JSON-RPC 2.0
- Endpoint: `ws://127.0.0.1:49631`
- Local-only by design

## Request
```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "scene.open",
  "params": {"path": "res://scenes/main.tscn"}
}
```

## Success response
```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "result": {}
}
```

`result` is method-specific payload returned by the bridge router.

Example (`health.ping`):
```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "result": {
    "status": "pong",
    "timestamp": "2026-02-21T16:41:57"
  }
}
```

## Error response
```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "error": {
    "code": -32020,
    "message": "Path traversal is not allowed",
    "data": {}
  }
}
```

## Error codes
- `-32601` method not found/not allowed
- `-32602` invalid params
- `-32010` missing scene context
- `-32020` path violation
- `-32030` guarded action requires confirmation
- `-32040` editor busy/not available

## Capabilities
`capabilities.get` returns bridge surface metadata:
- `supported_methods`: full list of JSON-RPC methods currently exposed by addon
- `feature_flags`: high-level capabilities toggles for clients
