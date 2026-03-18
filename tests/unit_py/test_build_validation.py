from __future__ import annotations

import pytest

from server import godot_mcp_server as mcp_server
from server.tool_specs import MCPValidationError


def test_validate_build_request_accepts_auto_with_command_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_server, "BUILD_COMMAND_ALLOWLIST", {"dotnet"})
    payload = mcp_server._validate_build_request(
        backend="auto",
        configuration="Release",
        target="",
        command="dotnet",
        args=["--info"],
        dry_run=True,
    )
    assert payload["backend"] == "auto"
    assert payload["command"] == "dotnet"
    assert payload["args"] == ["--info"]
    assert payload["dry_run"] is True


def test_validate_build_request_rejects_unknown_backend() -> None:
    with pytest.raises(MCPValidationError):
        mcp_server._validate_build_request(
            backend="msbuild",
            configuration="",
            target="",
            command="",
            args=None,
            dry_run=False,
        )


def test_validate_build_request_rejects_command_backend_without_command() -> None:
    with pytest.raises(MCPValidationError):
        mcp_server._validate_build_request(
            backend="command",
            configuration="",
            target="",
            command="",
            args=[],
            dry_run=False,
        )


def test_validate_build_request_rejects_disallowed_command(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_server, "BUILD_COMMAND_ALLOWLIST", {"dotnet"})
    with pytest.raises(MCPValidationError):
        mcp_server._validate_build_request(
            backend="command",
            configuration="",
            target="",
            command="pwsh",
            args=["-c", "echo hi"],
            dry_run=True,
        )


def test_validate_build_request_rejects_command_for_dotnet_backend() -> None:
    with pytest.raises(MCPValidationError):
        mcp_server._validate_build_request(
            backend="dotnet",
            configuration="Debug",
            target="",
            command="dotnet",
            args=["build"],
            dry_run=False,
        )


def test_validate_scene_replace_request_normalizes_paths() -> None:
    payload = mcp_server._validate_scene_replace_request(
        target_scene_path="scenes/a.tscn",
        replacement_scene_path="res://scenes/b.tscn",
        parent_path="",
        dry_run=True,
    )
    assert payload["target_scene_path"] == "res://scenes/a.tscn"
    assert payload["replacement_scene_path"] == "res://scenes/b.tscn"
    assert payload["parent_path"] == "."
    assert payload["dry_run"] is True


def test_validate_scene_replace_request_rejects_same_scene() -> None:
    with pytest.raises(MCPValidationError):
        mcp_server._validate_scene_replace_request(
            target_scene_path="res://scenes/a.tscn",
            replacement_scene_path="res://scenes/a.tscn",
            parent_path=".",
            dry_run=False,
        )
