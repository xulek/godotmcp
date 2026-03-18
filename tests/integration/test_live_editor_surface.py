from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from server.godot_client import GodotClient


pytestmark = pytest.mark.integration


def _find_by_name(items: list[dict[str, Any]], key: str, value: str) -> dict[str, Any] | None:
    for item in items:
        if str(item.get(key, "")) == value:
            return item
    return None


async def _run_node_signals_groups_flow(client: GodotClient, helpers: dict[str, Any]) -> None:
    await helpers["wait_for_bridge_ready"](client)
    await helpers["assert_methods_present"](
        client,
        {
            "scene.new",
            "scene.save_as",
            "node.add",
            "node.signals.list",
            "node.signals.connect",
            "node.signals.disconnect",
            "node.groups.list",
            "node.groups.add",
            "node.groups.remove",
        },
    )

    stamp = int(time.time())
    scene_path = f"res://.mcp_test/editor_surface_signals_{stamp}.tscn"
    node_name = f"SignalsNode_{stamp}"
    group_name = f"mcp_group_{stamp}"

    await client.call("scene.new")
    created = await client.call(
        "node.add",
        {"parent_path": ".", "type": "Node", "name": node_name, "properties": {}},
    )
    node_path = str(created.get("path", ""))
    assert node_path

    added_group = await client.call(
        "node.groups.add",
        {"node_path": node_path, "group_name": group_name, "persistent": True},
    )
    assert added_group.get("added") is True or added_group.get("already_in_group") is True

    listed_groups = await client.call("node.groups.list", {"node_path": node_path})
    assert group_name in [str(item) for item in listed_groups.get("groups", [])]

    removed_group = await client.call("node.groups.remove", {"node_path": node_path, "group_name": group_name})
    assert removed_group.get("removed") is True

    listed_after_remove = await client.call("node.groups.list", {"node_path": node_path})
    assert group_name not in [str(item) for item in listed_after_remove.get("groups", [])]

    connected = await client.call(
        "node.signals.connect",
        {
            "node_path": node_path,
            "signal_name": "renamed",
            "target_path": node_path,
            "method": "get_path",
        },
    )
    assert connected.get("connected") is True or connected.get("already_connected") is True

    listed_signals = await client.call("node.signals.list", {"node_path": node_path, "include_connections": True})
    renamed = _find_by_name(listed_signals.get("items", []), "name", "renamed")
    assert renamed is not None
    assert int(renamed.get("connection_count", 0)) >= 1

    disconnected = await client.call(
        "node.signals.disconnect",
        {
            "node_path": node_path,
            "signal_name": "renamed",
            "target_path": node_path,
            "method": "get_path",
        },
    )
    assert disconnected.get("disconnected") is True or disconnected.get("was_connected") is False

    saved = await client.call("scene.save_as", {"path": scene_path})
    assert str(saved.get("saved", "")) == scene_path


async def _run_inputmap_autoload_flow(client: GodotClient, helpers: dict[str, Any]) -> None:
    await helpers["wait_for_bridge_ready"](client)
    await helpers["assert_methods_present"](
        client,
        {
            "filesystem.write_text",
            "project.inputmap.list",
            "project.inputmap.set",
            "project.inputmap.erase",
            "project.autoload.list",
            "project.autoload.add",
            "project.autoload.remove",
        },
    )

    stamp = int(time.time())
    action_name = f"mcp_action_{stamp}"
    autoload_name = f"MCPAutoload{stamp}"
    script_path = f"res://.mcp_test/autoloads/mcp_autoload_{stamp}.gd"

    try:
        script_content = "extends Node\n\nfunc _ready() -> void:\n\tpass\n"
        written = await client.call(
            "filesystem.write_text",
            {"path": script_path, "content": script_content, "overwrite": False},
        )
        assert str(written.get("path", "")) == script_path

        set_action = await client.call(
            "project.inputmap.set",
            {
                "action": action_name,
                "replace": True,
                "deadzone": 0.5,
                "events": [
                    {
                        "type": "key",
                        "key": "P",
                        "ctrl_pressed": True,
                    }
                ],
            },
        )
        assert str(set_action.get("action", "")) == action_name
        assert int(set_action.get("added_count", 0)) >= 1

        listed_actions = await client.call("project.inputmap.list")
        action_entry = _find_by_name(listed_actions.get("items", []), "action", action_name)
        assert action_entry is not None
        assert int(action_entry.get("event_count", 0)) >= 1

        added_autoload = await client.call(
            "project.autoload.add",
            {
                "name": autoload_name,
                "path": script_path,
                "singleton": True,
                "overwrite": False,
            },
        )
        assert str(added_autoload.get("name", "")) == autoload_name
        assert bool(added_autoload.get("added", False)) is True

        listed_autoloads = await client.call("project.autoload.list")
        autoload_entry = _find_by_name(listed_autoloads.get("items", []), "name", autoload_name)
        assert autoload_entry is not None
        assert str(autoload_entry.get("path", "")) == script_path
    finally:
        await client.call("project.inputmap.erase", {"action": action_name, "ignore_missing": True})
        await client.call("project.autoload.remove", {"name": autoload_name, "ignore_missing": True})

    listed_actions_after = await client.call("project.inputmap.list")
    assert _find_by_name(listed_actions_after.get("items", []), "action", action_name) is None

    listed_autoloads_after = await client.call("project.autoload.list")
    assert _find_by_name(listed_autoloads_after.get("items", []), "name", autoload_name) is None


def test_live_node_signals_and_groups(
    client: GodotClient,
    live_helpers: dict[str, Any],
) -> None:
    asyncio.run(_run_node_signals_groups_flow(client, live_helpers))


def test_live_inputmap_and_autoload(
    client: GodotClient,
    live_helpers: dict[str, Any],
) -> None:
    asyncio.run(_run_inputmap_autoload_flow(client, live_helpers))

