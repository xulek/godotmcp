from __future__ import annotations

import asyncio

import pytest

from server import godot_mcp_server as mcp_server
from server.godot_client import GodotRPCError, GodotTransportError
from server.tool_specs import MCPValidationError


def test_slugify_name_and_exec_name_normalization() -> None:
    assert mcp_server._slugify_name("  Hero Node!!  ", default="x") == "Hero_Node"
    assert mcp_server._slugify_name("!!!", default="fallback") == "fallback"
    assert mcp_server._normalize_exec_name("C:/Tools/DOTNET.EXE") == "dotnet"


def test_workflow_cache_get_expires_entries(monkeypatch: pytest.MonkeyPatch) -> None:
    mcp_server._WORKFLOW_CACHE.clear()
    mcp_server._WORKFLOW_CACHE["k"] = {"result": {"x": 1}, "expires_at": 100.0}
    monkeypatch.setattr(mcp_server.time, "time", lambda: 200.0)

    assert mcp_server._workflow_cache_get("k") is None
    assert "k" not in mcp_server._WORKFLOW_CACHE


def test_validate_build_request_accepts_whitelisted_executable_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_server, "BUILD_COMMAND_ALLOWLIST", {"dotnet"})
    payload = mcp_server._validate_build_request(
        backend="command",
        configuration="Debug",
        target="",
        command="C:/Program Files/dotnet/dotnet.exe",
        args=["build", 123],  # type: ignore[list-item]
        dry_run=False,
    )
    assert payload["backend"] == "command"
    assert payload["args"] == ["build", "123"]
    assert payload["command"].endswith("dotnet.exe")


def test_validate_build_request_command_backend_rejects_target() -> None:
    with pytest.raises(MCPValidationError):
        mcp_server._validate_build_request(
            backend="command",
            configuration="",
            target="windows",
            command="dotnet",
            args=["build"],
            dry_run=False,
        )


def test_classify_exception_maps_async_timeout() -> None:
    assert mcp_server._classify_exception(asyncio.TimeoutError()) == ("timeout", True)


def test_execute_returns_guard_without_calling_client(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Client:
        async def call(self, _method: str, _params: dict):
            raise AssertionError("client call should not happen when local guard triggers")

    monkeypatch.setattr(mcp_server, "ENABLE_GUARDS", True)
    monkeypatch.setattr(mcp_server, "CLIENT", _Client())
    monkeypatch.setattr(mcp_server, "CONFIRMATIONS", mcp_server.ConfirmationStore(ttl_seconds=60))
    monkeypatch.setattr(mcp_server, "should_require_confirmation", lambda *_args, **_kwargs: (True, "guard me"))

    result = asyncio.run(mcp_server._execute("project.build", {"backend": "dotnet"}))
    assert result["ok"] is False
    assert result["requires_confirmation"] is True
    assert result["error_category"] == "guard"
    assert "token" in result["confirmation"]


def test_execute_calls_client_on_success(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Client:
        async def call(self, method: str, params: dict):
            return {"method": method, "params": params}

    monkeypatch.setattr(mcp_server, "ENABLE_GUARDS", False)
    monkeypatch.setattr(mcp_server, "CLIENT", _Client())

    result = asyncio.run(mcp_server._execute("health.ping", {"a": 1}))
    assert result["ok"] is True
    assert result["method"] == "health.ping"
    assert result["result"]["params"] == {"a": 1}


def test_execute_translates_guard_error_from_bridge(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Client:
        async def call(self, _method: str, _params: dict):
            raise GodotRPCError(-32030, "confirmation needed")

    monkeypatch.setattr(mcp_server, "ENABLE_GUARDS", True)
    monkeypatch.setattr(mcp_server, "CLIENT", _Client())
    monkeypatch.setattr(mcp_server, "CONFIRMATIONS", mcp_server.ConfirmationStore(ttl_seconds=60))
    monkeypatch.setattr(mcp_server, "should_require_confirmation", lambda *_args, **_kwargs: (False, ""))

    result = asyncio.run(mcp_server._execute("node.remove", {"node_path": "Enemy"}))
    assert result["ok"] is False
    assert result["requires_confirmation"] is True
    assert result["error_category"] == "guard"


def test_execute_maps_rpc_and_transport_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    class _ClientRPC:
        async def call(self, _method: str, _params: dict):
            raise GodotRPCError(-32602, "bad payload", {"field": "path"})

    monkeypatch.setattr(mcp_server, "ENABLE_GUARDS", False)
    monkeypatch.setattr(mcp_server, "CLIENT", _ClientRPC())
    rpc_result = asyncio.run(mcp_server._execute("scene.open", {"path": "bad"}))
    assert rpc_result["ok"] is False
    assert rpc_result["error_category"] == "validation"
    assert rpc_result["retryable"] is False
    assert rpc_result["code"] == -32602

    class _ClientTransport:
        async def call(self, _method: str, _params: dict):
            raise GodotTransportError("socket closed")

    monkeypatch.setattr(mcp_server, "CLIENT", _ClientTransport())
    transport_result = asyncio.run(mcp_server._execute("scene.open", {"path": "x"}))
    assert transport_result["ok"] is False
    assert transport_result["error_category"] == "transport"
    assert transport_result["retryable"] is True


def test_execute_maps_validation_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Client:
        async def call(self, _method: str, _params: dict):
            raise MCPValidationError("invalid user input")

    monkeypatch.setattr(mcp_server, "ENABLE_GUARDS", False)
    monkeypatch.setattr(mcp_server, "CLIENT", _Client())

    result = asyncio.run(mcp_server._execute("scene.open", {"path": "x"}))
    assert result["ok"] is False
    assert result["error_category"] == "validation"
    assert result["retryable"] is False
