from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from server.godot_client import GodotClient


pytestmark = pytest.mark.integration


def _property_value(props: list[dict[str, Any]], name: str) -> Any:
    for item in props:
        if str(item.get("name", "")) == name:
            return item.get("value")
    raise AssertionError(f"Property not found: {name}")


async def _run(client: GodotClient, helpers: dict[str, Any], paths: dict[str, str]) -> None:
    await helpers["wait_for_bridge_ready"](client)
    await helpers["assert_methods_present"](
        client,
        {
            "scene.open",
            "scene.new",
            "scene.save",
            "scene.save_as",
            "scene.close_all",
            "scene.find_nodes",
            "node.add",
            "node.set_property",
            "node.get_properties",
        },
    )

    scene_path = paths["scene_roundtrip"]
    node_name = f"RoundtripNode_{int(time.time())}"

    await helpers["open_or_create_temp_scene"](client, scene_path)
    added = await client.call(
        "node.add",
        {"parent_path": ".", "type": "Node", "name": node_name, "properties": {}},
    )
    node_path = str(added.get("path", ""))
    assert node_path, "node.add did not return path."

    updated = await client.call(
        "node.set_property",
        {"node_path": node_path, "property": "process_priority", "value": 7},
    )
    assert str(updated.get("property", "")) == "process_priority"

    saved = await client.call("scene.save", {"path": scene_path})
    assert str(saved.get("saved", "")) == scene_path

    await client.call("scene.close_all")
    reopened = await client.call("scene.open", {"path": scene_path})
    assert str(reopened.get("opened", "")) == scene_path

    found = await client.call("scene.find_nodes", {"name_contains": node_name, "max_results": 20})
    matches = found.get("matches", [])
    assert matches, f"Node not found after reopen: {node_name}"
    found_path = str(matches[0].get("path", ""))
    assert found_path

    props_result = await client.call("node.get_properties", {"node_path": found_path})
    props = props_result.get("properties", [])
    assert _property_value(props, "process_priority") == 7


def test_live_scene_open_add_set_save_reopen(
    client: GodotClient,
    live_helpers: dict[str, Any],
    temp_paths: dict[str, str],
) -> None:
    asyncio.run(_run(client, live_helpers, temp_paths))

