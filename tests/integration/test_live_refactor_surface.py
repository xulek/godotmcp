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
            "scene.save_as",
            "node.add",
            "script.create",
            "script.attach",
            "script.get_text",
            "inspector.schema.get",
            "inspector.values.get",
            "inspector.values.patch",
            "inspector.values.diff",
            "script.ast.find_symbols",
            "script.refactor.rename_symbol",
            "script.refactor.add_method_stub",
            "script.refactor.organize_regions",
            "resource.dependencies.graph",
            "resource.references.find",
            "resource.replace_path",
            "resource.batch_replace_paths",
            "resource.orphans.find",
            "resource.duplicate",
            "resource.move",
            "resource.rename",
        },
    )

    stamp = int(time.time())
    scene_path = f"res://.mcp_test/refactor_scene_{stamp}.tscn"
    script_path = f"res://.mcp_test/scripts/refactor_surface_{stamp}.gd"
    duplicate_scene_path = f"res://.mcp_test/refactor_scene_copy_{stamp}.tscn"

    await client.call("scene.new")
    added = await client.call(
        "node.add",
        {"parent_path": ".", "type": "Node", "name": f"RefactorNode_{stamp}", "properties": {}},
    )
    node_path = str(added.get("path", ""))
    assert node_path

    created_script = await client.call(
        "script.create",
        {"path": script_path, "template": "node", "class_name": f"RefactorClass{stamp}"},
    )
    assert str(created_script.get("created", "")) == script_path

    script_text = "extends Node\n\nclass_name RefactorClass\n\nvar health := 10\n\nfunc _ready() -> void:\n\tprint(health)\n"
    await client.call("script.set_text", {"path": script_path, "content": script_text, "__confirmed": True})

    attached = await client.call("script.attach", {"node_path": node_path, "script_path": script_path})
    assert str(attached.get("script_path", "")) == script_path

    saved = await client.call("scene.save_as", {"path": scene_path})
    assert str(saved.get("saved", "")) == scene_path

    schema = await client.call("inspector.schema.get", {"node_path": node_path})
    assert int(schema.get("count", 0)) > 0

    values = await client.call("inspector.values.get", {"node_path": node_path, "properties": ["process_priority"]})
    assert "process_priority" in values.get("values", {})

    patched = await client.call(
        "inspector.values.patch",
        {"node_path": node_path, "patches": [{"path": "process_priority", "value": 13}], "atomic": True},
    )
    assert int(patched.get("applied_count", 0)) == 1

    diff = await client.call(
        "inspector.values.diff",
        {"node_path": node_path, "values": {"process_priority": 13}},
    )
    assert int(diff.get("changed_count", 0)) == 0
    assert int(diff.get("unchanged_count", 0)) >= 1

    symbols = await client.call("script.ast.find_symbols", {"path": script_path})
    assert int(symbols.get("count", 0)) >= 2

    dry_rename = await client.call(
        "script.refactor.rename_symbol",
        {
            "old_name": "health",
            "new_name": "hp",
            "paths": [script_path],
            "dry_run": True,
            "whole_word": True,
        },
    )
    assert int(dry_rename.get("changed_files", 0)) >= 1

    with pytest.raises(GodotRPCError) as exc:
        await client.call(
            "script.refactor.rename_symbol",
            {
                "old_name": "health",
                "new_name": "hp",
                "paths": [script_path],
                "dry_run": False,
                "whole_word": True,
            },
        )
    assert exc.value.code == -32030

    renamed = await client.call(
        "script.refactor.rename_symbol",
        {
            "old_name": "health",
            "new_name": "hp",
            "paths": [script_path],
            "dry_run": False,
            "whole_word": True,
            "__confirmed": True,
        },
    )
    assert int(renamed.get("changed_files", 0)) >= 1

    text_after_rename = await client.call("script.get_text", {"path": script_path})
    content_after_rename = str(text_after_rename.get("content", ""))
    assert "hp" in content_after_rename

    added_stub = await client.call(
        "script.refactor.add_method_stub",
        {"path": script_path, "method_name": "compute_score", "args": ["value"], "body_lines": ["return value"]},
    )
    assert added_stub.get("added") is True or added_stub.get("reason") == "already_exists"

    organized_preview = await client.call("script.refactor.organize_regions", {"path": script_path, "dry_run": True})
    assert "changed" in organized_preview

    dep_graph = await client.call("resource.dependencies.graph", {"root_path": scene_path, "max_depth": 2})
    assert int(dep_graph.get("node_count", 0)) >= 1

    refs = await client.call(
        "resource.references.find",
        {"target_path": script_path, "root_path": "res://.mcp_test", "max_results": 100},
    )
    assert int(refs.get("count", 0)) >= 1

    replace_preview = await client.call(
        "resource.replace_path",
        {
            "file_path": scene_path,
            "old_path": script_path,
            "new_path": "res://.mcp_test/scripts/non_existing_target.gd",
            "dry_run": True,
        },
    )
    assert "occurrences" in replace_preview

    batch_preview = await client.call(
        "resource.batch_replace_paths",
        {
            "root_path": "res://.mcp_test",
            "dry_run": True,
            "replacements": [{"old_path": script_path, "new_path": "res://.mcp_test/scripts/non_existing_target.gd"}],
        },
    )
    assert int(batch_preview.get("replacement_count", 0)) == 1

    dup_preview = await client.call(
        "resource.duplicate",
        {"source_path": scene_path, "target_path": duplicate_scene_path, "dry_run": True},
    )
    assert dup_preview.get("dry_run") is True

    move_preview = await client.call(
        "resource.move",
        {
            "source_path": script_path,
            "target_path": f"res://.mcp_test/scripts/refactor_surface_moved_{stamp}.gd",
            "dry_run": True,
        },
    )
    assert move_preview.get("dry_run") is True

    rename_preview = await client.call(
        "resource.rename",
        {"source_path": script_path, "new_name": f"refactor_surface_renamed_{stamp}.gd", "dry_run": True},
    )
    assert rename_preview.get("dry_run") is True

    orphans = await client.call("resource.orphans.find", {"root_path": "res://.mcp_test", "max_results": 500})
    assert "items" in orphans


def test_live_refactor_surface(client: GodotClient, live_helpers: dict[str, Any]) -> None:
    asyncio.run(_run(client, live_helpers))

