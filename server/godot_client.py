"""Async JSON-RPC client for communicating with the Godot editor bridge."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

try:
    import websockets
    from websockets.exceptions import WebSocketException
except Exception:  # pragma: no cover - runtime dependency guard
    websockets = None  # type: ignore[assignment]
    WebSocketException = Exception


class GodotRPCError(RuntimeError):
    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(f"Godot RPC error {code}: {message}")
        self.code = code
        self.message = message
        self.data = data


class GodotTransportError(ConnectionError):
    pass


class CircuitOpenError(GodotTransportError):
    pass


class GodotClient:
    def __init__(
        self,
        url: str = "ws://127.0.0.1:49631",
        timeout_seconds: float = 10.0,
        max_retries: int = 2,
        breaker_threshold: int = 3,
        breaker_cooldown_seconds: float = 5.0,
        capabilities_ttl_seconds: float = 10.0,
    ) -> None:
        self.url = url
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.breaker_threshold = breaker_threshold
        self.breaker_cooldown_seconds = breaker_cooldown_seconds
        self.capabilities_ttl_seconds = capabilities_ttl_seconds

        self._next_request_id = 1
        self._consecutive_transport_failures = 0
        self._breaker_open_until = 0.0

        self._capabilities_cache: dict[str, Any] | None = None
        self._capabilities_cache_time = 0.0

    async def call(self, method: str, params: dict[str, Any] | None = None, timeout_seconds: float | None = None) -> Any:
        if websockets is None:  # pragma: no cover - runtime dependency guard
            raise GodotTransportError("websockets package is not installed")

        now = time.time()
        if now < self._breaker_open_until:
            remaining = round(self._breaker_open_until - now, 2)
            raise CircuitOpenError(f"Circuit breaker open for {remaining}s")

        timeout = timeout_seconds or self.timeout_seconds
        request_id = self._next_request_id
        self._next_request_id += 1

        payload = {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": method,
            "params": params or {},
        }

        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                async with websockets.connect(self.url, open_timeout=timeout) as ws:
                    await asyncio.wait_for(ws.send(json.dumps(payload)), timeout=timeout)
                    raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
                    response = json.loads(raw)
                    self._consecutive_transport_failures = 0
                    return self._handle_response(response)
            except (OSError, ConnectionError, TimeoutError, asyncio.TimeoutError, WebSocketException, json.JSONDecodeError) as exc:
                last_error = exc
                self._consecutive_transport_failures += 1
                if self._consecutive_transport_failures >= self.breaker_threshold:
                    self._breaker_open_until = time.time() + self.breaker_cooldown_seconds

                if attempt == self.max_retries:
                    break
                await asyncio.sleep(0.15 * (attempt + 1))

        raise GodotTransportError(f"Failed to call Godot bridge method '{method}': {last_error}")

    async def get_capabilities(self, force_refresh: bool = False) -> dict[str, Any]:
        if not force_refresh and self._capabilities_cache is not None:
            age = time.time() - self._capabilities_cache_time
            if age <= self.capabilities_ttl_seconds:
                return self._capabilities_cache

        result = await self.call("capabilities.get")
        if not isinstance(result, dict):
            raise GodotTransportError("Invalid capabilities response")

        self._capabilities_cache = result
        self._capabilities_cache_time = time.time()
        return result

    async def ping(self) -> dict[str, Any]:
        result = await self.call("health.ping")
        if not isinstance(result, dict):
            raise GodotTransportError("Invalid ping response")
        return result

    def _handle_response(self, response: dict[str, Any]) -> Any:
        if "error" in response:
            error = response["error"] or {}
            raise GodotRPCError(
                code=int(error.get("code", -32000)),
                message=str(error.get("message", "Unknown Godot error")),
                data=error.get("data"),
            )
        return response.get("result")
