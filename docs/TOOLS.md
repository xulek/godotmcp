# MCP Tools

## Core
- `godot_ping`
- `godot_editor_info`
- `godot_get_selection`
- `godot_get_selection_details`
- `godot_select_node`
- `godot_get_editor_ui_layout_state`
- `godot_focus_editor_panel`
- `godot_get_editor_dock_layout`
- `godot_set_editor_dock_layout`
- `godot_get_editor_context_snapshot`
- `godot_capabilities`
- `godot_session_state`
- `godot_get_session_auto_capture`
- `godot_set_session_auto_capture`

## Scene + Node
- `godot_open_scene`
- `godot_new_scene`
- `godot_save_scene`
- `godot_close_all_scenes`
- `godot_scene_tree`
- `godot_find_nodes`
- `godot_instantiate_scene`
- `godot_list_scene_instances`
- `godot_replace_scene_instances`
- `godot_repair_scene_owners`
- `godot_normalize_scene_paths`
- `godot_list_scene_dependencies`
- `godot_list_animation_players`
- `godot_create_animation_player`
- `godot_list_animations`
- `godot_create_animation`
- `godot_remove_animation`
- `godot_list_animation_tracks`
- `godot_add_animation_track`
- `godot_remove_animation_track`
- `godot_insert_animation_key`
- `godot_remove_animation_key`
- `godot_clear_animation_key_range`
- `godot_set_animation_length`
- `godot_set_animation_loop`
- `godot_play_animation_preview`
- `godot_stop_animation_preview`
- `godot_add_node`
- `godot_update_node`
- `godot_batch_update_node`
- `godot_list_node_signals`
- `godot_connect_node_signal`
- `godot_disconnect_node_signal`
- `godot_list_node_groups`
- `godot_add_node_group`
- `godot_remove_node_group`
- `godot_get_inspector_schema`
- `godot_get_filtered_inspector_schema`
- `godot_get_inspector_values`
- `godot_patch_inspector_values`
- `godot_batch_edit_inspector`
- `godot_preview_inspector_patch`
- `godot_batch_patch_inspector_values`
- `godot_capture_inspector_preset`
- `godot_apply_inspector_preset`
- `godot_diff_inspector_values`
- `godot_remove_node`
- `godot_duplicate_node`
- `godot_reparent_node`
- `godot_rename_node`

## Scripts + Files
- `godot_create_script`
- `godot_attach_script`
- `godot_read_script`
- `godot_write_script`
- `godot_find_script_symbols`
- `godot_rename_script_symbol`
- `godot_add_script_method_stub`
- `godot_organize_script_regions`
- `godot_list_resources`
- `godot_get_resource_dependency_graph`
- `godot_find_resource_references`
- `godot_replace_resource_path`
- `godot_batch_replace_resource_paths`
- `godot_find_orphan_resources`
- `godot_duplicate_resource`
- `godot_move_resource`
- `godot_rename_resource`
- `godot_list_dir`
- `godot_read_file`
- `godot_read_files`
- `godot_write_file`
- `godot_write_files`
- `godot_search_in_project`
- `godot_search_image_assets`
- `godot_preview_image_asset`
- `godot_suggest_intent_payload`

## Run + Diagnostics
- `godot_get_main_scene`
- `godot_set_main_scene`
- `godot_list_input_actions`
- `godot_set_input_action`
- `godot_erase_input_action`
- `godot_list_autoloads`
- `godot_add_autoload`
- `godot_remove_autoload`
- `godot_play`
- `godot_stop`
- `godot_reload_project`
- `godot_build`
- `godot_undo_begin_action`
- `godot_undo_end_action`
- `godot_undo_commit`
- `godot_undo_rollback`
- `godot_get_diagnostics`
- `godot_capture_editor_screenshot`
- `godot_capture_game_screenshot`
- `godot_tail_runtime_logs`
- `godot_stream_runtime_logs`
- `godot_get_runtime_parse_errors`
- `godot_get_runtime_debugger_snapshot`
- `godot_get_runtime_errors_delta`
- `godot_workflow_run_observe_verify`
- `godot_workflow_agentic_test_loop`

### `godot_build` parameters
- `backend`: `auto | dotnet | export | command` (default `auto`)
- `configuration`: backend-specific build configuration (for example `Debug`, `Release`)
- `target`: export preset name (used by `export` backend)
- `command`: executable for `command` backend (validated against allowlist)
- `args`: argument list for `command` backend
- `dry_run`: plan command without starting a process

### `godot_build` result fields
- `started`: whether the process was started
- `backend`: requested backend
- `resolved_backend`: backend selected by bridge
- `pid`: process id (`-1` for dry-run)
- `command_line`: executable + args used by the bridge
- `dry_run`: echoes request mode

### Scene expansion parameters
- `godot_list_scene_instances(parent_path=".", filter_scene_path="")`: list PackedScene instances under a subtree, optional filter by source scene path.
- `godot_replace_scene_instances(target_scene_path, replacement_scene_path, parent_path=".", dry_run=True)`: replace all matching instances (guarded when `dry_run=False`).
- `godot_repair_scene_owners(dry_run=True, include_orphans=True)`: fix invalid/missing node owners (guarded when `dry_run=False`).
- `godot_normalize_scene_paths(dry_run=True)`: normalize script resource paths on nodes in edited scene.
- `godot_list_scene_dependencies(scene_path="")`: list dependencies of a specific scene or current edited scene when empty.

### Editor wiring parameters
- `godot_get_selection()`: return selected node paths and active edited scene context.
- `godot_get_selection_details()`: return detailed metadata for selected nodes (type/owner/scene/script paths).
- `godot_select_node(node_path)`: select a node in the editor SceneTree by NodePath.
- `godot_get_editor_ui_layout_state()`: best-effort snapshot of focused panel and layout state.
- `godot_focus_editor_panel(panel)`: focus editor panel (`scene_tree|inspector|filesystem|output`) where supported.
- `godot_get_editor_dock_layout()`: capture editor dock/panel layout snapshot (`layout_version=1`).
- `godot_set_editor_dock_layout(layout, strict=False, dry_run=True)`: apply dock layout snapshot (guarded when `dry_run=False`).
- `godot_get_editor_context_snapshot(include_layout=True, include_inspector_schema=False, include_recent_diagnostics=True, diagnostics_limit=50)`: consolidated editor context for AI.
- `godot_list_node_signals(node_path=".", include_connections=True)`: list declared signals and current signal connections for a node.
- `godot_connect_node_signal(node_path, signal_name, target_path=".", method, flags=0)`: connect signal to target callable.
- `godot_disconnect_node_signal(node_path, signal_name, target_path=".", method)`: disconnect signal from target callable.
- `godot_list_node_groups(node_path=".", include_internal=False)`: list groups assigned to node.
- `godot_add_node_group(node_path, group_name, persistent=True)`: add node to group.
- `godot_remove_node_group(node_path, group_name)`: remove node from group.
- `godot_list_input_actions()`: list InputMap actions and serialized events.
- `godot_set_input_action(action, events, deadzone=0.5, replace=True)`: create/update InputMap action events and persist to project settings.
- `godot_erase_input_action(action, ignore_missing=True)`: remove InputMap action and persisted settings entry.
- `godot_list_autoloads()`: list project autoload entries from ProjectSettings.
- `godot_add_autoload(name, path, singleton=True, overwrite=False)`: add/update autoload entry (requires project reload to affect running editor state).
- `godot_remove_autoload(name, ignore_missing=True)`: remove autoload entry (requires project reload to affect running editor state).

### Animation parameters
- `godot_list_animation_players(start_path=".")`: list AnimationPlayer nodes in subtree.
- `godot_create_animation_player(parent_path=".", name="AnimationPlayer")`: create AnimationPlayer.
- `godot_list_animations(player_path)`: list animations in default library.
- `godot_create_animation(player_path, animation_name, length=1.0, loop_mode="none")`: create animation.
- `godot_remove_animation(player_path, animation_name)`: remove animation.
- `godot_list_animation_tracks(player_path, animation_name)`: list animation tracks.
- `godot_add_animation_track(player_path, animation_name, track_type="value", track_path="", at_index=-1)`: add track.
- `godot_insert_animation_key(player_path, animation_name, track_index, time_sec, value)`: insert key.
- `godot_clear_animation_key_range(player_path, animation_name, track_index, time_from, time_to, include_edges=True)`: clear keys in range.
- `godot_set_animation_length(player_path, animation_name, length)`: set animation duration.
- `godot_set_animation_loop(player_path, animation_name, loop_mode="none")`: set loop mode.
- `godot_play_animation_preview(player_path, animation_name="")`: play animation.
- `godot_stop_animation_preview(player_path)`: stop animation.

### Resource refactor parameters
- `godot_get_resource_dependency_graph(root_path="res://", max_depth=3, include_extensions=None)`: dependency graph for file/dir.
- `godot_find_resource_references(target_path, root_path="res://", max_results=200, include_extensions=None)`: text references to resource path.
- `godot_replace_resource_path(file_path, old_path, new_path, dry_run=True)`: single-file path rewrite.
- `godot_batch_replace_resource_paths(replacements, root_path="res://", dry_run=True, include_extensions=None)`: batch path rewrites (guarded when `dry_run=False`).
- `godot_find_orphan_resources(root_path="res://", max_results=1000, include_extensions=None)`: likely orphan files.
- `godot_duplicate_resource(source_path, target_path, overwrite=False, dry_run=True)`: duplicate file/resource.
- `godot_move_resource(source_path, target_path, overwrite=False, dry_run=True)`: move file/resource (guarded when `dry_run=False`).
- `godot_rename_resource(source_path, new_name, overwrite=False, dry_run=True)`: rename file/resource (guarded when `dry_run=False`).

### Inspector and script automation parameters
- `godot_get_inspector_schema(node_path=".", include_private=False)`: property schema for node.
- `godot_get_filtered_inspector_schema(node_path=".", include_private=False, exported_only=False, script_only=False, contains="", type_hint="")`: filtered property schema for node.
- `godot_get_inspector_values(node_path=".", properties=None, include_private=False)`: current property values.
- `godot_patch_inspector_values(node_path, patches, atomic=True, validate_only=False)`: apply property patch set.
- `godot_batch_edit_inspector(node_paths, patches, atomic=True, validate_only=False, dry_run=True, include_before_after=False)`: batch inspector edits for many nodes (guarded when `dry_run=False`).
- `godot_preview_inspector_patch(node_path, patches, atomic=True)`: validate and preview property patch set without mutation.
- `godot_batch_patch_inspector_values(node_paths, patches, atomic=True, dry_run=True)`: apply one patch set to many nodes (guarded when `dry_run=False`).
- `godot_capture_inspector_preset(node_path=".", properties=None, include_private=False)`: capture reusable inspector value preset.
- `godot_apply_inspector_preset(node_paths, preset, atomic=True, dry_run=True)`: apply preset to many nodes (guarded when `dry_run=False`).
- `godot_diff_inspector_values(node_path, values)`: compare expected vs current values.
- `godot_find_script_symbols(script_path)`: parse class/functions/vars/signals from script.
- `godot_rename_script_symbol(old_name, new_name, paths=None, root_path="res://", dry_run=True, whole_word=True, max_files=500)`: cross-file rename (guarded when `dry_run=False`).
- `godot_add_script_method_stub(script_path, method_name, args=None, return_type="", body_lines=None)`: append missing method stub.
- `godot_organize_script_regions(script_path, dry_run=True)`: deterministic method organization (guarded when `dry_run=False`).

### Runtime observability parameters
- `godot_capture_editor_screenshot(format="png", include_base64=False, max_base64_bytes=0)`: capture editor viewport.
- `godot_capture_game_screenshot(format="png", include_base64=False, max_base64_bytes=0)`: capture running game viewport.
- `godot_tail_runtime_logs(limit=200, level="all")`: tail runtime logs (`all|error|warning|info`) from latest Godot log file.
- `godot_stream_runtime_logs(cursor=0, level="all", limit=200, source_file="")`: incremental runtime log stream with cursor and source-rotation detection.
- `godot_get_runtime_parse_errors(limit=100)`: extract parse/script/runtime errors from runtime logs.
- `godot_get_runtime_debugger_snapshot(limit=120)`: consolidated runtime snapshot (runtime logs/parse errors + bridge diagnostics + play state).
- `godot_get_runtime_errors_delta(baseline="default", limit=200, reset=False, update_baseline=True)`: compare current runtime/bridge error counts against baseline.
- `godot_get_session_auto_capture()`: read session-level defaults for automatic capture during observe flow.
- `godot_set_session_auto_capture(enabled=None, mode="", format="", include_base64=None, max_base64_bytes=None)`: update session-level observe capture defaults.
- `godot_workflow_run_observe_verify(scene_path="", run_seconds=1.5, capture_screenshot=None, capture_mode="", log_limit=200)`: run+observe verification; when `capture_screenshot` is omitted (`None`), session auto-capture settings are used.
- `godot_workflow_agentic_test_loop(scene_path="", max_iterations=3, run_seconds=1.0, log_limit=200, capture_screenshot=None, capture_mode="", stop_on_pass=True, include_intent_suggestions=True, baseline_name="", dry_run=False)`: iterative agentic verification loop with observe/snapshot/error-delta per iteration.

## Runtime Behavior Verification
- `godot_ping_game`
- `godot_eval_runtime`
- `godot_inspect_runtime_node`
- `godot_call_runtime_method`
- `godot_find_runtime_nodes`
- `godot_run_behavior_checks`
- `godot_observe_and_assert`

### Assets and intent parameters
- `godot_search_image_assets(query="", root_path="res://", limit=200, extensions=None, include_dimensions=False)`: search image assets (`png/jpg/jpeg/webp/bmp/tga/svg` by default).
- `godot_preview_image_asset(path, include_base64=False, max_base64_bytes=0)`: image metadata preview with optional inline base64.
- `godot_suggest_intent_payload(intent="", method="", context=None)`: suggest bridge method + payload templates from intent keywords or explicit method.

## Workflows
- `godot_preflight_check`
- `godot_workflow_scene_script_play`
- `godot_workflow_agentic_test_loop`
- `godot_workflow_debug_fix_loop`
- `godot_checkpoint_create`
- `godot_checkpoint_restore`

## Guarded actions
- `godot_confirm_and_execute`

## Response Metadata
Most tool responses now include:
- `trace_id`: short request identifier for correlating logs and workflow steps.
- `duration_ms`: execution time measured at the MCP server boundary.
- `phase`: logical phase (`preflight`, `execute`, `verify`).

Error responses include:
- `error_category`: one of `transport`, `rpc`, `validation`, `context`, `guard`, `timeout`, `internal`.
- `retryable`: whether retrying is likely to succeed.
