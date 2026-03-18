# Security Model

## Defaults
- Bridge listens on `127.0.0.1` only.
- Method allowlist enforced in Godot addon.
- File operations normalized to `res://` paths.
- Traversal (`..`) and absolute paths blocked.

## Guarded actions
Some tools return `requires_confirmation` with a token.
Use `godot_confirm_and_execute(token, action, payload)` to proceed.

Guarded examples:
- root node deletion
- overwrite writes
- large script rewrites
- scene instance replacement (`scene.instances.replace`, when `dry_run=false`)
- scene owner repair (`scene.owners.repair`, when `dry_run=false`)
- batch resource path replacement (`resource.batch_replace_paths`, when `dry_run=false`)
- resource move/rename (`resource.move`, `resource.rename`, when `dry_run=false`)
- script symbol rename/organization (`script.refactor.rename_symbol`, `script.refactor.organize_regions`, when `dry_run=false`)
- inspector batch apply (`inspector.batch.apply`, when `dry_run=false`)
- inspector preset apply (`inspector.preset.apply`, when `dry_run=false`)
- editor dock layout apply (`editor.docks.layout.set`, when `dry_run=false`)
- editor inspector batch edit (`editor.inspector.batch_edit`, when `dry_run=false`)
- undo rollback
- project build command

## Error categories
Server responses classify failures to simplify client behavior:
- `guard`: blocked until explicit confirmation token is consumed.
- `validation`: invalid method input/path/payload.
- `context`: operation requires editor state not currently available (for example, no edited scene).
- `transport` / `timeout`: bridge connectivity issues.
- `rpc` / `internal`: bridge-level or unexpected server failures.

For errors, check:
- `error_category`
- `retryable`
- `trace_id`

## Operational guidance
- Do not expose the bridge port externally.
- Keep MCP server and Godot editor on the same machine.
- Rotate sessions when switching projects.
- Keep `GODOT_MCP_BUILD_COMMAND_ALLOWLIST` restrictive when using `backend=command`.
- Runtime screenshot capture is opt-in only (`screenshot.capture_*`, workflow flag, or explicit `session.auto_capture.set(enabled=true)`), and remains disabled by default.
