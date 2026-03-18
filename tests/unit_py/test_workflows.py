from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "server"))

import godot_mcp_server as mcp_server


def test_derive_script_path_defaults_to_scripts_folder() -> None:
    result = mcp_server._derive_script_path("", "My New Node")
    assert result == "res://scripts/My_New_Node.gd"


def test_run_preflight_check_reports_ready() -> None:
    async def fake_safe_call(method: str, params: dict | None = None) -> dict:
        del params
        if method == "health.ping":
            return {"ok": True, "result": {"status": "pong"}}
        if method == "editor.get_info":
            return {"ok": True, "result": {"project_name": "X"}}
        if method == "session.get_state":
            return {"ok": True, "result": {"warning_count": 0}}
        if method == "capabilities.get":
            return {
                "ok": True,
                "result": {
                    "supported_methods": [
                        "health.ping",
                        "editor.get_info",
                        "capabilities.get",
                        "scene.open",
                        "scene.save",
                        "node.add",
                        "node.set_property",
                        "script.create",
                        "script.attach",
                        "project.play",
                        "project.stop",
                        "diagnostics.get_errors",
                        "diagnostics.get_warnings",
                    ]
                },
            }
        raise AssertionError(f"Unexpected call: {method}")

    result = asyncio.run(mcp_server._run_preflight_check(safe_call=fake_safe_call, write_probe=False))
    assert result["ok"] is True
    assert result["ready"] is True
    assert len(result["checks"]) >= 5


def test_scene_script_workflow_dry_run_and_idempotency_cache() -> None:
    mcp_server._WORKFLOW_CACHE.clear()

    async def fake_safe_call(_method: str, _params: dict | None = None) -> dict:
        return {"ok": True, "result": {}}

    result = asyncio.run(
        mcp_server._run_scene_script_play_workflow(
            safe_call=fake_safe_call,
            scene_path="res://scenes/test.tscn",
            node_name="NodeA",
            dry_run=True,
            idempotency_key="abc123",
        )
    )
    assert result["ok"] is True
    assert result["dry_run"] is True
    assert result["scene_path"] == "res://scenes/test.tscn"

    replay = asyncio.run(
        mcp_server._run_scene_script_play_workflow(
            safe_call=fake_safe_call,
            scene_path="res://scenes/test.tscn",
            node_name="NodeA",
            dry_run=False,
            idempotency_key="abc123",
        )
    )
    assert replay["ok"] is True
    assert replay["idempotent_replay"] is True


def test_debug_fix_loop_dry_run() -> None:
    async def fake_safe_call(_method: str, _params: dict | None = None) -> dict:
        return {"ok": True, "result": {}}

    result = asyncio.run(
        mcp_server._run_debug_fix_loop(
            safe_call=fake_safe_call,
            script_path="res://scripts/player.gd",
            new_content="extends Node\n",
            dry_run=True,
        )
    )
    assert result["ok"] is True
    assert result["dry_run"] is True
    assert result["script_path"] == "res://scripts/player.gd"


def test_checkpoint_create_and_restore_roundtrip() -> None:
    mcp_server._CHECKPOINTS.clear()
    state: dict[str, str] = {
        "res://scripts/a.gd": "print('a')\n",
        "res://scenes/a.tscn": "[gd_scene format=3]\n",
    }

    async def fake_safe_call(method: str, params: dict | None = None) -> dict:
        params = params or {}
        if method == "filesystem.read_text":
            path = str(params.get("path", ""))
            if path in state:
                return {"ok": True, "result": {"path": path, "content": state[path]}}
            return {"ok": False, "error": "missing", "code": -1}
        if method == "filesystem.write_text_batch":
            items = params.get("items", [])
            results = []
            for item in items:
                path = str(item.get("path", ""))
                content = str(item.get("content", ""))
                state[path] = content
                results.append({"ok": True, "path": path})
            return {"ok": True, "result": {"items": results}}
        if method == "filesystem.write_text":
            path = str(params.get("path", ""))
            content = str(params.get("content", ""))
            state[path] = content
            return {"ok": True, "result": {"path": path}}
        raise AssertionError(f"Unexpected call: {method}")

    created = asyncio.run(
        mcp_server._checkpoint_create(
            safe_call=fake_safe_call,
            name="cp-1",
            paths=["res://scripts/a.gd", "res://scenes/a.tscn"],
            include_scene_files=False,
            include_script_files=False,
        )
    )
    assert created["ok"] is True
    assert created["captured_files"] == 2

    state["res://scripts/a.gd"] = "changed\n"
    restored = asyncio.run(mcp_server._checkpoint_restore(safe_call=fake_safe_call, name="cp-1"))
    assert restored["ok"] is True
    assert state["res://scripts/a.gd"] == "print('a')\n"


def test_agentic_test_loop_dry_run() -> None:
    async def fake_safe_call(_method: str, _params: dict | None = None) -> dict:
        raise AssertionError("dry-run should not call safe_call")

    result = asyncio.run(
        mcp_server._run_agentic_test_loop(
            safe_call=fake_safe_call,
            scene_path="res://scenes/main.tscn",
            max_iterations=4,
            dry_run=True,
        )
    )
    assert result["ok"] is True
    assert result["dry_run"] is True
    assert result["scene_path"] == "res://scenes/main.tscn"
    assert result["max_iterations"] == 4
    assert len(result["steps"]) >= 5


def test_agentic_test_loop_stops_on_pass() -> None:
    state = {"observe_calls": 0, "delta_calls": 0}

    async def fake_safe_call(method: str, params: dict | None = None) -> dict:
        payload = params or {}
        if method == "scene.open":
            return {"ok": True, "result": {"opened": payload.get("path", "")}}
        if method == "runtime.errors.delta":
            state["delta_calls"] += 1
            if payload.get("reset", False):
                return {
                    "ok": True,
                    "result": {
                        "baseline": payload.get("baseline", "default"),
                        "baseline_updated": True,
                        "delta": {
                            "runtime_log_errors": 0,
                            "runtime_log_warnings": 0,
                            "parse_errors": 0,
                            "bridge_errors": 0,
                            "bridge_warnings": 0,
                        },
                    },
                }
            if state["delta_calls"] == 2:
                return {
                    "ok": True,
                    "result": {
                        "baseline": payload.get("baseline", "default"),
                        "delta": {
                            "runtime_log_errors": 1,
                            "runtime_log_warnings": 0,
                            "parse_errors": 1,
                            "bridge_errors": 0,
                            "bridge_warnings": 0,
                        },
                    },
                }
            return {
                "ok": True,
                "result": {
                    "baseline": payload.get("baseline", "default"),
                    "delta": {
                        "runtime_log_errors": 0,
                        "runtime_log_warnings": 0,
                        "parse_errors": 0,
                        "bridge_errors": 0,
                        "bridge_warnings": 0,
                    },
                },
            }
        if method == "runtime.observe_after_play":
            state["observe_calls"] += 1
            if state["observe_calls"] == 1:
                return {
                    "ok": True,
                    "result": {
                        "verdict": "fail",
                        "error_count": 1,
                        "warning_count": 0,
                        "parse_error_count": 1,
                    },
                }
            return {
                "ok": True,
                "result": {
                    "verdict": "pass",
                    "error_count": 0,
                    "warning_count": 0,
                    "parse_error_count": 0,
                },
            }
        if method == "runtime.debugger.snapshot":
            return {"ok": True, "result": {"runtime": {"counts": {}}}}
        if method == "intent.suggest_payload":
            return {"ok": True, "result": {"count": 1, "suggestions": [{"method": "script.set_text"}]}}
        raise AssertionError(f"Unexpected call: {method}")

    result = asyncio.run(
        mcp_server._run_agentic_test_loop(
            safe_call=fake_safe_call,
            scene_path="res://scenes/main.tscn",
            max_iterations=3,
            stop_on_pass=True,
            include_intent_suggestions=True,
        )
    )
    assert result["ok"] is True
    assert result["executed_iterations"] == 2
    assert result["final_verdict"] == "pass"
    assert result["pass_count"] == 1
    assert result["fail_count"] == 1


def test_agentic_loop_partial_verdict_when_checks_fail() -> None:
    behavior_check_called: list[dict] = []

    async def fake_safe_call(method: str, params: dict | None = None) -> dict:
        if method == "scene.open":
            return {"ok": True, "result": {}}
        if method == "runtime.errors.delta":
            return {"ok": True, "result": {"delta": {}, "counts": {}}}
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
        if method == "runtime.debugger.snapshot":
            return {"ok": True, "result": {}}
        if method == "runtime.behavior.check":
            behavior_check_called.append(params or {})
            return {
                "ok": True,
                "result": {
                    "all_passed": False,
                    "checks": [
                        {"description": "player jumps", "passed": False, "actual": False, "error": ""},
                    ],
                },
            }
        return {"ok": True, "result": {}}

    result = asyncio.run(
        mcp_server._run_agentic_test_loop(
            safe_call=fake_safe_call,
            scene_path="res://test.tscn",
            max_iterations=1,
            behavior_checks=[{"description": "player jumps", "expr": "false", "expected": True}],
            stop_on_pass=True,
        )
    )
    assert result["final_verdict"] == "partial"
    assert result["ok"] is False
    assert result["behavior_checks_enabled"] is True
    assert len(behavior_check_called) == 1


def test_agentic_loop_pass_verdict_when_all_checks_pass() -> None:
    async def fake_safe_call(method: str, params: dict | None = None) -> dict:
        if method == "scene.open":
            return {"ok": True, "result": {}}
        if method == "runtime.errors.delta":
            return {"ok": True, "result": {"delta": {}, "counts": {}}}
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
        if method == "runtime.debugger.snapshot":
            return {"ok": True, "result": {}}
        if method == "runtime.behavior.check":
            return {"ok": True, "result": {"all_passed": True, "checks": []}}
        return {"ok": True, "result": {}}

    result = asyncio.run(
        mcp_server._run_agentic_test_loop(
            safe_call=fake_safe_call,
            scene_path="res://test.tscn",
            max_iterations=1,
            behavior_checks=[{"description": "ok", "expr": "true", "expected": True}],
        )
    )
    assert result["final_verdict"] == "pass"
    assert result["ok"] is True
    assert result["behavior_checks_enabled"] is True
