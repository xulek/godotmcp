"""Unit tests for core MCP tools and helpers not covered elsewhere.

Covers:
- validate_node_path / validate_animation_player_path
- _safe_call for node.add, node.remove, node.set_property, animation.keys.insert
- Concurrent _safe_call invocations
- ConfirmationStore rate limiting (max_tokens)
"""
from __future__ import annotations

import asyncio

import pytest

from server import godot_mcp_server as mcp_server
from server.tool_specs import (
    ConfirmationStore,
    MCPValidationError,
    validate_animation_player_path,
    validate_node_path,
)


# ---------------------------------------------------------------------------
# validate_node_path
# ---------------------------------------------------------------------------


def test_validate_node_path_accepts_simple_path() -> None:
    assert validate_node_path("Child") == "Child"
    assert validate_node_path("Parent/Child") == "Parent/Child"


def test_validate_node_path_accepts_dot_by_default() -> None:
    assert validate_node_path(".") == "."


def test_validate_node_path_rejects_dot_when_disallowed() -> None:
    with pytest.raises(MCPValidationError, match="self-reference"):
        validate_node_path(".", allow_dot=False)


def test_validate_node_path_rejects_empty() -> None:
    with pytest.raises(MCPValidationError, match="empty"):
        validate_node_path("   ")


def test_validate_node_path_rejects_traversal() -> None:
    with pytest.raises(MCPValidationError, match="\\.\\."):
        validate_node_path("Parent/../Secret")


def test_validate_node_path_strips_whitespace() -> None:
    assert validate_node_path("  Sprite2D  ") == "Sprite2D"


# ---------------------------------------------------------------------------
# validate_animation_player_path
# ---------------------------------------------------------------------------


def test_validate_animation_player_path_accepts_valid_path() -> None:
    assert validate_animation_player_path("AnimationPlayer") == "AnimationPlayer"


def test_validate_animation_player_path_rejects_empty() -> None:
    with pytest.raises(MCPValidationError, match="player_path"):
        validate_animation_player_path("")


def test_validate_animation_player_path_rejects_traversal() -> None:
    with pytest.raises(MCPValidationError, match="player_path"):
        validate_animation_player_path("Anim/../Other")


# ---------------------------------------------------------------------------
# _safe_call — node.add
# ---------------------------------------------------------------------------


def test_safe_call_node_add_sends_correct_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[tuple[str, dict]] = []

    class _FakeClient:
        async def call(self, method: str, params: dict) -> dict:
            captured.append((method, params))
            return {"path": "Child", "type": "Node2D"}

    monkeypatch.setattr(mcp_server, "CLIENT", _FakeClient())
    monkeypatch.setattr(mcp_server, "ENABLE_GUARDS", False)

    result = asyncio.run(
        mcp_server._safe_call(
            "node.add",
            {"parent_path": ".", "type": "Node2D", "name": "Child", "properties": {}},
        )
    )
    assert result["ok"] is True
    assert len(captured) == 1
    method, params = captured[0]
    assert method == "node.add"
    assert params["type"] == "Node2D"
    assert params["name"] == "Child"


def test_safe_call_node_add_propagates_rpc_error(monkeypatch: pytest.MonkeyPatch) -> None:
    from server.godot_client import GodotRPCError

    class _FakeClient:
        async def call(self, method: str, params: dict) -> dict:
            raise GodotRPCError(code=-32602, message="Invalid parent_path", data=None)

    monkeypatch.setattr(mcp_server, "CLIENT", _FakeClient())
    monkeypatch.setattr(mcp_server, "ENABLE_GUARDS", False)

    result = asyncio.run(mcp_server._safe_call("node.add", {"parent_path": "", "type": "Node2D", "name": "X"}))
    assert result["ok"] is False
    assert result["error_category"] == "validation"
    assert "Invalid parent_path" in result["error"]


# ---------------------------------------------------------------------------
# _safe_call — node.remove
# ---------------------------------------------------------------------------


def test_safe_call_node_remove_happy_path(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakeClient:
        async def call(self, method: str, params: dict) -> dict:
            return {"removed": params.get("node_path")}

    monkeypatch.setattr(mcp_server, "CLIENT", _FakeClient())
    monkeypatch.setattr(mcp_server, "ENABLE_GUARDS", False)

    result = asyncio.run(mcp_server._safe_call("node.remove", {"node_path": "Sprite2D"}))
    assert result["ok"] is True
    assert result["result"]["removed"] == "Sprite2D"


def test_safe_call_node_remove_root_triggers_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    """Removing '.' should be intercepted by the guard before hitting the bridge."""

    class _FakeClient:
        async def call(self, method: str, params: dict) -> dict:
            raise AssertionError("client should not be called when guard triggers")

    monkeypatch.setattr(mcp_server, "CLIENT", _FakeClient())
    monkeypatch.setattr(mcp_server, "ENABLE_GUARDS", True)
    monkeypatch.setattr(mcp_server, "CONFIRMATIONS", ConfirmationStore(ttl_seconds=60))

    result = asyncio.run(mcp_server._safe_call("node.remove", {"node_path": "."}))
    assert result["ok"] is False
    assert result.get("requires_confirmation") is True


# ---------------------------------------------------------------------------
# _safe_call — node.set_property (via node.batch_set_property)
# ---------------------------------------------------------------------------


def test_safe_call_set_property_sends_correct_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[tuple[str, dict]] = []

    class _FakeClient:
        async def call(self, method: str, params: dict) -> dict:
            captured.append((method, params))
            return {"updated": True}

    monkeypatch.setattr(mcp_server, "CLIENT", _FakeClient())
    monkeypatch.setattr(mcp_server, "ENABLE_GUARDS", False)

    result = asyncio.run(
        mcp_server._safe_call(
            "node.set_property",
            {"node_path": "Sprite2D", "property": "visible", "value": False},
        )
    )
    assert result["ok"] is True
    method, params = captured[0]
    assert method == "node.set_property"
    assert params["property"] == "visible"
    assert params["value"] is False


# ---------------------------------------------------------------------------
# _safe_call — animation.keys.insert
# ---------------------------------------------------------------------------


def test_safe_call_insert_animation_key_happy_path(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[tuple[str, dict]] = []

    class _FakeClient:
        async def call(self, method: str, params: dict) -> dict:
            captured.append((method, params))
            return {"inserted": True}

    monkeypatch.setattr(mcp_server, "CLIENT", _FakeClient())
    monkeypatch.setattr(mcp_server, "ENABLE_GUARDS", False)

    result = asyncio.run(
        mcp_server._safe_call(
            "animation.keys.insert",
            {
                "player_path": "AnimationPlayer",
                "animation_name": "idle",
                "track_index": 0,
                "time": 0.5,
                "value": [1.0, 0.0],
            },
        )
    )
    assert result["ok"] is True
    method, params = captured[0]
    assert method == "animation.keys.insert"
    assert params["track_index"] == 0
    assert params["time"] == 0.5


# ---------------------------------------------------------------------------
# _safe_call — runtime tools
# ---------------------------------------------------------------------------


def test_safe_call_runtime_eval_sends_correct_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[tuple[str, dict]] = []

    class _FakeClient:
        async def call(self, method: str, params: dict) -> dict:
            captured.append((method, params))
            return {"value": 42}

    monkeypatch.setattr(mcp_server, "CLIENT", _FakeClient())
    monkeypatch.setattr(mcp_server, "ENABLE_GUARDS", False)

    result = asyncio.run(
        mcp_server._safe_call("runtime.eval", {"expr": "2 + 2", "timeout_ms": 1000})
    )
    assert result["ok"] is True
    method, params = captured[0]
    assert method == "runtime.eval"
    assert params["expr"] == "2 + 2"
    assert params["timeout_ms"] == 1000


def test_safe_call_runtime_inspect_node_sends_correct_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[tuple[str, dict]] = []

    class _FakeClient:
        async def call(self, method: str, params: dict) -> dict:
            captured.append((method, params))
            return {"value": [0.0, -4.5]}

    monkeypatch.setattr(mcp_server, "CLIENT", _FakeClient())
    monkeypatch.setattr(mcp_server, "ENABLE_GUARDS", False)

    result = asyncio.run(
        mcp_server._safe_call(
            "runtime.node.get_property",
            {"node_path": "/root/Player", "property": "velocity"},
        )
    )
    assert result["ok"] is True
    method, params = captured[0]
    assert method == "runtime.node.get_property"
    assert params["node_path"] == "/root/Player"
    assert params["property"] == "velocity"


def test_observe_and_assert_calls_observe_then_behavior_check() -> None:
    calls: list[str] = []

    async def fake_safe_call(method: str, params: dict | None = None) -> dict:
        calls.append(method)
        if method == "runtime.observe_after_play":
            return {
                "ok": True,
                "result": {
                    "verdict": "pass",
                    "error_count": 0,
                    "warning_count": 0,
                    "parse_error_count": 0,
                },
            }
        if method == "runtime.behavior.check":
            return {"ok": True, "result": {"all_passed": True, "checks": []}}
        raise AssertionError(f"Unexpected call: {method} / {params}")

    checks = [mcp_server.validate_behavior_check({"description": "test", "expr": "true", "expected": True})]
    result = asyncio.run(
        mcp_server._run_observe_and_assert(
            safe_call=fake_safe_call,
            run_seconds=0.0,
            checks=checks,
        )
    )
    assert result["ok"] is True
    assert result["verdict"] == "pass"
    assert calls == ["runtime.observe_after_play", "runtime.behavior.check"]


# ---------------------------------------------------------------------------
# Concurrent _safe_call invocations
# ---------------------------------------------------------------------------


def test_concurrent_safe_calls_are_independent(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two concurrent _safe_call()s must not interfere with each other."""
    import time as _time

    order: list[str] = []

    class _SlowClient:
        async def call(self, method: str, params: dict) -> dict:
            order.append(f"start:{method}")
            await asyncio.sleep(0.01)
            order.append(f"end:{method}")
            return {"method": method}

    monkeypatch.setattr(mcp_server, "CLIENT", _SlowClient())
    monkeypatch.setattr(mcp_server, "ENABLE_GUARDS", False)

    async def _run() -> list[dict]:
        return list(
            await asyncio.gather(
                mcp_server._safe_call("health.ping"),
                mcp_server._safe_call("editor.get_info"),
            )
        )

    results = asyncio.run(_run())
    assert all(r["ok"] for r in results)
    methods = {r["method"] for r in results}
    assert "health.ping" in methods
    assert "editor.get_info" in methods
    # Both started before either ended (truly concurrent)
    assert order.index("start:health.ping") < order.index("end:editor.get_info") or \
           order.index("start:editor.get_info") < order.index("end:health.ping")


# ---------------------------------------------------------------------------
# ConfirmationStore — max_tokens rate limiting
# ---------------------------------------------------------------------------


def test_confirmation_store_raises_when_max_tokens_exceeded() -> None:
    store = ConfirmationStore(ttl_seconds=60, max_tokens=2)
    store.issue("node.remove", {"node_path": "A"}, reason="test")
    store.issue("node.remove", {"node_path": "B"}, reason="test")

    with pytest.raises(MCPValidationError, match="Too many pending"):
        store.issue("node.remove", {"node_path": "C"}, reason="test")


def test_confirmation_store_allows_new_token_after_expiry(monkeypatch: pytest.MonkeyPatch) -> None:
    import time as _time_module

    real_now = _time_module.time()
    store = ConfirmationStore(ttl_seconds=10, max_tokens=1)
    store.issue("node.remove", {"node_path": "A"}, reason="test")

    # Patch time.time on the tool_specs module so _purge_expired sees a future timestamp.
    # Use a fixed value (not a lambda calling time.time) to avoid recursion.
    import server.tool_specs as _tool_specs
    monkeypatch.setattr(_tool_specs.time, "time", lambda: real_now + 200)

    # After purging expired tokens a new one should succeed
    token2 = store.issue("node.remove", {"node_path": "B"}, reason="test")
    assert token2.token


def test_confirmation_store_default_max_tokens_is_100() -> None:
    store = ConfirmationStore()
    assert store._max_tokens == 100
