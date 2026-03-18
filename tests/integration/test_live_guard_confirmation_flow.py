from __future__ import annotations

import asyncio
from typing import Any

import pytest

from server import godot_mcp_server
from server.godot_client import GodotClient


pytestmark = pytest.mark.integration


async def _run(client: GodotClient, helpers: dict[str, Any], paths: dict[str, str]) -> None:
    await helpers["wait_for_bridge_ready"](client)
    await helpers["assert_methods_present"](client, {"filesystem.write_text", "filesystem.read_text"})

    guarded = await godot_mcp_server._safe_call(
        "filesystem.write_text",
        {
            "path": paths["file_a"],
            "content": "guarded flow",
            "overwrite": True,
        },
    )
    assert guarded.get("ok") is False
    assert guarded.get("requires_confirmation") is True
    assert guarded.get("error_category") == "guard"
    confirmation = guarded.get("confirmation", {})
    token = str(confirmation.get("token", ""))
    assert token

    item = godot_mcp_server.CONFIRMATIONS.consume(token, "filesystem.write_text")
    payload = dict(item.payload)
    payload["__confirmed"] = True
    confirmed = await godot_mcp_server.CLIENT.call("filesystem.write_text", payload)
    assert str(confirmed.get("path", "")) == paths["file_a"]

    read_back = await client.call("filesystem.read_text", {"path": paths["file_a"]})
    assert str(read_back.get("content", "")) == "guarded flow"


def test_live_guard_confirmation_roundtrip(
    client: GodotClient,
    live_helpers: dict[str, Any],
    temp_paths: dict[str, str],
) -> None:
    asyncio.run(_run(client, live_helpers, temp_paths))
