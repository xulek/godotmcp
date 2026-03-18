from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from server.godot_client import GodotClient, GodotRPCError


pytestmark = pytest.mark.integration


async def _create_scene_with_node(client: GodotClient, scene_path: str, node_name: str) -> None:
    await client.call("scene.new")
    added = await client.call(
        "node.add",
        {"parent_path": ".", "type": "Node", "name": node_name, "properties": {}},
    )
    assert str(added.get("path", ""))
    saved = await client.call("scene.save_as", {"path": scene_path})
    assert str(saved.get("saved", "")) == scene_path


async def _run_instances_replace_flow(client: GodotClient, helpers: dict[str, Any]) -> None:
    await helpers["wait_for_bridge_ready"](client)
    await helpers["assert_methods_present"](
        client,
        {
            "scene.new",
            "scene.open",
            "scene.save",
            "scene.save_as",
            "scene.instantiate",
            "scene.instances.list",
            "scene.instances.replace",
            "scene.paths.normalize",
            "scene.dependencies.list",
        },
    )

    stamp = int(time.time())
    source_scene = f"res://.mcp_test/expand_source_{stamp}.tscn"
    replacement_scene = f"res://.mcp_test/expand_replacement_{stamp}.tscn"
    main_scene = f"res://.mcp_test/expand_main_{stamp}.tscn"

    await _create_scene_with_node(client, source_scene, f"SourceMarker_{stamp}")
    await _create_scene_with_node(client, replacement_scene, f"ReplacementMarker_{stamp}")

    await client.call("scene.new")
    first = await client.call(
        "scene.instantiate",
        {"scene_path": source_scene, "parent_path": ".", "instance_name": f"SrcInstA_{stamp}"},
    )
    second = await client.call(
        "scene.instantiate",
        {"scene_path": source_scene, "parent_path": ".", "instance_name": f"SrcInstB_{stamp}"},
    )
    assert str(first.get("path", ""))
    assert str(second.get("path", ""))
    saved_main = await client.call("scene.save_as", {"path": main_scene})
    assert str(saved_main.get("saved", "")) == main_scene

    listed_before = await client.call(
        "scene.instances.list",
        {"parent_path": ".", "filter_scene_path": source_scene},
    )
    assert int(listed_before.get("count", 0)) >= 2

    dry_run = await client.call(
        "scene.instances.replace",
        {
            "target_scene_path": source_scene,
            "replacement_scene_path": replacement_scene,
            "parent_path": ".",
            "dry_run": True,
        },
    )
    assert dry_run.get("dry_run") is True
    assert int(dry_run.get("count", 0)) >= 2
    assert int(dry_run.get("replaced_count", 0)) == 0

    with pytest.raises(GodotRPCError) as exc:
        await client.call(
            "scene.instances.replace",
            {
                "target_scene_path": source_scene,
                "replacement_scene_path": replacement_scene,
                "parent_path": ".",
                "dry_run": False,
            },
        )
    assert exc.value.code == -32030

    replaced = await client.call(
        "scene.instances.replace",
        {
            "target_scene_path": source_scene,
            "replacement_scene_path": replacement_scene,
            "parent_path": ".",
            "dry_run": False,
            "__confirmed": True,
        },
    )
    assert int(replaced.get("replaced_count", 0)) >= 2
    assert int(replaced.get("failed_count", 0)) == 0

    listed_source_after = await client.call(
        "scene.instances.list",
        {"parent_path": ".", "filter_scene_path": source_scene},
    )
    assert int(listed_source_after.get("count", 0)) == 0

    listed_replacement_after = await client.call(
        "scene.instances.list",
        {"parent_path": ".", "filter_scene_path": replacement_scene},
    )
    assert int(listed_replacement_after.get("count", 0)) >= 2

    saved = await client.call("scene.save", {"path": main_scene})
    assert str(saved.get("saved", "")) == main_scene
    reopened = await client.call("scene.open", {"path": main_scene})
    assert str(reopened.get("opened", "")) == main_scene

    dependencies = await client.call("scene.dependencies.list", {"scene_path": main_scene})
    assert str(dependencies.get("scene_path", "")) == main_scene
    assert isinstance(dependencies.get("dependencies", []), list)

    normalized = await client.call("scene.paths.normalize", {"dry_run": True})
    assert "updated_count" in normalized
    assert "failed_count" in normalized


async def _run_owners_repair_flow(client: GodotClient, helpers: dict[str, Any]) -> None:
    await helpers["wait_for_bridge_ready"](client)
    await helpers["assert_methods_present"](
        client,
        {
            "scene.new",
            "scene.save_as",
            "node.add",
            "node.call_method",
            "scene.owners.repair",
        },
    )

    stamp = int(time.time())
    owner_scene = f"res://.mcp_test/owners_repair_{stamp}.tscn"

    await client.call("scene.new")
    parent = await client.call(
        "node.add",
        {"parent_path": ".", "type": "Node", "name": f"OwnerParent_{stamp}", "properties": {}},
    )
    parent_path = str(parent.get("path", ""))
    assert parent_path

    child = await client.call(
        "node.add",
        {"parent_path": parent_path, "type": "Node", "name": f"OwnerChild_{stamp}", "properties": {}},
    )
    child_path = str(child.get("path", ""))
    assert child_path

    await client.call("node.call_method", {"node_path": child_path, "method": "set_owner", "args": [None]})
    saved_owner_scene = await client.call("scene.save_as", {"path": owner_scene})
    assert str(saved_owner_scene.get("saved", "")) == owner_scene

    dry_run = await client.call("scene.owners.repair", {"dry_run": True, "include_orphans": True})
    assert int(dry_run.get("planned_count", 0)) >= 1

    with pytest.raises(GodotRPCError) as exc:
        await client.call("scene.owners.repair", {"dry_run": False, "include_orphans": True})
    assert exc.value.code == -32030

    repaired = await client.call(
        "scene.owners.repair",
        {"dry_run": False, "include_orphans": True, "__confirmed": True},
    )
    assert int(repaired.get("fixed_count", 0)) >= 1
    repaired_paths = {str(item.get("path", "")) for item in repaired.get("items", [])}
    assert child_path in repaired_paths


def test_live_scene_instances_replace_and_dependency_contract(
    client: GodotClient,
    live_helpers: dict[str, Any],
) -> None:
    asyncio.run(_run_instances_replace_flow(client, live_helpers))


def test_live_scene_owner_repair_guard_and_apply(
    client: GodotClient,
    live_helpers: dict[str, Any],
) -> None:
    asyncio.run(_run_owners_repair_flow(client, live_helpers))

