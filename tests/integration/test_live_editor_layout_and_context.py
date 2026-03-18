from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from server.godot_client import GodotClient, GodotRPCError


pytestmark = pytest.mark.integration


async def _run(client: GodotClient, helpers: dict[str, Any]) -> None:
    await helpers["wait_for_bridge_ready"](client)
    await helpers["assert_methods_present"](
        client,
        {
            "editor.docks.layout.get",
            "editor.docks.layout.set",
            "editor.inspector.batch_edit",
            "editor.context.snapshot",
            "scene.new",
            "node.add",
            "editor.select_node",
            "inspector.values.get",
        },
    )

    await client.call("scene.new")
    stamp = int(time.time())
    n1 = await client.call("node.add", {"parent_path": ".", "type": "Node", "name": f"UILayoutA_{stamp}", "properties": {}})
    n2 = await client.call("node.add", {"parent_path": ".", "type": "Node", "name": f"UILayoutB_{stamp}", "properties": {}})
    node_path_a = str(n1.get("path", ""))
    node_path_b = str(n2.get("path", ""))
    assert node_path_a and node_path_b

    layout = await client.call("editor.docks.layout.get", {})
    assert int(layout.get("layout_version", 0)) == 1
    assert isinstance(layout.get("layout", {}), dict)
    assert isinstance(layout.get("layout", {}).get("panels", []), list)

    set_dry = await client.call(
        "editor.docks.layout.set",
        {"layout": layout.get("layout", {}), "strict": False, "dry_run": True},
    )
    assert set_dry.get("dry_run") is True

    with pytest.raises(GodotRPCError) as layout_guard:
        await client.call(
            "editor.docks.layout.set",
            {"layout": layout.get("layout", {}), "strict": False, "dry_run": False},
        )
    assert layout_guard.value.code == -32030

    set_confirmed = await client.call(
        "editor.docks.layout.set",
        {"layout": layout.get("layout", {}), "strict": False, "dry_run": False, "__confirmed": True},
    )
    assert "applied_count" in set_confirmed

    dry_batch = await client.call(
        "editor.inspector.batch_edit",
        {
            "node_paths": [node_path_a, node_path_b],
            "patches": [{"path": "process_priority", "value": 42}],
            "atomic": True,
            "validate_only": False,
            "dry_run": True,
            "include_before_after": True,
        },
    )
    assert dry_batch.get("dry_run") is True
    assert int(dry_batch.get("target_count", 0)) == 2

    with pytest.raises(GodotRPCError) as batch_guard:
        await client.call(
            "editor.inspector.batch_edit",
            {
                "node_paths": [node_path_a, node_path_b],
                "patches": [{"path": "process_priority", "value": 42}],
                "atomic": True,
                "validate_only": False,
                "dry_run": False,
            },
        )
    assert batch_guard.value.code == -32030

    applied_batch = await client.call(
        "editor.inspector.batch_edit",
        {
            "node_paths": [node_path_a, node_path_b],
            "patches": [{"path": "process_priority", "value": 42}],
            "atomic": True,
            "validate_only": False,
            "dry_run": False,
            "include_before_after": True,
            "__confirmed": True,
        },
    )
    assert int(applied_batch.get("changed_count", 0)) >= 1

    values_a = await client.call("inspector.values.get", {"node_path": node_path_a, "properties": ["process_priority"]})
    values_b = await client.call("inspector.values.get", {"node_path": node_path_b, "properties": ["process_priority"]})
    assert int(values_a.get("values", {}).get("process_priority", 0)) == 42
    assert int(values_b.get("values", {}).get("process_priority", 0)) == 42

    await client.call("editor.select_node", {"node_path": node_path_a})
    snapshot = await client.call(
        "editor.context.snapshot",
        {
            "include_layout": True,
            "include_inspector_schema": True,
            "include_recent_diagnostics": True,
            "diagnostics_limit": 20,
        },
    )
    assert isinstance(snapshot.get("editor_info", {}), dict)
    assert isinstance(snapshot.get("scene_context", {}), dict)
    assert isinstance(snapshot.get("selection", {}), dict)
    assert isinstance(snapshot.get("ui", {}), dict)
    assert isinstance(snapshot.get("undo", {}), dict)
    assert isinstance(snapshot.get("session", {}), dict)
    assert isinstance(snapshot.get("layout", {}), dict)
    assert isinstance(snapshot.get("diagnostics", {}), dict)


def test_live_editor_layout_and_context(client: GodotClient, live_helpers: dict[str, Any]) -> None:
    asyncio.run(_run(client, live_helpers))

