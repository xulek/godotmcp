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
            "scene.new",
            "node.add",
            "editor.ui.get_layout_state",
            "editor.ui.focus_panel",
            "editor.selection.get_details",
            "inspector.schema.get_filtered",
            "inspector.values.patch_preview",
            "inspector.batch.apply",
            "inspector.preset.capture",
            "inspector.preset.apply",
            "inspector.values.get",
        },
    )

    await client.call("scene.new")
    stamp = int(time.time())
    n1 = await client.call("node.add", {"parent_path": ".", "type": "Node", "name": f"UIBatchA_{stamp}", "properties": {}})
    n2 = await client.call("node.add", {"parent_path": ".", "type": "Node", "name": f"UIBatchB_{stamp}", "properties": {}})
    node_path_a = str(n1.get("path", ""))
    node_path_b = str(n2.get("path", ""))
    assert node_path_a and node_path_b

    ui_state = await client.call("editor.ui.get_layout_state")
    assert "active_panel" in ui_state
    assert isinstance(ui_state.get("selected_nodes", []), list)

    # Focus can be layout-dependent; allow context/editor-busy failures but reject unknown failures.
    try:
        focus = await client.call("editor.ui.focus_panel", {"panel": "inspector"})
        assert focus.get("focused") is True
    except GodotRPCError as exc:
        assert exc.code in {-32040, -32010}

    await client.call("editor.select_node", {"node_path": node_path_a})
    details = await client.call("editor.selection.get_details")
    items = details.get("items", [])
    assert any(str(item.get("path", "")) == node_path_a for item in items)

    filtered_schema = await client.call(
        "inspector.schema.get_filtered",
        {"node_path": node_path_a, "contains": "process_priority"},
    )
    assert int(filtered_schema.get("count", 0)) >= 1

    preview = await client.call(
        "inspector.values.patch_preview",
        {"node_path": node_path_a, "patches": [{"path": "process_priority", "value": 21}], "atomic": True},
    )
    assert int(preview.get("valid_count", 0)) >= 1
    assert int(preview.get("would_change_count", 0)) >= 1

    dry_batch = await client.call(
        "inspector.batch.apply",
        {
            "node_paths": [node_path_a, node_path_b],
            "patches": [{"path": "process_priority", "value": 21}],
            "atomic": True,
            "dry_run": True,
        },
    )
    assert dry_batch.get("dry_run") is True
    assert int(dry_batch.get("target_count", 0)) == 2

    with pytest.raises(GodotRPCError) as exc:
        await client.call(
            "inspector.batch.apply",
            {
                "node_paths": [node_path_a, node_path_b],
                "patches": [{"path": "process_priority", "value": 21}],
                "atomic": True,
                "dry_run": False,
            },
        )
    assert exc.value.code == -32030

    apply_batch = await client.call(
        "inspector.batch.apply",
        {
            "node_paths": [node_path_a, node_path_b],
            "patches": [{"path": "process_priority", "value": 21}],
            "atomic": True,
            "dry_run": False,
            "__confirmed": True,
        },
    )
    assert int(apply_batch.get("target_count", 0)) == 2

    values_a = await client.call("inspector.values.get", {"node_path": node_path_a, "properties": ["process_priority"]})
    values_b = await client.call("inspector.values.get", {"node_path": node_path_b, "properties": ["process_priority"]})
    assert int(values_a.get("values", {}).get("process_priority", 0)) == 21
    assert int(values_b.get("values", {}).get("process_priority", 0)) == 21

    preset = await client.call("inspector.preset.capture", {"node_path": node_path_a, "properties": ["process_priority"]})
    assert int(preset.get("properties_count", 0)) == 1

    apply_preset_dry = await client.call(
        "inspector.preset.apply",
        {
            "node_paths": [node_path_b],
            "preset": preset,
            "atomic": True,
            "dry_run": True,
        },
    )
    assert apply_preset_dry.get("dry_run") is True

    with pytest.raises(GodotRPCError) as exc2:
        await client.call(
            "inspector.preset.apply",
            {
                "node_paths": [node_path_b],
                "preset": preset,
                "atomic": True,
                "dry_run": False,
            },
        )
    assert exc2.value.code == -32030

    apply_preset = await client.call(
        "inspector.preset.apply",
        {
            "node_paths": [node_path_b],
            "preset": preset,
            "atomic": True,
            "dry_run": False,
            "__confirmed": True,
        },
    )
    assert int(apply_preset.get("target_count", 0)) == 1


def test_live_ui_inspector_deep(client: GodotClient, live_helpers: dict[str, Any]) -> None:
    asyncio.run(_run(client, live_helpers))

