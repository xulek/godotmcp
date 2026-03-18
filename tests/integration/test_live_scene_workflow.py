from __future__ import annotations

import asyncio
from typing import Any

import pytest

from server.godot_client import GodotClient


pytestmark = pytest.mark.integration

TEMP_SCENE_PATH = "res://mcp_live_workflow_scene.tscn"
INSTANCE_NAME = "MCP_ITest_Instance"


def _prop_value(props: list[dict[str, Any]], name: str) -> Any:
    for item in props:
        if str(item.get("name", "")) == name:
            return item.get("value")
    raise AssertionError(f"Property not found: {name}")


async def _run_live_scene_flow(client: GodotClient, helpers: dict[str, Any]) -> None:
    await helpers["wait_for_bridge_ready"](client)
    required = {
        "scene.new",
        "scene.save",
        "scene.save_as",
        "scene.open",
        "scene.close_all",
        "scene.instantiate",
        "scene.find_nodes",
        "node.batch_set_property",
        "node.get_properties",
        "project.get_main_scene",
    }
    await helpers["assert_methods_present"](client, required)

    main_scene_result = await client.call("project.get_main_scene")
    main_scene = str(main_scene_result.get("main_scene", ""))
    instantiate_source = ""
    if main_scene.startswith("res://") and main_scene.endswith(".tscn"):
        instantiate_source = main_scene
    else:
        listing = await client.call(
            "filesystem.list_dir",
            {"path": "res://", "recursive": True, "include_files": True, "include_dirs": False},
        )
        entries = listing.get("entries", [])
        scene_files = [
            str(item.get("path", ""))
            for item in entries
            if str(item.get("path", "")).endswith(".tscn")
        ]
        scene_files = [path for path in scene_files if path != TEMP_SCENE_PATH]
        assert scene_files, (
            "No .tscn files found in project. "
            "Set application/run/main_scene to res://*.tscn or add at least one scene."
        )
        instantiate_source = scene_files[0]

    await client.call("scene.close_all")
    await client.call("scene.new")
    save_as = await client.call("scene.save_as", {"path": TEMP_SCENE_PATH})
    assert str(save_as.get("saved", "")) == TEMP_SCENE_PATH

    created = await client.call(
        "scene.instantiate",
        {"scene_path": instantiate_source, "parent_path": ".", "instance_name": INSTANCE_NAME},
    )
    instance_path = str(created.get("path", ""))
    assert instance_path, "scene.instantiate did not return instance path."

    batch = await client.call(
        "node.batch_set_property",
        {
            "node_path": instance_path,
            "properties": {"process_priority": 11, "process_mode": 0},
        },
    )
    assert int(batch.get("count", 0)) >= 2

    save = await client.call("scene.save")
    assert str(save.get("saved", "")) == TEMP_SCENE_PATH

    await client.call("scene.close_all")
    reopened = await client.call("scene.open", {"path": TEMP_SCENE_PATH})
    assert str(reopened.get("opened", "")) == TEMP_SCENE_PATH

    found = await client.call("scene.find_nodes", {"name_contains": INSTANCE_NAME, "max_results": 25})
    matches = found.get("matches", [])
    assert matches, "Instantiated node was not found after reopen."
    first_path = str(matches[0].get("path", ""))
    assert first_path, "scene.find_nodes returned empty node path."

    props_result = await client.call("node.get_properties", {"node_path": first_path})
    props = props_result.get("properties", [])
    assert _prop_value(props, "process_priority") == 11
    assert _prop_value(props, "process_mode") == 0

    await client.call("scene.close_all")


def test_live_scene_instantiate_batch_update_save_reopen(client: GodotClient, live_helpers: dict[str, Any]) -> None:
    asyncio.run(_run_live_scene_flow(client, live_helpers))
