from __future__ import annotations

import asyncio
from typing import Any

import pytest

from server import godot_mcp_server
from server.godot_client import GodotClient


pytestmark = pytest.mark.integration


async def _run(client: GodotClient, helpers: dict[str, Any]) -> None:
    await helpers["wait_for_bridge_ready"](client)
    await helpers["assert_methods_present"](
        client,
        {
            "runtime.observe_after_play",
            "runtime.debugger.snapshot",
            "runtime.errors.delta",
            "intent.suggest_payload",
        },
    )

    result = await godot_mcp_server._run_agentic_test_loop(
        safe_call=godot_mcp_server._safe_call,
        max_iterations=2,
        run_seconds=0.2,
        log_limit=80,
        capture_screenshot=False,
        include_intent_suggestions=True,
        stop_on_pass=False,
        baseline_name="integration_agentic_loop",
    )
    assert isinstance(result, dict)
    assert int(result.get("planned_iterations", 0)) == 2
    assert int(result.get("executed_iterations", 0)) >= 1
    assert str(result.get("final_verdict", "")) in {"pass", "warn", "fail", "error"}
    assert isinstance(result.get("iterations", []), list)
    assert isinstance(result.get("timeline", []), list)
    assert str(result.get("phase", "")) == "verify"


def test_live_agentic_test_loop(client: GodotClient, live_helpers: dict[str, Any]) -> None:
    asyncio.run(_run(client, live_helpers))

