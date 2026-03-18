from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from server.godot_client import GodotClient


pytestmark = pytest.mark.integration


async def _run(client: GodotClient, helpers: dict[str, Any], paths: dict[str, str]) -> None:
    await helpers["wait_for_bridge_ready"](client)
    await helpers["assert_methods_present"](
        client,
        {
            "scene.open",
            "scene.save",
            "scene.close_all",
            "node.add",
            "script.create",
            "script.attach",
            "script.get_text",
            "project.play",
            "project.stop",
            "diagnostics.get_errors",
            "diagnostics.get_warnings",
        },
    )

    scene_path = paths["scene_script"]
    script_path = paths["script"]
    node_name = f"ScriptTarget_{int(time.time())}"

    await helpers["open_or_create_temp_scene"](client, scene_path)
    added = await client.call(
        "node.add",
        {"parent_path": ".", "type": "Node", "name": node_name, "properties": {}},
    )
    node_path = str(added.get("path", ""))
    assert node_path

    script_created = await client.call(
        "script.create",
        {"path": script_path, "template": "node", "class_name": "LiveFlowScript"},
    )
    assert str(script_created.get("created", "")) == script_path

    script_read = await client.call("script.get_text", {"path": script_path})
    content = str(script_read.get("content", ""))
    assert "class_name LiveFlowScript" in content

    attached = await client.call("script.attach", {"node_path": node_path, "script_path": script_path})
    assert str(attached.get("script_path", "")) == script_path

    saved = await client.call("scene.save", {"path": scene_path})
    assert str(saved.get("saved", "")) == scene_path

    played = await client.call("project.play")
    assert "playing" in played
    await asyncio.sleep(0.4)
    stopped = await client.call("project.stop")
    assert "playing" in stopped

    errors = await client.call("diagnostics.get_errors", {"limit": 50})
    warnings = await client.call("diagnostics.get_warnings", {"limit": 50})
    assert isinstance(errors.get("items", []), list)
    assert isinstance(warnings.get("items", []), list)


def test_live_script_create_attach_play_stop(
    client: GodotClient,
    live_helpers: dict[str, Any],
    temp_paths: dict[str, str],
) -> None:
    asyncio.run(_run(client, live_helpers, temp_paths))

