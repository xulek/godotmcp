from __future__ import annotations

import pytest

from server.godot_client import GodotClient, GodotRPCError


def test_handle_response_returns_result() -> None:
    client = GodotClient()
    response = {"jsonrpc": "2.0", "id": 1, "result": {"ok": True}}
    assert client._handle_response(response) == {"ok": True}


def test_handle_response_raises_for_error() -> None:
    client = GodotClient()
    response = {
        "jsonrpc": "2.0",
        "id": 1,
        "error": {"code": -32020, "message": "Path violation", "data": {"path": "../x"}},
    }
    with pytest.raises(GodotRPCError) as exc:
        client._handle_response(response)

    assert exc.value.code == -32020
    assert exc.value.message == "Path violation"
