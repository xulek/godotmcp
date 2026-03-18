from __future__ import annotations

import asyncio
from typing import Any

import pytest

from server.godot_client import GodotClient


pytestmark = pytest.mark.integration


async def _run(client: GodotClient, helpers: dict[str, Any]) -> None:
    await helpers["wait_for_bridge_ready"](client)
    await helpers["assert_methods_present"](
        client,
        {
            "project.play",
            "project.stop",
            "screenshot.capture_editor",
            "screenshot.capture_game",
            "runtime.logs.tail",
            "runtime.logs.stream",
            "runtime.logs.parse_errors",
            "runtime.debugger.snapshot",
            "runtime.errors.delta",
            "session.auto_capture.get",
            "session.auto_capture.set",
            "assets.images.search",
            "assets.images.preview",
            "intent.suggest_payload",
            "runtime.observe_after_play",
        },
    )

    editor_capture = await client.call("screenshot.capture_editor", {"format": "png"})
    assert str(editor_capture.get("path", "")).endswith(".png")
    assert int(editor_capture.get("width", 0)) > 0
    assert int(editor_capture.get("height", 0)) > 0

    logs = await client.call("runtime.logs.tail", {"limit": 40, "level": "all"})
    assert isinstance(logs.get("items", []), list)
    assert int(logs.get("line_count", 0)) >= 0

    parsed = await client.call("runtime.logs.parse_errors", {"limit": 40})
    assert isinstance(parsed.get("items", []), list)
    assert int(parsed.get("count", 0)) >= 0

    stream_1 = await client.call("runtime.logs.stream", {"cursor": 0, "level": "all", "limit": 20})
    assert isinstance(stream_1.get("items", []), list)
    cursor_1 = int(stream_1.get("cursor", 0))
    assert cursor_1 >= 0

    stream_2 = await client.call(
        "runtime.logs.stream",
        {
            "cursor": cursor_1,
            "source_file": str(stream_1.get("source_file", "")),
            "level": "all",
            "limit": 20,
        },
    )
    assert isinstance(stream_2.get("items", []), list)

    snapshot = await client.call("runtime.debugger.snapshot", {"limit": 40})
    assert isinstance(snapshot.get("runtime", {}), dict)
    assert isinstance(snapshot.get("bridge_errors", []), list)
    assert isinstance(snapshot.get("bridge_warnings", []), list)

    delta_reset = await client.call("runtime.errors.delta", {"baseline": "live_runtime_observability", "reset": True})
    assert delta_reset.get("baseline_updated") is True
    delta_next = await client.call(
        "runtime.errors.delta",
        {"baseline": "live_runtime_observability", "update_baseline": False},
    )
    assert delta_next.get("has_previous") is True
    assert isinstance(delta_next.get("delta", {}), dict)

    auto_capture_before = await client.call("session.auto_capture.get")
    assert isinstance(auto_capture_before, dict)
    try:
        await client.call(
            "session.auto_capture.set",
            {
                "enabled": True,
                "mode": "editor",
                "format": "png",
            },
        )
        auto_capture_after = await client.call("session.auto_capture.get")
        assert auto_capture_after.get("enabled") is True
        assert str(auto_capture_after.get("mode", "")) == "editor"

        observed = await client.call(
            "runtime.observe_after_play",
            {"run_seconds": 0.3, "log_limit": 60},
        )
        assert str(observed.get("verdict", "")) in {"pass", "warn", "fail"}
        assert "logs" in observed
        assert "parse_errors" in observed
        assert observed.get("capture_screenshot") is True
        assert "screenshot" in observed

        observed_override = await client.call(
            "runtime.observe_after_play",
            {"run_seconds": 0.2, "capture_screenshot": False, "log_limit": 40},
        )
        assert observed_override.get("capture_screenshot") is False
    finally:
        await client.call("session.auto_capture.set", auto_capture_before)

    image_search = await client.call("assets.images.search", {"limit": 20})
    image_items = image_search.get("items", [])
    assert isinstance(image_items, list)
    if image_items:
        first_path = str(image_items[0].get("path", ""))
        if first_path:
            preview = await client.call("assets.images.preview", {"path": first_path})
            assert str(preview.get("path", "")) == first_path
            if bool(preview.get("previewable", True)):
                assert int(preview.get("width", 0)) >= 0
                assert int(preview.get("height", 0)) >= 0

    suggested = await client.call("intent.suggest_payload", {"intent": "add node to current scene"})
    assert int(suggested.get("count", 0)) >= 1
    assert isinstance(suggested.get("suggestions", []), list)


def test_live_runtime_observability(client: GodotClient, live_helpers: dict[str, Any]) -> None:
    asyncio.run(_run(client, live_helpers))
