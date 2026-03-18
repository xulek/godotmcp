from __future__ import annotations

import asyncio

import pytest

from server import godot_mcp_server as mcp_server


def test_run_preflight_check_with_write_probe() -> None:
    required_methods = [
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
    calls: list[str] = []

    async def fake_safe_call(method: str, params: dict | None = None) -> dict:
        calls.append(method)
        del params
        if method == "capabilities.get":
            return {"ok": True, "result": {"supported_methods": required_methods}}
        return {"ok": True, "result": {}}

    result = asyncio.run(mcp_server._run_preflight_check(safe_call=fake_safe_call, write_probe=True))
    check_names = [entry["name"] for entry in result["checks"]]

    assert result["ok"] is True
    assert "filesystem.write_probe" in check_names
    assert "filesystem.read_probe" in check_names
    assert "filesystem.write_text" in calls
    assert "filesystem.read_text" in calls


def test_run_preflight_check_detects_missing_methods() -> None:
    async def fake_safe_call(method: str, params: dict | None = None) -> dict:
        del params
        if method == "capabilities.get":
            return {"ok": True, "result": {"supported_methods": ["health.ping", "editor.get_info"]}}
        return {"ok": True, "result": {}}

    result = asyncio.run(mcp_server._run_preflight_check(safe_call=fake_safe_call, write_probe=False))
    required = next(item for item in result["checks"] if item["name"] == "required_methods")
    missing = required["detail"]["missing"]

    assert result["ok"] is False
    assert required["ok"] is False
    assert "scene.open" in missing


def test_scene_script_play_workflow_uses_property_fallback_and_skips_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict]] = []
    state = {"scene_open_calls": 0}

    async def fake_preflight(*, safe_call, write_probe: bool = False, trace_id: str | None = None) -> dict:
        del safe_call, write_probe, trace_id
        return {"ok": True, "ready": True, "checks": []}

    async def fake_safe_call(method: str, params: dict | None = None) -> dict:
        payload = params or {}
        calls.append((method, payload))
        if method == "scene.open":
            state["scene_open_calls"] += 1
            if state["scene_open_calls"] == 1:
                return {"ok": False, "error": "missing"}
            return {"ok": True, "result": {"path": payload.get("path", "")}}
        if method in {"scene.new", "scene.save", "script.create", "script.attach", "project.play"}:
            return {"ok": True, "result": {}}
        if method == "node.add":
            return {"ok": True, "result": {"path": "Root/TestNode"}}
        if method == "node.batch_set_property":
            return {"ok": False, "error": "unsupported"}
        if method == "node.set_property":
            return {"ok": True, "result": payload}
        if method in {"diagnostics.get_errors", "diagnostics.get_warnings"}:
            return {"ok": True, "result": {"items": []}}
        raise AssertionError(f"Unexpected call: {method}")

    monkeypatch.setattr(mcp_server, "_run_preflight_check", fake_preflight)
    result = asyncio.run(
        mcp_server._run_scene_script_play_workflow(
            safe_call=fake_safe_call,
            scene_path="res://scenes/new_scene.tscn",
            node_name="TestNode",
            node_properties={"position": [1, 2], "process_priority": 1},
            auto_stop=False,
            wait_seconds=0.0,
        )
    )

    apply_step = next(item for item in result["timeline"] if item["step"] == "node.apply_properties")
    stop_step = next(item for item in result["timeline"] if item["step"] == "project.stop")
    set_property_calls = [method for method, _ in calls if method == "node.set_property"]

    assert result["ok"] is True
    assert apply_step["response"]["fallback"] is True
    assert len(set_property_calls) == 2
    assert stop_step["response"]["skipped"] is True
    assert state["scene_open_calls"] == 2


def test_run_debug_fix_loop_without_auto_run(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def fake_safe_call(method: str, params: dict | None = None) -> dict:
        calls.append(method)
        payload = params or {}
        if method in {"diagnostics.get_errors", "diagnostics.get_warnings"}:
            if calls.count(method) == 1:
                return {"ok": True, "result": {"items": [{"msg": "before"}]}}
            return {"ok": True, "result": {"items": []}}
        if method == "script.get_text":
            return {"ok": True, "result": {"content": "old"}}
        if method in {"filesystem.write_text", "script.set_text"}:
            return {"ok": True, "result": payload}
        raise AssertionError(f"Unexpected call: {method}")

    result = asyncio.run(
        mcp_server._run_debug_fix_loop(
            safe_call=fake_safe_call,
            script_path="res://scripts/player.gd",
            new_content="extends Node\n",
            create_backup=True,
            auto_run=False,
            wait_seconds=0.0,
            dry_run=False,
        )
    )

    assert result["ok"] is True
    assert result["backup"]["ok"] is True
    assert result["play"]["skipped"] is True
    assert result["stop"]["skipped"] is True
    assert "project.play" not in calls
    assert "project.stop" not in calls


def test_run_debug_fix_loop_skips_backup_when_source_read_fails() -> None:
    async def fake_safe_call(method: str, params: dict | None = None) -> dict:
        del params
        if method in {"diagnostics.get_errors", "diagnostics.get_warnings"}:
            return {"ok": True, "result": {"items": []}}
        if method == "script.get_text":
            return {"ok": False, "error": "missing"}
        if method == "script.set_text":
            return {"ok": True, "result": {}}
        raise AssertionError(f"Unexpected call: {method}")

    result = asyncio.run(
        mcp_server._run_debug_fix_loop(
            safe_call=fake_safe_call,
            script_path="res://scripts/missing.gd",
            new_content="extends Node\n",
            create_backup=True,
            auto_run=False,
            wait_seconds=0.0,
            dry_run=False,
        )
    )

    assert result["backup"]["skipped"] is True
    assert result["write"]["ok"] is True


def test_run_agentic_test_loop_returns_early_when_scene_open_fails() -> None:
    async def fake_safe_call(method: str, params: dict | None = None) -> dict:
        del params
        if method == "scene.open":
            return {"ok": False, "error": "cannot open"}
        raise AssertionError(f"Unexpected call: {method}")

    result = asyncio.run(
        mcp_server._run_agentic_test_loop(
            safe_call=fake_safe_call,
            scene_path="res://scenes/main.tscn",
            max_iterations=3,
            dry_run=False,
        )
    )
    assert result["ok"] is False
    assert "Failed to open scene" in result["error"]
    assert len(result["timeline"]) == 1


def test_run_agentic_test_loop_runs_all_iterations_when_stop_disabled() -> None:
    calls: list[str] = []

    async def fake_safe_call(method: str, params: dict | None = None) -> dict:
        calls.append(method)
        payload = params or {}
        if method == "runtime.errors.delta":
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
            return {"ok": True, "result": {"verdict": "pass", "error_count": 0, "warning_count": 0, "parse_error_count": 0}}
        if method == "runtime.debugger.snapshot":
            return {"ok": True, "result": {"runtime": {"counts": {}}}}
        raise AssertionError(f"Unexpected call: {method}")

    result = asyncio.run(
        mcp_server._run_agentic_test_loop(
            safe_call=fake_safe_call,
            scene_path="",
            max_iterations=3,
            stop_on_pass=False,
            include_intent_suggestions=False,
            dry_run=False,
        )
    )

    assert result["ok"] is True
    assert result["executed_iterations"] == 3
    assert result["final_verdict"] == "pass"
    assert "intent.suggest_payload" not in calls


def test_run_agentic_test_loop_adds_suggestions_on_error() -> None:
    calls: list[str] = []

    async def fake_safe_call(method: str, params: dict | None = None) -> dict:
        calls.append(method)
        payload = params or {}
        if method == "runtime.errors.delta":
            return {
                "ok": True,
                "result": {"baseline": payload.get("baseline", "default"), "delta": {"runtime_log_errors": 1, "parse_errors": 1}},
            }
        if method == "runtime.observe_after_play":
            return {"ok": False, "error": "runtime failed"}
        if method == "runtime.debugger.snapshot":
            return {"ok": True, "result": {}}
        if method == "intent.suggest_payload":
            return {"ok": True, "result": {"suggestions": [{"method": "script.set_text"}]}}
        raise AssertionError(f"Unexpected call: {method}")

    result = asyncio.run(
        mcp_server._run_agentic_test_loop(
            safe_call=fake_safe_call,
            max_iterations=1,
            include_intent_suggestions=True,
            stop_on_pass=True,
            dry_run=False,
        )
    )

    assert result["ok"] is False
    assert result["final_verdict"] == "error"
    assert result["iterations"][0]["suggestions"]["ok"] is True
    assert "intent.suggest_payload" in calls


def test_checkpoint_resolve_paths_returns_explicit_without_listing() -> None:
    async def fake_safe_call(_method: str, _params: dict | None = None) -> dict:
        raise AssertionError("safe_call should not be used for explicit paths")

    result = asyncio.run(
        mcp_server._checkpoint_resolve_paths(
            safe_call=fake_safe_call,
            explicit_paths=["scripts/a.gd", "res://scenes/a.tscn"],
            include_scene_files=False,
            include_script_files=False,
        )
    )
    assert result == ["res://scripts/a.gd", "res://scenes/a.tscn"]


def test_checkpoint_resolve_paths_lists_and_caps(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_server, "_MAX_CHECKPOINT_FILES", 2)

    async def fake_safe_call(method: str, params: dict | None = None) -> dict:
        payload = params or {}
        if method != "filesystem.list_dir":
            raise AssertionError(f"Unexpected call: {method}")
        if payload["path"] == "res://scenes":
            return {
                "ok": True,
                "result": {"entries": [{"type": "file", "path": "res://scenes/a.tscn"}, {"type": "file", "path": "res://scenes/ignore.txt"}]},
            }
        if payload["path"] == "res://scripts":
            return {
                "ok": True,
                "result": {"entries": [{"type": "file", "path": "res://scripts/a.gd"}, {"type": "file", "path": "res://scripts/b.gd"}]},
            }
        raise AssertionError("Unexpected path")

    result = asyncio.run(
        mcp_server._checkpoint_resolve_paths(
            safe_call=fake_safe_call,
            explicit_paths=None,
            include_scene_files=True,
            include_script_files=True,
        )
    )
    assert len(result) == 2
    assert result == sorted(result)


def test_checkpoint_create_collects_failures() -> None:
    mcp_server._CHECKPOINTS.clear()

    async def fake_safe_call(method: str, params: dict | None = None) -> dict:
        payload = params or {}
        if method == "filesystem.read_text":
            if payload.get("path") == "res://scripts/a.gd":
                return {"ok": True, "result": {"content": "print('a')"}}
            return {"ok": False, "error": "missing", "code": -7}
        raise AssertionError(f"Unexpected call: {method}")

    result = asyncio.run(
        mcp_server._checkpoint_create(
            safe_call=fake_safe_call,
            name="release candidate",
            paths=["res://scripts/a.gd", "res://scripts/missing.gd"],
            include_scene_files=False,
            include_script_files=False,
        )
    )
    assert result["ok"] is True
    assert result["name"] == "release_candidate"
    assert result["captured_files"] == 1
    assert len(result["failed_files"]) == 1


def test_checkpoint_restore_returns_validation_when_missing() -> None:
    mcp_server._CHECKPOINTS.clear()

    async def fake_safe_call(_method: str, _params: dict | None = None) -> dict:
        raise AssertionError("should not call bridge when checkpoint is missing")

    result = asyncio.run(mcp_server._checkpoint_restore(safe_call=fake_safe_call, name="does-not-exist"))
    assert result["ok"] is False
    assert result["error_category"] == "validation"


def test_checkpoint_restore_falls_back_to_single_writes_when_batch_fails() -> None:
    mcp_server._CHECKPOINTS.clear()
    mcp_server._CHECKPOINTS["cp1"] = {
        "created_at_unix": 1,
        "files": {
            "res://scripts/a.gd": "a",
            "res://scripts/b.gd": "b",
        },
    }

    async def fake_safe_call(method: str, params: dict | None = None) -> dict:
        payload = params or {}
        if method == "filesystem.write_text_batch":
            return {"ok": False, "error": "batch unavailable"}
        if method == "filesystem.write_text":
            if payload.get("path") == "res://scripts/b.gd":
                return {"ok": False, "error": "disk full", "code": -9}
            return {"ok": True, "result": {}}
        raise AssertionError(f"Unexpected call: {method}")

    result = asyncio.run(mcp_server._checkpoint_restore(safe_call=fake_safe_call, name="cp1"))
    assert result["ok"] is False
    assert result["restored_files"] == 1
    assert len(result["failed_files"]) == 1
