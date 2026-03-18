from __future__ import annotations

import asyncio

from server import godot_mcp_server as mcp_server
from server.godot_client import GodotTransportError
from server.tool_specs import MCPValidationError


def test_attach_response_meta_sets_trace_phase_and_duration() -> None:
    payload = mcp_server._attach_response_meta({"ok": True}, phase="verify")
    assert payload["ok"] is True
    assert isinstance(payload.get("trace_id"), str) and payload["trace_id"]
    assert payload.get("phase") == "verify"
    assert isinstance(payload.get("duration_ms"), int)


def test_classify_rpc_error_maps_guard_and_validation() -> None:
    assert mcp_server._classify_rpc_error(-32030) == ("guard", False)
    assert mcp_server._classify_rpc_error(-32602) == ("validation", False)
    assert mcp_server._classify_rpc_error(-32040) == ("context", True)


def test_classify_exception_maps_transport_and_timeout() -> None:
    assert mcp_server._classify_exception(MCPValidationError("x")) == ("validation", False)
    assert mcp_server._classify_exception(GodotTransportError("socket closed")) == ("transport", True)
    assert mcp_server._classify_exception(GodotTransportError("request timed out")) == ("timeout", True)


def test_safe_call_adds_meta_even_when_execute_fails(monkeypatch) -> None:
    async def fake_execute(_method: str, _params: dict | None = None) -> dict:
        raise RuntimeError("boom")

    monkeypatch.setattr(mcp_server, "_execute", fake_execute)
    result = asyncio.run(mcp_server._safe_call("health.ping"))
    assert result["ok"] is False
    assert result["error_category"] == "internal"
    assert result["retryable"] is False
    assert isinstance(result.get("trace_id"), str) and result["trace_id"]
    assert isinstance(result.get("duration_ms"), int)
