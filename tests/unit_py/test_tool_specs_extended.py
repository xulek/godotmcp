from __future__ import annotations

import time

import pytest

from server.tool_specs import ConfirmationStore, MCPValidationError, clamp_limit, normalize_res_path, should_require_confirmation


def test_normalize_res_path_strips_and_normalizes_relative() -> None:
    assert normalize_res_path("  scripts/player.gd  ") == "res://scripts/player.gd"
    assert normalize_res_path("./scripts/player.gd") == "res://scripts/player.gd"


def test_normalize_res_path_rejects_empty_and_res_traversal() -> None:
    with pytest.raises(MCPValidationError):
        normalize_res_path("   ")
    with pytest.raises(MCPValidationError):
        normalize_res_path("res://../secrets.txt")


@pytest.mark.parametrize("path", ["C:\\tmp\\file.txt", "D:/tmp/file.txt", "\\\\server\\share\\x.txt"])
def test_normalize_res_path_rejects_windows_absolute_paths(path: str) -> None:
    with pytest.raises(MCPValidationError):
        normalize_res_path(path)


def test_clamp_limit_uses_default_and_respects_minimum() -> None:
    assert clamp_limit(None, default=10, minimum=1, maximum=20) == 10
    assert clamp_limit(-5, default=10, minimum=1, maximum=20) == 1


@pytest.mark.parametrize("node_path", ["", ".", "/root"])
def test_should_require_confirmation_for_node_remove_root_variants(node_path: str) -> None:
    required, reason = should_require_confirmation("node.remove", {"node_path": node_path})
    assert required is True
    assert "high risk" in reason.lower()


def test_should_not_require_confirmation_for_node_remove_non_root() -> None:
    required, reason = should_require_confirmation("node.remove", {"node_path": "Player"})
    assert required is False
    assert reason == ""


def test_should_require_confirmation_for_batch_write_any_overwrite() -> None:
    required, reason = should_require_confirmation(
        "filesystem.write_text_batch",
        {"items": [{"path": "res://a.txt", "overwrite": False}, {"path": "res://b.txt", "overwrite": True}]},
    )
    assert required is True
    assert "batch overwrite" in reason.lower()


def test_should_not_require_confirmation_for_batch_write_without_overwrite() -> None:
    required, reason = should_require_confirmation(
        "filesystem.write_text_batch",
        {"items": [{"path": "res://a.txt", "overwrite": False}]},
    )
    assert required is False
    assert reason == ""


def test_should_require_confirmation_for_large_script_rewrite_only() -> None:
    required, _ = should_require_confirmation("script.set_text", {"content": "x" * 3000})
    assert required is False
    required, reason = should_require_confirmation("script.set_text", {"content": "x" * 3001})
    assert required is True
    assert "large script rewrite" in reason.lower()


def test_should_require_confirmation_for_project_build_and_resource_rename() -> None:
    required_build, reason_build = should_require_confirmation("project.build", {})
    assert required_build is True
    assert "build command" in reason_build.lower()

    required_rename, reason_rename = should_require_confirmation("resource.rename", {"dry_run": False})
    assert required_rename is True
    assert "renam" in reason_rename.lower()


def test_should_skip_guard_when_confirmed_flag_present() -> None:
    required, reason = should_require_confirmation(
        "project.build",
        {"__confirmed": True},
    )
    assert required is False
    assert reason == ""


def test_confirmation_store_action_mismatch_raises() -> None:
    store = ConfirmationStore(ttl_seconds=5)
    token = store.issue("project.build", {"backend": "dotnet"}, reason="guarded").token
    with pytest.raises(MCPValidationError):
        store.consume(token, "undo.rollback")


def test_confirmation_store_peek_then_consume_clears_token() -> None:
    store = ConfirmationStore(ttl_seconds=5)
    item = store.issue("project.build", {}, reason="guarded")
    peeked = store.peek(item.token)
    assert peeked is not None
    assert peeked.token == item.token

    consumed = store.consume(item.token, "project.build")
    assert consumed.token == item.token
    assert store.peek(item.token) is None


def test_confirmation_store_peek_returns_none_for_expired_token() -> None:
    store = ConfirmationStore(ttl_seconds=0)
    item = store.issue("project.build", {}, reason="guarded")
    time.sleep(0.01)
    assert store.peek(item.token) is None
