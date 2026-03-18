from __future__ import annotations

import asyncio
import json
import types

import pytest

from server import godot_client as gc


class _FakeSocket:
    def __init__(self, response: dict) -> None:
        self._response = response
        self.sent_payload: dict | None = None

    async def send(self, payload: str) -> None:
        self.sent_payload = json.loads(payload)

    async def recv(self) -> str:
        return json.dumps(self._response)


class _FakeConnection:
    def __init__(self, socket: _FakeSocket) -> None:
        self._socket = socket

    async def __aenter__(self) -> _FakeSocket:
        return self._socket

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        del exc_type, exc, tb
        return False


def test_call_raises_when_websockets_dependency_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gc, "websockets", None)
    client = gc.GodotClient()
    with pytest.raises(gc.GodotTransportError):
        asyncio.run(client.call("health.ping"))


def test_call_success_sends_jsonrpc_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    ws = _FakeSocket({"jsonrpc": "2.0", "id": 1, "result": {"status": "ok"}})

    def _connect(*_args, **_kwargs):
        return _FakeConnection(ws)

    monkeypatch.setattr(gc, "websockets", types.SimpleNamespace(connect=_connect))

    client = gc.GodotClient(max_retries=0)
    result = asyncio.run(client.call("health.ping", {"x": 1}))

    assert result == {"status": "ok"}
    assert ws.sent_payload is not None
    assert ws.sent_payload["jsonrpc"] == "2.0"
    assert ws.sent_payload["method"] == "health.ping"
    assert ws.sent_payload["params"] == {"x": 1}
    assert ws.sent_payload["id"] == 1


def test_call_retries_then_opens_circuit_breaker(monkeypatch: pytest.MonkeyPatch) -> None:
    state = {"attempts": 0}

    def _connect(*_args, **_kwargs):
        state["attempts"] += 1
        raise OSError("socket down")

    monkeypatch.setattr(gc, "websockets", types.SimpleNamespace(connect=_connect))

    client = gc.GodotClient(max_retries=1, breaker_threshold=1, breaker_cooldown_seconds=60.0)
    with pytest.raises(gc.GodotTransportError):
        asyncio.run(client.call("health.ping"))
    assert state["attempts"] == 2

    with pytest.raises(gc.CircuitOpenError):
        asyncio.run(client.call("health.ping"))


def test_get_capabilities_uses_cache_and_force_refresh() -> None:
    state = {"calls": 0}
    client = gc.GodotClient(capabilities_ttl_seconds=60.0)

    async def _call(_method: str, _params: dict | None = None):
        del _params
        state["calls"] += 1
        return {"version": state["calls"]}

    client.call = _call  # type: ignore[assignment]

    first = asyncio.run(client.get_capabilities())
    second = asyncio.run(client.get_capabilities())
    forced = asyncio.run(client.get_capabilities(force_refresh=True))

    assert first == {"version": 1}
    assert second == {"version": 1}
    assert forced == {"version": 2}
    assert state["calls"] == 2


def test_get_capabilities_rejects_invalid_payload() -> None:
    client = gc.GodotClient()

    async def _call(_method: str, _params: dict | None = None):
        del _method, _params
        return ["not", "a", "dict"]

    client.call = _call  # type: ignore[assignment]

    with pytest.raises(gc.GodotTransportError):
        asyncio.run(client.get_capabilities(force_refresh=True))


def test_ping_rejects_invalid_payload() -> None:
    client = gc.GodotClient()

    async def _call(_method: str, _params: dict | None = None):
        del _method, _params
        return "pong"

    client.call = _call  # type: ignore[assignment]

    with pytest.raises(gc.GodotTransportError):
        asyncio.run(client.ping())


def test_handle_response_uses_default_error_fields_when_missing() -> None:
    client = gc.GodotClient()
    with pytest.raises(gc.GodotRPCError) as exc:
        client._handle_response({"jsonrpc": "2.0", "id": 1, "error": {}})

    assert exc.value.code == -32000
    assert exc.value.message == "Unknown Godot error"
