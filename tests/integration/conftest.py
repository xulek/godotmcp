from __future__ import annotations

import asyncio
import os
import time
from typing import Any

import pytest

from server.godot_client import GodotClient, GodotRPCError, GodotTransportError


RUN_INTEGRATION = os.getenv("GODOT_MCP_RUN_INTEGRATION", "0").lower() in {"1", "true", "yes"}
GODOT_WS_URL = os.getenv("GODOT_WS_URL", "ws://127.0.0.1:49631")
TEMP_ROOT = "res://.mcp_test"

def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "integration: requires running Godot editor with MCP bridge enabled")


@pytest.fixture(scope="session")
def integration_enabled() -> None:
    if not RUN_INTEGRATION:
        pytest.skip("Set GODOT_MCP_RUN_INTEGRATION=1 to run live integration tests.")


@pytest.fixture
def client(integration_enabled: None) -> GodotClient:
    del integration_enabled
    return GodotClient(url=GODOT_WS_URL, timeout_seconds=10.0, max_retries=1, capabilities_ttl_seconds=0)


@pytest.fixture
def temp_paths() -> dict[str, str]:
    return {
        "root": TEMP_ROOT,
        "scene_roundtrip": f"{TEMP_ROOT}/scene_roundtrip.tscn",
        "scene_script": f"{TEMP_ROOT}/scene_script_flow.tscn",
        "scene_batch": f"{TEMP_ROOT}/scene_batch_flow.tscn",
        "script": f"{TEMP_ROOT}/scripts/live_flow_script.gd",
        "file_a": f"{TEMP_ROOT}/files/a.txt",
        "file_b": f"{TEMP_ROOT}/files/b.txt",
    }


async def wait_for_bridge_ready(client: GodotClient, timeout_seconds: float = 30.0) -> None:
    deadline = time.time() + timeout_seconds
    last_error: Exception | None = None
    while time.time() < deadline:
        try:
            await client.call("health.ping")
            await client.call("capabilities.get")
            return
        except Exception as exc:  # pragma: no cover - depends on local runtime
            last_error = exc
            await asyncio.sleep(0.5)
    raise AssertionError(f"Bridge is not ready after {timeout_seconds}s: {last_error}")


async def assert_methods_present(client: GodotClient, required_methods: set[str]) -> None:
    caps = await client.call("capabilities.get")
    methods = set(caps.get("supported_methods", [])) if isinstance(caps, dict) else set()
    missing = sorted(required_methods - methods)
    assert not missing, f"Bridge missing required methods: {missing}"


async def open_or_create_temp_scene(client: GodotClient, scene_path: str) -> None:
    try:
        opened = await client.call("scene.open", {"path": scene_path})
        if opened.get("opened") == scene_path:
            return
    except GodotRPCError:
        pass
    await client.call("scene.new")
    saved = await client.call("scene.save_as", {"path": scene_path})
    assert str(saved.get("saved", "")) == scene_path
    reopened = await client.call("scene.open", {"path": scene_path})
    assert str(reopened.get("opened", "")) == scene_path


async def cleanup_temp_artifacts(client: GodotClient) -> None:
    try:
        await client.call("project.stop")
    except Exception:
        pass
    try:
        await client.call("scene.close_all")
    except (GodotTransportError, RuntimeError):
        pass


@pytest.fixture(autouse=True)
def _cleanup_after_each_test(client: GodotClient) -> None:
    yield
    asyncio.run(cleanup_temp_artifacts(client))


@pytest.fixture
def live_helpers() -> dict[str, Any]:
    return {
        "wait_for_bridge_ready": wait_for_bridge_ready,
        "assert_methods_present": assert_methods_present,
        "open_or_create_temp_scene": open_or_create_temp_scene,
        "cleanup_temp_artifacts": cleanup_temp_artifacts,
    }
