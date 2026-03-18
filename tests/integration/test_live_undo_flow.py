from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from server.godot_client import GodotClient, GodotRPCError


pytestmark = pytest.mark.integration


def _prop_value(props: list[dict[str, Any]], name: str) -> Any:
    for item in props:
        if str(item.get("name", "")) == name:
            return item.get("value")
    raise AssertionError(f"Property not found: {name}")


async def _run(client: GodotClient, helpers: dict[str, Any], paths: dict[str, str]) -> None:
    await helpers["wait_for_bridge_ready"](client)
    await helpers["assert_methods_present"](
        client,
        {
            "undo.begin_action",
            "undo.commit",
            "undo.rollback",
            "node.add",
            "node.set_property",
            "node.get_properties",
            "scene.open",
            "scene.save",
            "scene.find_nodes",
        },
    )

    scene_path = paths["scene_batch"]
    rollback_node = f"UndoRollbackNode_{int(time.time())}"
    commit_node = f"UndoCommitNode_{int(time.time())}"

    await helpers["open_or_create_temp_scene"](client, scene_path)

    begun = await client.call("undo.begin_action", {"name": "integration_rollback"})
    assert begun.get("action_open") is True

    added_rollback = await client.call(
        "node.add",
        {"parent_path": ".", "type": "Node", "name": rollback_node, "properties": {}},
    )
    rollback_path = str(added_rollback.get("path", ""))
    assert rollback_path

    updated_rollback = await client.call(
        "node.set_property",
        {"node_path": rollback_path, "property": "process_priority", "value": 99},
    )
    assert updated_rollback.get("property") == "process_priority"

    saved_rollback = await client.call("scene.save", {"path": scene_path})
    assert str(saved_rollback.get("saved", "")) == scene_path

    with pytest.raises(GodotRPCError) as exc:
        await client.call("undo.rollback")
    assert exc.value.code == -32030

    rolled_back = await client.call("undo.rollback", {"__confirmed": True})
    assert rolled_back.get("rolled_back") is True

    reopened_after_rollback = await client.call("scene.open", {"path": scene_path})
    assert str(reopened_after_rollback.get("opened", "")) == scene_path

    rollback_found = await client.call("scene.find_nodes", {"name_contains": rollback_node, "max_results": 10})
    assert rollback_found.get("matches", []) == []

    begun_commit = await client.call("undo.begin_action", {"name": "integration_commit"})
    assert begun_commit.get("action_open") is True

    added_commit = await client.call(
        "node.add",
        {"parent_path": ".", "type": "Node", "name": commit_node, "properties": {}},
    )
    commit_path = str(added_commit.get("path", ""))
    assert commit_path

    updated_commit = await client.call(
        "node.set_property",
        {"node_path": commit_path, "property": "process_priority", "value": 17},
    )
    assert updated_commit.get("property") == "process_priority"

    saved_commit = await client.call("scene.save", {"path": scene_path})
    assert str(saved_commit.get("saved", "")) == scene_path

    committed = await client.call("undo.commit")
    assert committed.get("committed") is True

    await client.call("scene.close_all")
    reopened_after_commit = await client.call("scene.open", {"path": scene_path})
    assert str(reopened_after_commit.get("opened", "")) == scene_path

    commit_found = await client.call("scene.find_nodes", {"name_contains": commit_node, "max_results": 10})
    commit_matches = commit_found.get("matches", [])
    assert commit_matches
    commit_found_path = str(commit_matches[0].get("path", ""))
    props = await client.call("node.get_properties", {"node_path": commit_found_path})
    assert _prop_value(props.get("properties", []), "process_priority") == 17


def test_live_undo_rollback_and_commit(
    client: GodotClient,
    live_helpers: dict[str, Any],
    temp_paths: dict[str, str],
) -> None:
    asyncio.run(_run(client, live_helpers, temp_paths))

