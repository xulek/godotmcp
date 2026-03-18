# Integration tests

Integration tests should be run against a real Godot 4.6 editor session with the plugin enabled.

Covered live scenarios:
- `test_live_scene_node_roundtrip.py`:
  `scene.open/new -> node.add -> node.set_property -> scene.save -> scene.open -> verify`
- `test_live_scene_workflow.py`:
  `scene.new -> scene.save_as -> scene.instantiate -> node.batch_set_property -> scene.save -> scene.open -> verify`
- `test_live_script_play_flow.py`:
  `script.create -> script.attach -> project.play -> project.stop -> diagnostics`
- `test_live_guard_confirmation_flow.py`:
  server guard token flow using `godot_confirm_and_execute`
- `test_live_files_batch_guard.py`:
  batch read/write and overwrite guard behavior
- `test_live_undo_flow.py`:
  `undo.begin_action -> mutate -> undo.rollback/commit -> verify state`
- `test_live_project_build.py`:
  guarded `project.build` flow, multi-backend dry-run contract, command allowlist validation
- `test_live_scene_expansion.py`:
  `scene.instances.list/replace`, `scene.owners.repair`, `scene.paths.normalize`, `scene.dependencies.list`
- `test_live_editor_surface.py`:
  `node.signals.*`, `node.groups.*`, `project.inputmap.*`, `project.autoload.*`
- `test_live_animation_automation.py`:
  `animation.players.*`, `animation.animations.*`, `animation.tracks.*`, `animation.keys.*`
- `test_live_refactor_surface.py`:
  `inspector.*`, `resource.*`, `script.ast.*`, `script.refactor.*`
- `test_live_runtime_observability.py`:
  `screenshot.capture_*`, `runtime.logs.*`, `runtime.debugger.snapshot`, `runtime.errors.delta`, `session.auto_capture.*`, `assets.images.*`, `intent.suggest_payload`, `runtime.observe_after_play`
- `test_live_agentic_test_loop.py`:
  server workflow loop using `runtime.observe_after_play`, `runtime.debugger.snapshot`, `runtime.errors.delta`, `intent.suggest_payload`
- `test_live_ui_inspector_deep.py`:
  `editor.ui.*`, `editor.selection.get_details`, `inspector.schema.get_filtered`, `inspector.*(preview/batch/preset)`
- `test_live_editor_layout_and_context.py`:
  `editor.docks.layout.*`, `editor.inspector.batch_edit`, `editor.context.snapshot`

Shared helpers live in `tests/integration/conftest.py`:
- `wait_for_bridge_ready`
- `assert_methods_present`
- `open_or_create_temp_scene`
- `cleanup_temp_artifacts`

Run command (PowerShell):
```powershell
$env:GODOT_MCP_RUN_INTEGRATION=1
pytest -q tests/integration
```

Optional env vars:
- `GODOT_WS_URL` (default: `ws://127.0.0.1:49631`)
