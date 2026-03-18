from __future__ import annotations

import time

import pytest

from server.tool_specs import (
    BehaviorCheck,
    ConfirmationStore,
    MCPValidationError,
    clamp_limit,
    normalize_res_path,
    should_require_confirmation,
    validate_behavior_check,
)


def test_normalize_res_path_accepts_res_prefix() -> None:
    assert normalize_res_path("res://scenes/main.tscn") == "res://scenes/main.tscn"


def test_normalize_res_path_normalizes_relative() -> None:
    assert normalize_res_path("scripts/player.gd") == "res://scripts/player.gd"


def test_normalize_res_path_rejects_traversal() -> None:
    with pytest.raises(MCPValidationError):
        normalize_res_path("../secret.txt")


def test_normalize_res_path_rejects_absolute() -> None:
    with pytest.raises(MCPValidationError):
        normalize_res_path("/etc/passwd")


def test_clamp_limit_within_bounds() -> None:
    assert clamp_limit(5000, default=100, minimum=1, maximum=2000) == 2000


def test_should_require_confirmation_for_overwrite() -> None:
    required, reason = should_require_confirmation("filesystem.write_text", {"overwrite": True})
    assert required is True
    assert "Overwriting" in reason


def test_should_not_require_confirmation_when_explicitly_confirmed() -> None:
    required, reason = should_require_confirmation("filesystem.write_text", {"overwrite": True, "__confirmed": True})
    assert required is False
    assert reason == ""


def test_should_require_confirmation_for_undo_rollback() -> None:
    required, reason = should_require_confirmation("undo.rollback", {})
    assert required is True
    assert "guard" in reason.lower()


def test_scene_instances_replace_requires_confirmation_when_not_dry_run() -> None:
    required, reason = should_require_confirmation("scene.instances.replace", {"dry_run": False})
    assert required is True
    assert "replac" in reason.lower()


def test_scene_instances_replace_dry_run_does_not_require_confirmation() -> None:
    required, reason = should_require_confirmation("scene.instances.replace", {"dry_run": True})
    assert required is False
    assert reason == ""


def test_scene_owners_repair_requires_confirmation_when_not_dry_run() -> None:
    required, reason = should_require_confirmation("scene.owners.repair", {"dry_run": False})
    assert required is True
    assert "owner" in reason.lower()


def test_scene_owners_repair_dry_run_does_not_require_confirmation() -> None:
    required, reason = should_require_confirmation("scene.owners.repair", {"dry_run": True})
    assert required is False
    assert reason == ""


def test_project_inputmap_set_is_not_guarded_by_default() -> None:
    required, reason = should_require_confirmation("project.inputmap.set", {})
    assert required is False
    assert reason == ""


def test_project_autoload_add_is_not_guarded_by_default() -> None:
    required, reason = should_require_confirmation("project.autoload.add", {})
    assert required is False
    assert reason == ""


def test_resource_batch_replace_requires_confirmation_when_not_dry_run() -> None:
    required, reason = should_require_confirmation("resource.batch_replace_paths", {"dry_run": False})
    assert required is True
    assert "replace" in reason.lower()


def test_resource_batch_replace_dry_run_is_not_guarded() -> None:
    required, reason = should_require_confirmation("resource.batch_replace_paths", {"dry_run": True})
    assert required is False
    assert reason == ""


def test_resource_move_requires_confirmation_when_not_dry_run() -> None:
    required, reason = should_require_confirmation("resource.move", {"dry_run": False})
    assert required is True
    assert "mov" in reason.lower()


def test_script_rename_symbol_requires_confirmation_when_not_dry_run() -> None:
    required, reason = should_require_confirmation("script.refactor.rename_symbol", {"dry_run": False})
    assert required is True
    assert "rename" in reason.lower()


def test_script_organize_regions_dry_run_is_not_guarded() -> None:
    required, reason = should_require_confirmation("script.refactor.organize_regions", {"dry_run": True})
    assert required is False
    assert reason == ""


def test_inspector_batch_apply_requires_confirmation_when_not_dry_run() -> None:
    required, reason = should_require_confirmation("inspector.batch.apply", {"dry_run": False})
    assert required is True
    assert "batch" in reason.lower()


def test_inspector_preset_apply_dry_run_is_not_guarded() -> None:
    required, reason = should_require_confirmation("inspector.preset.apply", {"dry_run": True})
    assert required is False
    assert reason == ""


def test_editor_dock_layout_set_requires_confirmation_when_not_dry_run() -> None:
    required, reason = should_require_confirmation("editor.docks.layout.set", {"dry_run": False})
    assert required is True
    assert "layout" in reason.lower()


def test_editor_inspector_batch_edit_dry_run_is_not_guarded() -> None:
    required, reason = should_require_confirmation("editor.inspector.batch_edit", {"dry_run": True})
    assert required is False
    assert reason == ""


def test_confirmation_store_issue_and_consume() -> None:
    store = ConfirmationStore(ttl_seconds=5)
    item = store.issue("project.build", {"target": "debug"}, reason="Build is guarded")
    consumed = store.consume(item.token, "project.build")
    assert consumed.action == "project.build"


def test_confirmation_store_expires_tokens() -> None:
    store = ConfirmationStore(ttl_seconds=0)
    item = store.issue("project.build", {}, reason="Build is guarded")
    time.sleep(0.01)
    with pytest.raises(MCPValidationError):
        store.consume(item.token, "project.build")


def test_behavior_check_to_dict_round_trip() -> None:
    bc = BehaviorCheck(
        description="Player velocity negative after jump",
        expr="get_node('/root/Player').velocity.y < 0",
        expected=True,
        delay_ms=500,
    )
    payload = bc.to_dict()
    assert payload["description"] == "Player velocity negative after jump"
    assert payload["expr"] == "get_node('/root/Player').velocity.y < 0"
    assert payload["expected"] is True
    assert payload["delay_ms"] == 500


def test_validate_behavior_check_rejects_empty_expr() -> None:
    with pytest.raises(MCPValidationError, match="expr"):
        validate_behavior_check({"description": "test", "expr": "", "expected": True})


def test_validate_behavior_check_rejects_empty_description() -> None:
    with pytest.raises(MCPValidationError, match="description"):
        validate_behavior_check({"description": "  ", "expr": "true", "expected": True})


def test_validate_behavior_check_returns_dataclass() -> None:
    bc = validate_behavior_check({"description": "ok", "expr": "true", "expected": False, "delay_ms": 100})
    assert isinstance(bc, BehaviorCheck)
    assert bc.delay_ms == 100
