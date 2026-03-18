from __future__ import annotations

import asyncio
from typing import Any

import pytest

from server import godot_mcp_server
from server.godot_client import GodotClient
from server.tool_specs import MCPValidationError


pytestmark = pytest.mark.integration


async def _run(client: GodotClient, helpers: dict[str, Any]) -> None:
    await helpers["wait_for_bridge_ready"](client)
    await helpers["assert_methods_present"](client, {"project.build"})

    auto_payload = godot_mcp_server._validate_build_request(
        backend="auto",
        configuration="",
        target="",
        command="",
        args=None,
        dry_run=True,
    )
    guarded = await godot_mcp_server._safe_call("project.build", auto_payload)
    assert guarded.get("ok") is False
    assert guarded.get("requires_confirmation") is True
    assert guarded.get("error_category") == "guard"

    token = str(guarded.get("confirmation", {}).get("token", ""))
    assert token
    pending = godot_mcp_server.CONFIRMATIONS.consume(token, "project.build")
    payload = dict(pending.payload)
    payload["__confirmed"] = True

    confirmed = await godot_mcp_server._safe_call("project.build", payload)
    if confirmed.get("ok") is True:
        result = confirmed.get("result", {})
        assert result.get("backend") == "auto"
        assert isinstance(result.get("resolved_backend", ""), str)
        assert isinstance(result.get("command_line", []), list)
        assert result.get("dry_run") is True
        assert result.get("started") is False
    else:
        assert confirmed.get("error_category") == "context"
        assert confirmed.get("retryable") is True

    old_allowlist = set(godot_mcp_server.BUILD_COMMAND_ALLOWLIST)
    godot_mcp_server.BUILD_COMMAND_ALLOWLIST = {"dotnet"}
    try:
        with pytest.raises(MCPValidationError):
            godot_mcp_server._validate_build_request(
                backend="command",
                configuration="",
                target="",
                command="pwsh",
                args=["-NoProfile"],
                dry_run=True,
            )

        command_payload = godot_mcp_server._validate_build_request(
            backend="command",
            configuration="",
            target="",
            command="dotnet",
            args=["--info"],
            dry_run=True,
        )
        guarded_command = await godot_mcp_server._safe_call("project.build", command_payload)
        assert guarded_command.get("ok") is False
        assert guarded_command.get("requires_confirmation") is True
        token2 = str(guarded_command.get("confirmation", {}).get("token", ""))
        assert token2
        pending2 = godot_mcp_server.CONFIRMATIONS.consume(token2, "project.build")
        payload2 = dict(pending2.payload)
        payload2["__confirmed"] = True
        confirmed_command = await godot_mcp_server._safe_call("project.build", payload2)
        assert confirmed_command.get("ok") is True
        result2 = confirmed_command.get("result", {})
        assert result2.get("resolved_backend") == "command"
        assert result2.get("dry_run") is True
        assert result2.get("started") is False
    finally:
        godot_mcp_server.BUILD_COMMAND_ALLOWLIST = old_allowlist


def test_live_project_build_guarded_flow(client: GodotClient, live_helpers: dict[str, Any]) -> None:
    asyncio.run(_run(client, live_helpers))
