"""FastMCP server exposing Godot editor control tools."""

from __future__ import annotations

import os
import fnmatch
import re
import time
import asyncio
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

try:
    from godot_client import GodotClient, GodotRPCError, GodotTransportError
    from tool_specs import (
        BehaviorCheck,
        ConfirmationStore,
        MCPValidationError,
        MAX_DIAGNOSTICS,
        MAX_RUNTIME_LOGS,
        MAX_SEARCH_RESULTS,
        clamp_limit,
        normalize_res_path,
        should_require_confirmation,
        validate_behavior_check,
    )
except ModuleNotFoundError:  # pragma: no cover - import fallback for package-style test runs
    from server.godot_client import GodotClient, GodotRPCError, GodotTransportError
    from server.tool_specs import (
        BehaviorCheck,
        ConfirmationStore,
        MCPValidationError,
        MAX_DIAGNOSTICS,
        MAX_RUNTIME_LOGS,
        MAX_SEARCH_RESULTS,
        clamp_limit,
        normalize_res_path,
        should_require_confirmation,
        validate_behavior_check,
    )

try:
    from mcp.server.fastmcp import FastMCP
except Exception as exc:  # pragma: no cover - runtime dependency guard
    FastMCP = None
    _MCP_IMPORT_ERROR = exc
else:
    _MCP_IMPORT_ERROR = None


GODOT_WS_URL = os.getenv("GODOT_WS_URL", "ws://127.0.0.1:49631")
MCP_SERVER_NAME = os.getenv("GODOT_MCP_NAME", "Godot_MCP")
ENABLE_GUARDS = os.getenv("GODOT_MCP_ENABLE_GUARDS", "1") not in {"0", "false", "False"}
BUILD_COMMAND_ALLOWLIST = {
    item.strip().lower()
    for item in os.getenv("GODOT_MCP_BUILD_COMMAND_ALLOWLIST", "dotnet,godot,godot4").split(",")
    if item.strip()
}

CLIENT = GodotClient(url=GODOT_WS_URL)
CONFIRMATIONS = ConfirmationStore(ttl_seconds=180)

if FastMCP is not None:
    mcp = FastMCP(MCP_SERVER_NAME)
else:  # pragma: no cover - runtime dependency guard
    mcp = None


def _ok(method: str, result: Any) -> dict[str, Any]:
    return {"ok": True, "method": method, "result": result}


def _err(
    method: str,
    message: str,
    *,
    code: int | None = None,
    data: Any = None,
    error_category: str | None = None,
    retryable: bool | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"ok": False, "method": method, "error": message}
    if code is not None:
        payload["code"] = code
    if data is not None:
        payload["data"] = data
    if error_category is not None:
        payload["error_category"] = error_category
    if retryable is not None:
        payload["retryable"] = retryable
    return payload


def _new_trace_id() -> str:
    return uuid.uuid4().hex[:16]


def _attach_response_meta(
    response: dict[str, Any],
    *,
    trace_id: str | None = None,
    started_at: float | None = None,
    phase: str = "execute",
) -> dict[str, Any]:
    payload = dict(response)
    payload["trace_id"] = str(payload.get("trace_id", trace_id or _new_trace_id()))
    payload["phase"] = str(payload.get("phase", phase))
    if "duration_ms" not in payload:
        elapsed = 0 if started_at is None else max(0, int((time.time() - started_at) * 1000))
        payload["duration_ms"] = elapsed
    return payload


def _classify_rpc_error(code: int) -> tuple[str, bool]:
    if code == -32030:
        return ("guard", False)
    if code == -32010:
        return ("context", False)
    if code == -32040:
        return ("context", True)
    if code in {-32600, -32601, -32602, -32700}:
        return ("validation", False)
    return ("rpc", False)


def _classify_exception(exc: Exception, code: int | None = None) -> tuple[str, bool]:
    if code is not None:
        return _classify_rpc_error(code)
    if isinstance(exc, MCPValidationError):
        return ("validation", False)
    if isinstance(exc, GodotTransportError):
        text = str(exc).lower()
        if "timeout" in text or "timed out" in text:
            return ("timeout", True)
        return ("transport", True)
    if isinstance(exc, asyncio.TimeoutError):
        return ("timeout", True)
    return ("internal", False)


async def _execute(method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    safe_params = params or {}

    if ENABLE_GUARDS:
        requires_confirmation, reason = should_require_confirmation(method, safe_params)
        if requires_confirmation:
            action = CONFIRMATIONS.issue(action=method, payload=safe_params, reason=reason)
            return {
                "ok": False,
                "method": method,
                "requires_confirmation": True,
                "confirmation": action.to_dict(),
                "error_category": "guard",
                "retryable": False,
            }

    try:
        result = await CLIENT.call(method, safe_params)
        return _ok(method, result)
    except GodotRPCError as exc:
        if exc.code == -32030 and ENABLE_GUARDS:
            action = CONFIRMATIONS.issue(action=method, payload=safe_params, reason="Bridge requested confirmation")
            return {
                "ok": False,
                "method": method,
                "requires_confirmation": True,
                "confirmation": action.to_dict(),
                "error_category": "guard",
                "retryable": False,
            }
        category, retryable = _classify_exception(exc, code=exc.code)
        return _err(method, exc.message, code=exc.code, data=exc.data, error_category=category, retryable=retryable)
    except (GodotTransportError, MCPValidationError) as exc:
        category, retryable = _classify_exception(exc)
        return _err(method, str(exc), error_category=category, retryable=retryable)


async def _safe_call(method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    started_at = time.time()
    trace_id = _new_trace_id()
    try:
        response = await _execute(method, params)
        return _attach_response_meta(response, trace_id=trace_id, started_at=started_at, phase="execute")
    except Exception as exc:  # pragma: no cover - defensive
        category, retryable = _classify_exception(exc)
        response = _err(
            method,
            f"Unexpected server error: {exc}",
            error_category=category,
            retryable=retryable,
        )
        return _attach_response_meta(response, trace_id=trace_id, started_at=started_at, phase="execute")


SafeCall = Callable[[str, dict[str, Any] | None], Awaitable[dict[str, Any]]]

WORKFLOW_CACHE_TTL_SECONDS = int(os.getenv("GODOT_MCP_WORKFLOW_CACHE_TTL", "900"))
_WORKFLOW_CACHE: dict[str, dict[str, Any]] = {}
_CHECKPOINTS: dict[str, dict[str, Any]] = {}
_MAX_CHECKPOINT_FILES = 400


def _workflow_cache_get(key: str) -> dict[str, Any] | None:
    if not key:
        return None
    item = _WORKFLOW_CACHE.get(key)
    if item is None:
        return None
    if time.time() >= float(item.get("expires_at", 0)):
        _WORKFLOW_CACHE.pop(key, None)
        return None
    return item.get("result")


def _workflow_cache_set(key: str, result: dict[str, Any]) -> None:
    if not key:
        return
    _WORKFLOW_CACHE[key] = {
        "result": result,
        "expires_at": time.time() + WORKFLOW_CACHE_TTL_SECONDS,
    }


def _slugify_name(value: str, default: str = "generated") -> str:
    slug = re.sub(r"[^A-Za-z0-9_]+", "_", value).strip("_")
    return slug or default


def _normalize_exec_name(command: str) -> str:
    executable = os.path.basename(command.strip()).lower()
    if executable.endswith(".exe"):
        executable = executable[:-4]
    return executable


def _validate_build_request(
    *,
    backend: str,
    configuration: str,
    target: str,
    command: str,
    args: list[str] | None,
    dry_run: bool,
) -> dict[str, Any]:
    requested_backend = backend.strip().lower() or "auto"
    if requested_backend not in {"auto", "dotnet", "export", "command"}:
        raise MCPValidationError(f"Unsupported build backend: {requested_backend}")

    clean_configuration = configuration.strip()
    clean_target = target.strip()
    clean_command = command.strip()
    clean_args = [str(item) for item in (args or [])]
    clean_dry_run = bool(dry_run)

    if requested_backend in {"dotnet", "export"} and (clean_command or clean_args):
        raise MCPValidationError("command/args are only allowed for backend=command or backend=auto")
    if requested_backend == "command" and clean_target:
        raise MCPValidationError("target is not supported for backend=command")
    if requested_backend == "command" and not clean_command:
        raise MCPValidationError("backend=command requires non-empty command")

    if clean_command:
        exec_name = _normalize_exec_name(clean_command)
        if exec_name not in BUILD_COMMAND_ALLOWLIST:
            allowed = ", ".join(sorted(BUILD_COMMAND_ALLOWLIST)) or "(empty allowlist)"
            raise MCPValidationError(f"Command '{exec_name}' is not allowed. Allowed: {allowed}")

    payload: dict[str, Any] = {
        "backend": requested_backend,
        "configuration": clean_configuration,
        "target": clean_target,
        "dry_run": clean_dry_run,
    }
    if clean_command:
        payload["command"] = clean_command
    if clean_args:
        payload["args"] = clean_args
    return payload


def _validate_scene_replace_request(
    *,
    target_scene_path: str,
    replacement_scene_path: str,
    parent_path: str,
    dry_run: bool,
) -> dict[str, Any]:
    target = normalize_res_path(target_scene_path)
    replacement = normalize_res_path(replacement_scene_path)
    if target == replacement:
        raise MCPValidationError("target_scene_path and replacement_scene_path cannot be the same")
    return {
        "target_scene_path": target,
        "replacement_scene_path": replacement,
        "parent_path": parent_path.strip() or ".",
        "dry_run": bool(dry_run),
    }


def _derive_script_path(script_path: str, node_name: str) -> str:
    if script_path.strip():
        return normalize_res_path(script_path)
    return normalize_res_path(f"res://scripts/{_slugify_name(node_name, 'GeneratedNode')}.gd")


def _step_entry(step: str, response: dict[str, Any]) -> dict[str, Any]:
    return {
        "step": step,
        "ok": bool(response.get("ok", False)),
        "response": response,
    }


async def _run_preflight_check(
    *,
    safe_call: SafeCall,
    write_probe: bool = False,
    trace_id: str | None = None,
) -> dict[str, Any]:
    started_at = time.time()
    checks: list[dict[str, Any]] = []

    ping = await safe_call("health.ping")
    checks.append({"name": "health.ping", "ok": ping.get("ok", False), "detail": ping})

    editor_info = await safe_call("editor.get_info")
    checks.append({"name": "editor.get_info", "ok": editor_info.get("ok", False), "detail": editor_info})

    capabilities = await safe_call("capabilities.get")
    checks.append({"name": "capabilities.get", "ok": capabilities.get("ok", False), "detail": capabilities})

    session_state = await safe_call("session.get_state")
    checks.append({"name": "session.get_state", "ok": session_state.get("ok", False), "detail": session_state})

    supported_methods: set[str] = set()
    if capabilities.get("ok"):
        supported_methods = set(capabilities.get("result", {}).get("supported_methods", []))
    required_methods = {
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
    }
    missing = sorted(required_methods - supported_methods)
    checks.append(
        {
            "name": "required_methods",
            "ok": len(missing) == 0,
            "detail": {"missing": missing, "required_count": len(required_methods)},
        }
    )

    if write_probe:
        probe_path = normalize_res_path("res://.godot_mcp_tmp/preflight_probe.txt")
        probe_write = await safe_call(
            "filesystem.write_text",
            {"path": probe_path, "content": "ok", "overwrite": True, "__confirmed": True},
        )
        checks.append({"name": "filesystem.write_probe", "ok": probe_write.get("ok", False), "detail": probe_write})
        if probe_write.get("ok"):
            probe_read = await safe_call("filesystem.read_text", {"path": probe_path})
            checks.append({"name": "filesystem.read_probe", "ok": probe_read.get("ok", False), "detail": probe_read})

    ready = all(item.get("ok", False) for item in checks)
    result = {
        "ok": ready,
        "ready": ready,
        "checks": checks,
        "timestamp_unix": int(time.time()),
    }
    return _attach_response_meta(result, trace_id=trace_id, started_at=started_at, phase="preflight")


async def _phase_open_or_create_scene(
    safe_call: SafeCall,
    normalized_scene: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Open an existing scene or create a new one at *normalized_scene*.

    Returns ``(final_open_response, extra_steps)`` where *extra_steps* contains
    the intermediate scene.new / scene.save.initial entries (empty when the scene
    already existed).
    """
    extra: list[dict[str, Any]] = []
    open_scene = await safe_call("scene.open", {"path": normalized_scene})
    if not open_scene.get("ok", False):
        new_scene = await safe_call("scene.new")
        extra.append(_step_entry("scene.new", new_scene))
        if new_scene.get("ok", False):
            save_new = await safe_call("scene.save", {"path": normalized_scene})
            extra.append(_step_entry("scene.save.initial", save_new))
            if save_new.get("ok", False):
                open_scene = await safe_call("scene.open", {"path": normalized_scene})
    return open_scene, extra


async def _phase_add_node_with_properties(
    safe_call: SafeCall,
    *,
    parent_path: str,
    node_type: str,
    node_name: str,
    node_properties: dict[str, Any] | None,
) -> tuple[str, list[dict[str, Any]]]:
    """Add a node then apply properties. Returns ``(added_node_path, steps)``."""
    steps: list[dict[str, Any]] = []

    added = await safe_call(
        "node.add",
        {"parent_path": parent_path, "type": node_type, "name": node_name, "properties": {}},
    )
    steps.append(_step_entry("node.add", added))

    added_node_path = str(added.get("result", {}).get("path", "")) if added.get("ok", False) else ""
    apply_target = added_node_path or node_name
    properties_payload = node_properties or {}

    if properties_payload:
        updated = await safe_call(
            "node.batch_set_property",
            {"node_path": apply_target, "properties": properties_payload},
        )
        if not updated.get("ok", False):
            # Fallback for older bridge versions that don't support batch API.
            fallback_updates: list[dict[str, Any]] = []
            all_ok = True
            for key, value in properties_payload.items():
                item = await safe_call(
                    "node.set_property",
                    {"node_path": apply_target, "property": key, "value": value},
                )
                fallback_updates.append(item)
                all_ok = all_ok and item.get("ok", False)
            updated = {"ok": all_ok, "fallback": True, "items": fallback_updates}
        steps.append(_step_entry("node.apply_properties", updated))
    else:
        steps.append({"step": "node.apply_properties", "ok": True, "response": {"ok": True, "skipped": True}})

    return added_node_path, steps


async def _phase_create_and_attach_script(
    safe_call: SafeCall,
    *,
    normalized_script: str,
    script_template: str,
    script_class_name: str,
    attach_target: str,
) -> list[dict[str, Any]]:
    """Create a GDScript file and attach it to *attach_target*. Returns steps."""
    steps: list[dict[str, Any]] = []

    created = await safe_call(
        "script.create",
        {"path": normalized_script, "template": script_template, "class_name": script_class_name},
    )
    steps.append(_step_entry("script.create", created))

    attached = await safe_call(
        "script.attach",
        {"node_path": attach_target, "script_path": normalized_script},
    )
    steps.append(_step_entry("script.attach", attached))
    return steps


async def _phase_play_and_collect(
    safe_call: SafeCall,
    *,
    normalized_scene: str,
    wait_seconds: float,
    auto_stop: bool,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """Save scene, play project, collect diagnostics, stop.

    Returns ``(errors, warnings, stopped, steps)``.
    """
    steps: list[dict[str, Any]] = []

    saved = await safe_call("scene.save", {"path": normalized_scene})
    steps.append(_step_entry("scene.save.final", saved))

    played = await safe_call("project.play")
    steps.append(_step_entry("project.play", played))

    if wait_seconds > 0:
        await asyncio.sleep(wait_seconds)

    errors = await safe_call("diagnostics.get_errors", {"limit": 100})
    warnings = await safe_call("diagnostics.get_warnings", {"limit": 100})
    steps.append(_step_entry("diagnostics.get_errors", errors))
    steps.append(_step_entry("diagnostics.get_warnings", warnings))

    stopped: dict[str, Any] = {"ok": True, "skipped": True}
    if auto_stop:
        stopped = await safe_call("project.stop")
    steps.append(_step_entry("project.stop", stopped))

    return errors, warnings, stopped, steps


async def _run_scene_script_play_workflow(
    *,
    safe_call: SafeCall,
    scene_path: str,
    node_name: str = "GeneratedNode",
    node_type: str = "Node2D",
    parent_path: str = ".",
    node_properties: dict[str, Any] | None = None,
    script_path: str = "",
    script_template: str = "node",
    script_class_name: str = "GeneratedScript",
    auto_stop: bool = True,
    wait_seconds: float = 1.0,
    dry_run: bool = False,
    idempotency_key: str = "",
) -> dict[str, Any]:
    trace_id = _new_trace_id()
    normalized_scene = normalize_res_path(scene_path)
    normalized_script = _derive_script_path(script_path, node_name)
    idempotent_hit = _workflow_cache_get(idempotency_key)
    if idempotent_hit is not None:
        replay = {
            "ok": True,
            "idempotency_key": idempotency_key,
            "idempotent_replay": True,
            "result": idempotent_hit,
        }
        return _attach_response_meta(replay, trace_id=trace_id, phase="execute")

    plan_steps = [
        "preflight",
        "open_or_create_scene",
        "add_node",
        "apply_node_properties",
        "create_script",
        "attach_script",
        "save_scene",
        "project_play",
        "collect_diagnostics",
        "project_stop",
    ]
    if dry_run:
        dry_run_result = {
            "ok": True,
            "dry_run": True,
            "scene_path": normalized_scene,
            "script_path": normalized_script,
            "steps": [{"step": step, "planned": True} for step in plan_steps],
        }
        if idempotency_key:
            _workflow_cache_set(idempotency_key, dry_run_result)
        return _attach_response_meta(dry_run_result, trace_id=trace_id, phase="execute")

    timeline: list[dict[str, Any]] = []
    started_at = time.time()

    # Phase 1 — preflight
    preflight = await _run_preflight_check(safe_call=safe_call, write_probe=False, trace_id=trace_id)
    timeline.append({"step": "preflight", "ok": preflight.get("ok", False), "response": preflight})

    # Phase 2 — open or create scene
    open_scene, extra_steps = await _phase_open_or_create_scene(safe_call, normalized_scene)
    timeline.extend(extra_steps)
    timeline.append(_step_entry("scene.open", open_scene))

    # Phase 3 — add node + apply properties
    added_node_path, node_steps = await _phase_add_node_with_properties(
        safe_call,
        parent_path=parent_path,
        node_type=node_type,
        node_name=node_name,
        node_properties=node_properties,
    )
    timeline.extend(node_steps)

    # Phase 4 — create + attach script
    attach_target = added_node_path or node_name
    script_steps = await _phase_create_and_attach_script(
        safe_call,
        normalized_script=normalized_script,
        script_template=script_template,
        script_class_name=script_class_name,
        attach_target=attach_target,
    )
    timeline.extend(script_steps)

    # Phase 5 — play project and collect diagnostics
    errors, warnings, _stopped, play_steps = await _phase_play_and_collect(
        safe_call,
        normalized_scene=normalized_scene,
        wait_seconds=wait_seconds,
        auto_stop=auto_stop,
    )
    timeline.extend(play_steps)

    all_ok = all(step.get("ok", False) for step in timeline if step.get("step") != "preflight") and preflight.get("ok", False)
    result = {
        "ok": all_ok,
        "dry_run": False,
        "scene_path": normalized_scene,
        "script_path": normalized_script,
        "node_name": node_name,
        "node_path": added_node_path,
        "timeline": timeline,
        "diagnostics": {
            "errors": errors.get("result", {}).get("items", []),
            "warnings": warnings.get("result", {}).get("items", []),
        },
        "duration_ms": int((time.time() - started_at) * 1000),
    }
    if idempotency_key:
        _workflow_cache_set(idempotency_key, result)
    return _attach_response_meta(result, trace_id=trace_id, phase="execute")


async def _run_debug_fix_loop(
    *,
    safe_call: SafeCall,
    script_path: str,
    new_content: str,
    create_backup: bool = True,
    auto_run: bool = True,
    wait_seconds: float = 1.0,
    dry_run: bool = False,
) -> dict[str, Any]:
    trace_id = _new_trace_id()
    started_at = time.time()
    normalized_script = normalize_res_path(script_path)
    if dry_run:
        dry = {
            "ok": True,
            "dry_run": True,
            "script_path": normalized_script,
            "steps": [
                "diagnostics.before",
                "script.read",
                "script.write",
                "project.play",
                "project.stop",
                "diagnostics.after",
            ],
        }
        return _attach_response_meta(dry, trace_id=trace_id, started_at=started_at, phase="execute")

    before_errors = await safe_call("diagnostics.get_errors", {"limit": 200})
    before_warnings = await safe_call("diagnostics.get_warnings", {"limit": 200})
    before_read = await safe_call("script.get_text", {"path": normalized_script})

    backup_result: dict[str, Any] = {"ok": True, "skipped": True}
    if create_backup and before_read.get("ok", False):
        backup_result = await safe_call(
            "filesystem.write_text",
            {
                "path": f"{normalized_script}.bak",
                "content": before_read.get("result", {}).get("content", ""),
                "overwrite": True,
                "__confirmed": True,
            },
        )

    write_result = await safe_call(
        "script.set_text",
        {
            "path": normalized_script,
            "content": new_content,
            "__confirmed": True,
        },
    )

    play_result: dict[str, Any] = {"ok": True, "skipped": True}
    stop_result: dict[str, Any] = {"ok": True, "skipped": True}
    if auto_run:
        play_result = await safe_call("project.play")
        if wait_seconds > 0:
            await asyncio.sleep(wait_seconds)
        stop_result = await safe_call("project.stop")

    after_errors = await safe_call("diagnostics.get_errors", {"limit": 200})
    after_warnings = await safe_call("diagnostics.get_warnings", {"limit": 200})

    before_error_count = len(before_errors.get("result", {}).get("items", []))
    after_error_count = len(after_errors.get("result", {}).get("items", []))
    before_warning_count = len(before_warnings.get("result", {}).get("items", []))
    after_warning_count = len(after_warnings.get("result", {}).get("items", []))

    result = {
        "ok": write_result.get("ok", False) and after_errors.get("ok", False) and after_warnings.get("ok", False),
        "script_path": normalized_script,
        "backup": backup_result,
        "write": write_result,
        "play": play_result,
        "stop": stop_result,
        "before": {"errors": before_error_count, "warnings": before_warning_count},
        "after": {"errors": after_error_count, "warnings": after_warning_count},
        "delta": {
            "errors": after_error_count - before_error_count,
            "warnings": after_warning_count - before_warning_count,
        },
    }
    return _attach_response_meta(result, trace_id=trace_id, started_at=started_at, phase="execute")


async def _run_agentic_test_loop(
    *,
    safe_call: SafeCall,
    scene_path: str = "",
    max_iterations: int = 3,
    run_seconds: float = 1.0,
    log_limit: int = 200,
    capture_screenshot: bool | None = None,
    capture_mode: str = "",
    stop_on_pass: bool = True,
    include_intent_suggestions: bool = True,
    baseline_name: str = "",
    behavior_checks: list[dict[str, Any]] | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    trace_id = _new_trace_id()
    started_at = time.time()
    iterations = clamp_limit(max_iterations, 3, 1, 10)
    log_limit_clamped = clamp_limit(log_limit, 200, 1, MAX_RUNTIME_LOGS)
    normalized_scene = normalize_res_path(scene_path) if scene_path.strip() else ""
    normalized_capture_mode = capture_mode.strip()
    normalized_baseline = _slugify_name(baseline_name.strip() or f"agentic_{trace_id[:8]}", "agentic_default")
    validated_behavior_checks: list[BehaviorCheck] = []
    if behavior_checks:
        try:
            validated_behavior_checks = [validate_behavior_check(item) for item in behavior_checks]
        except MCPValidationError as exc:
            invalid = _err(
                "workflow.agentic_test_loop",
                str(exc),
                error_category="validation",
                retryable=False,
            )
            return _attach_response_meta(invalid, trace_id=trace_id, started_at=started_at, phase="verify")

    if dry_run:
        dry = {
            "ok": True,
            "dry_run": True,
            "scene_path": normalized_scene,
            "max_iterations": iterations,
            "baseline_name": normalized_baseline,
            "steps": [
                "scene.open (optional)",
                "runtime.errors.delta (reset baseline)",
                "runtime.observe_after_play (per iteration)",
                "runtime.debugger.snapshot (per iteration)",
                "runtime.errors.delta (per iteration)",
                "runtime.behavior.check (optional, per iteration)",
                "intent.suggest_payload (on fail, optional)",
            ],
        }
        return _attach_response_meta(dry, trace_id=trace_id, started_at=started_at, phase="verify")

    timeline: list[dict[str, Any]] = []
    if normalized_scene:
        opened = await safe_call("scene.open", {"path": normalized_scene})
        timeline.append(_step_entry("scene.open", opened))
        if not opened.get("ok", False):
            failed = {
                "ok": False,
                "error": "Failed to open scene before agentic test loop",
                "scene_path": normalized_scene,
                "timeline": timeline,
            }
            return _attach_response_meta(failed, trace_id=trace_id, started_at=started_at, phase="verify")

    baseline_reset = await safe_call(
        "runtime.errors.delta",
        {
            "baseline": normalized_baseline,
            "limit": log_limit_clamped,
            "reset": True,
            "update_baseline": True,
        },
    )
    timeline.append(_step_entry("runtime.errors.delta.reset", baseline_reset))

    iteration_items: list[dict[str, Any]] = []
    for index in range(1, iterations + 1):
        observe_payload: dict[str, Any] = {
            "run_seconds": max(0.0, float(run_seconds)),
            "log_limit": log_limit_clamped,
        }
        if capture_screenshot is not None:
            observe_payload["capture_screenshot"] = bool(capture_screenshot)
        if normalized_capture_mode:
            observe_payload["capture_mode"] = normalized_capture_mode

        observe = await safe_call("runtime.observe_after_play", observe_payload)
        timeline.append(_step_entry(f"runtime.observe_after_play[{index}]", observe))

        snapshot = await safe_call("runtime.debugger.snapshot", {"limit": log_limit_clamped})
        timeline.append(_step_entry(f"runtime.debugger.snapshot[{index}]", snapshot))

        delta = await safe_call(
            "runtime.errors.delta",
            {
                "baseline": normalized_baseline,
                "limit": log_limit_clamped,
                "reset": False,
                "update_baseline": True,
            },
        )
        timeline.append(_step_entry(f"runtime.errors.delta[{index}]", delta))

        observe_result = observe.get("result", {}) if observe.get("ok", False) else {}
        verdict = str(observe_result.get("verdict", "error")) if observe.get("ok", False) else "error"
        counts = {
            "error_count": int(observe_result.get("error_count", 0)),
            "warning_count": int(observe_result.get("warning_count", 0)),
            "parse_error_count": int(observe_result.get("parse_error_count", 0)),
        }
        delta_counts = delta.get("result", {}).get("delta", {}) if delta.get("ok", False) else {}
        new_issue_count = max(0, int(delta_counts.get("runtime_log_errors", 0))) + max(
            0, int(delta_counts.get("parse_errors", 0))
        )
        stabilized = new_issue_count == 0
        behavior_check_result: dict[str, Any] | None = None
        all_checks_passed = True
        if validated_behavior_checks and verdict in {"pass", "warn"}:
            behavior_check_result = await safe_call(
                "runtime.behavior.check",
                {"checks": [check.to_dict() for check in validated_behavior_checks]},
            )
            timeline.append(_step_entry(f"runtime.behavior.check[{index}]", behavior_check_result))
            if behavior_check_result.get("ok", False):
                all_checks_passed = bool(
                    behavior_check_result.get("result", {}).get("all_passed", False)
                )
            else:
                all_checks_passed = False
            if verdict == "pass" and not all_checks_passed:
                verdict = "partial"

        intent_suggestions: dict[str, Any] | None = None
        if include_intent_suggestions and verdict in {"fail", "error"}:
            intent_suggestions = await safe_call(
                "intent.suggest_payload",
                {
                    "intent": "fix runtime and parse errors in current scene",
                    "context": {"scene_path": normalized_scene},
                },
            )
            timeline.append(_step_entry(f"intent.suggest_payload[{index}]", intent_suggestions))

        iteration_item: dict[str, Any] = {
            "iteration": index,
            "observe_ok": bool(observe.get("ok", False)),
            "verdict": verdict,
            "counts": counts,
            "stabilized": stabilized,
            "delta": delta.get("result", {}) if delta.get("ok", False) else {},
            "observe": observe,
            "snapshot": snapshot,
            "all_checks_passed": all_checks_passed,
        }
        if behavior_check_result is not None:
            iteration_item["behavior_checks"] = behavior_check_result
        if intent_suggestions is not None:
            iteration_item["suggestions"] = intent_suggestions
        iteration_items.append(iteration_item)

        if stop_on_pass and verdict == "pass":
            break

    executed = len(iteration_items)
    final_verdict = "error"
    if executed > 0:
        final_verdict = str(iteration_items[-1].get("verdict", "error"))
    pass_count = sum(1 for item in iteration_items if str(item.get("verdict", "")) == "pass")
    fail_count = sum(1 for item in iteration_items if str(item.get("verdict", "")) in {"fail", "error", "partial"})
    response = {
        "ok": final_verdict in {"pass", "warn"},
        "scene_path": normalized_scene,
        "baseline_name": normalized_baseline,
        "planned_iterations": iterations,
        "executed_iterations": executed,
        "final_verdict": final_verdict,
        "behavior_checks_enabled": bool(validated_behavior_checks),
        "pass_count": pass_count,
        "fail_count": fail_count,
        "iterations": iteration_items,
        "timeline": timeline,
    }
    return _attach_response_meta(response, trace_id=trace_id, started_at=started_at, phase="verify")


async def _run_observe_and_assert(
    *,
    safe_call: SafeCall,
    run_seconds: float = 1.0,
    log_limit: int = 200,
    checks: list[BehaviorCheck] | None = None,
    capture_screenshot: bool | None = None,
    stop_on_fail: bool = True,
) -> dict[str, Any]:
    trace_id = _new_trace_id()
    started_at = time.time()

    observe_payload: dict[str, Any] = {
        "run_seconds": max(0.0, float(run_seconds)),
        "log_limit": clamp_limit(log_limit, 200, 1, MAX_RUNTIME_LOGS),
    }
    if capture_screenshot is not None:
        observe_payload["capture_screenshot"] = bool(capture_screenshot)

    observe = await safe_call("runtime.observe_after_play", observe_payload)
    observe_result = observe.get("result", {}) if observe.get("ok", False) else {}
    observe_verdict = str(observe_result.get("verdict", "error"))

    behavior_result: dict[str, Any] = {"ok": True, "skipped": True}
    all_checks_passed = True
    if checks and observe_verdict in {"pass", "warn"}:
        behavior_result = await safe_call(
            "runtime.behavior.check",
            {"checks": [check.to_dict() for check in checks]},
        )
        if behavior_result.get("ok", False):
            all_checks_passed = bool(behavior_result.get("result", {}).get("all_passed", False))
        else:
            all_checks_passed = False

    if observe_verdict == "pass" and all_checks_passed:
        final_verdict = "pass"
    elif observe_verdict in {"pass", "warn"} and not all_checks_passed:
        final_verdict = "partial"
    else:
        final_verdict = observe_verdict

    if stop_on_fail and final_verdict in {"fail", "error"}:
        all_checks_passed = False if checks else all_checks_passed

    result = {
        "ok": final_verdict == "pass",
        "verdict": final_verdict,
        "observe": observe,
        "behavior_checks": behavior_result,
        "all_checks_passed": all_checks_passed,
    }
    return _attach_response_meta(result, trace_id=trace_id, started_at=started_at, phase="verify")


async def _checkpoint_resolve_paths(
    *,
    safe_call: SafeCall,
    explicit_paths: list[str] | None,
    include_scene_files: bool,
    include_script_files: bool,
) -> list[str]:
    if explicit_paths:
        return [normalize_res_path(path) for path in explicit_paths]

    paths: set[str] = set()

    if include_scene_files:
        listing = await safe_call(
            "filesystem.list_dir",
            {"path": "res://scenes", "recursive": True, "include_files": True, "include_dirs": False},
        )
        if listing.get("ok", False):
            for item in listing.get("result", {}).get("entries", []):
                if item.get("type") == "file" and str(item.get("path", "")).endswith(".tscn"):
                    paths.add(str(item.get("path")))

    if include_script_files:
        listing = await safe_call(
            "filesystem.list_dir",
            {"path": "res://scripts", "recursive": True, "include_files": True, "include_dirs": False},
        )
        if listing.get("ok", False):
            for item in listing.get("result", {}).get("entries", []):
                if item.get("type") == "file" and str(item.get("path", "")).endswith(".gd"):
                    paths.add(str(item.get("path")))

    return sorted(paths)[:_MAX_CHECKPOINT_FILES]


async def _checkpoint_create(
    *,
    safe_call: SafeCall,
    name: str,
    paths: list[str] | None,
    include_scene_files: bool,
    include_script_files: bool,
) -> dict[str, Any]:
    trace_id = _new_trace_id()
    started_at = time.time()
    checkpoint_name = _slugify_name(name, "checkpoint")
    resolved_paths = await _checkpoint_resolve_paths(
        safe_call=safe_call,
        explicit_paths=paths,
        include_scene_files=include_scene_files,
        include_script_files=include_script_files,
    )
    captured: dict[str, str] = {}
    failures: list[dict[str, Any]] = []

    for path in resolved_paths:
        item = await safe_call("filesystem.read_text", {"path": path})
        if item.get("ok", False):
            captured[path] = str(item.get("result", {}).get("content", ""))
        else:
            failures.append({"path": path, "error": item.get("error", "Unknown error"), "code": item.get("code", -32000)})

    _CHECKPOINTS[checkpoint_name] = {
        "created_at_unix": int(time.time()),
        "files": captured,
    }
    result = {
        "ok": True,
        "name": checkpoint_name,
        "captured_files": len(captured),
        "failed_files": failures,
    }
    return _attach_response_meta(result, trace_id=trace_id, started_at=started_at, phase="execute")


async def _checkpoint_restore(*, safe_call: SafeCall, name: str) -> dict[str, Any]:
    trace_id = _new_trace_id()
    started_at = time.time()
    checkpoint_name = _slugify_name(name, "checkpoint")
    checkpoint = _CHECKPOINTS.get(checkpoint_name)
    if checkpoint is None:
        missing = _err(
            "checkpoint.restore",
            f"Checkpoint does not exist: {checkpoint_name}",
            error_category="validation",
            retryable=False,
        )
        return _attach_response_meta(missing, trace_id=trace_id, started_at=started_at, phase="execute")

    files = checkpoint.get("files", {})
    items: list[dict[str, Any]] = []
    for path, content in files.items():
        items.append({"path": path, "content": content, "overwrite": True})

    batch = await safe_call("filesystem.write_text_batch", {"items": items, "__confirmed": True})
    if batch.get("ok", False):
        written = sum(1 for item in batch.get("result", {}).get("items", []) if item.get("ok", False))
        ok = {"ok": True, "name": checkpoint_name, "restored_files": written, "batch": batch}
        return _attach_response_meta(ok, trace_id=trace_id, started_at=started_at, phase="execute")

    restored = 0
    failures: list[dict[str, Any]] = []
    for item in items:
        result = await safe_call(
            "filesystem.write_text",
            {"path": item["path"], "content": item["content"], "overwrite": True, "__confirmed": True},
        )
        if result.get("ok", False):
            restored += 1
        else:
            failures.append({"path": item["path"], "error": result.get("error", "Unknown error"), "code": result.get("code", -32000)})
    failed = {"ok": len(failures) == 0, "name": checkpoint_name, "restored_files": restored, "failed_files": failures}
    return _attach_response_meta(failed, trace_id=trace_id, started_at=started_at, phase="execute")


if mcp is not None:

    @mcp.tool()
    async def godot_ping() -> dict[str, Any]:
        """Check whether the Godot bridge is reachable."""
        return await _safe_call("health.ping")


    @mcp.tool()
    async def godot_editor_info() -> dict[str, Any]:
        """Get editor and project metadata from Godot."""
        return await _safe_call("editor.get_info")


    @mcp.tool()
    async def godot_get_selection() -> dict[str, Any]:
        """Get currently selected nodes in the editor."""
        return await _safe_call("editor.get_selection")


    @mcp.tool()
    async def godot_get_editor_ui_layout_state() -> dict[str, Any]:
        """Get best-effort snapshot of editor layout and focus state."""
        return await _safe_call("editor.ui.get_layout_state")


    @mcp.tool()
    async def godot_focus_editor_panel(panel: str) -> dict[str, Any]:
        """Focus a specific editor panel (scene_tree|inspector|filesystem|output)."""
        return await _safe_call("editor.ui.focus_panel", {"panel": panel})


    @mcp.tool()
    async def godot_get_selection_details() -> dict[str, Any]:
        """Get detailed metadata for selected nodes in edited scene."""
        return await _safe_call("editor.selection.get_details")


    @mcp.tool()
    async def godot_get_editor_dock_layout() -> dict[str, Any]:
        """Get editor dock layout snapshot (panels, splits, dock tabs)."""
        return await _safe_call("editor.docks.layout.get")


    @mcp.tool()
    async def godot_set_editor_dock_layout(
        layout: dict[str, Any],
        strict: bool = False,
        dry_run: bool = True,
    ) -> dict[str, Any]:
        """Apply editor dock layout snapshot (guarded when dry_run=False)."""
        return await _safe_call(
            "editor.docks.layout.set",
            {
                "layout": layout,
                "strict": strict,
                "dry_run": dry_run,
            },
        )


    @mcp.tool()
    async def godot_batch_edit_inspector(
        node_paths: list[str],
        patches: list[dict[str, Any]],
        atomic: bool = True,
        validate_only: bool = False,
        dry_run: bool = True,
        include_before_after: bool = False,
    ) -> dict[str, Any]:
        """Batch edit inspector properties on many nodes (guarded when dry_run=False)."""
        return await _safe_call(
            "editor.inspector.batch_edit",
            {
                "node_paths": node_paths,
                "patches": patches,
                "atomic": atomic,
                "validate_only": validate_only,
                "dry_run": dry_run,
                "include_before_after": include_before_after,
            },
        )


    @mcp.tool()
    async def godot_get_editor_context_snapshot(
        include_layout: bool = True,
        include_inspector_schema: bool = False,
        include_recent_diagnostics: bool = True,
        diagnostics_limit: int = 50,
    ) -> dict[str, Any]:
        """Get consolidated editor context snapshot for AI operations."""
        return await _safe_call(
            "editor.context.snapshot",
            {
                "include_layout": include_layout,
                "include_inspector_schema": include_inspector_schema,
                "include_recent_diagnostics": include_recent_diagnostics,
                "diagnostics_limit": clamp_limit(diagnostics_limit, 50, 1, MAX_DIAGNOSTICS),
            },
        )


    @mcp.tool()
    async def godot_select_node(node_path: str) -> dict[str, Any]:
        """Select a node in the currently edited scene."""
        return await _safe_call("editor.select_node", {"node_path": node_path})


    @mcp.tool()
    async def godot_open_scene(path: str) -> dict[str, Any]:
        """Open a scene in the editor (res://... path)."""
        normalized = normalize_res_path(path)
        return await _safe_call("scene.open", {"path": normalized})


    @mcp.tool()
    async def godot_new_scene() -> dict[str, Any]:
        """Create a new empty scene in the editor."""
        return await _safe_call("scene.new")


    @mcp.tool()
    async def godot_save_scene(path: str = "") -> dict[str, Any]:
        """Save the current scene. If path is set, saves as that path."""
        params: dict[str, Any] = {}
        if path.strip():
            params["path"] = normalize_res_path(path)
        return await _safe_call("scene.save", params)


    @mcp.tool()
    async def godot_close_all_scenes() -> dict[str, Any]:
        """Close all open scenes in the editor (best effort)."""
        return await _safe_call("scene.close_all")


    @mcp.tool()
    async def godot_instantiate_scene(scene_path: str, parent_path: str = ".", instance_name: str = "") -> dict[str, Any]:
        """Instantiate a PackedScene under a parent node in the edited scene."""
        params: dict[str, Any] = {
            "scene_path": normalize_res_path(scene_path),
            "parent_path": parent_path,
        }
        if instance_name:
            params["instance_name"] = instance_name
        return await _safe_call("scene.instantiate", params)


    @mcp.tool()
    async def godot_list_scene_instances(parent_path: str = ".", filter_scene_path: str = "") -> dict[str, Any]:
        """List instantiated PackedScene nodes under a parent path."""
        params: dict[str, Any] = {"parent_path": parent_path}
        if filter_scene_path.strip():
            params["filter_scene_path"] = normalize_res_path(filter_scene_path)
        return await _safe_call("scene.instances.list", params)


    @mcp.tool()
    async def godot_replace_scene_instances(
        target_scene_path: str,
        replacement_scene_path: str,
        parent_path: str = ".",
        dry_run: bool = True,
    ) -> dict[str, Any]:
        """Replace all matching scene instances under parent path (guarded when dry_run=False)."""
        started_at = time.time()
        trace_id = _new_trace_id()
        try:
            payload = _validate_scene_replace_request(
                target_scene_path=target_scene_path,
                replacement_scene_path=replacement_scene_path,
                parent_path=parent_path,
                dry_run=dry_run,
            )
        except MCPValidationError as exc:
            err = _err("scene.instances.replace", str(exc), error_category="validation", retryable=False)
            return _attach_response_meta(err, trace_id=trace_id, started_at=started_at, phase="execute")
        return await _safe_call("scene.instances.replace", payload)


    @mcp.tool()
    async def godot_repair_scene_owners(dry_run: bool = True, include_orphans: bool = True) -> dict[str, Any]:
        """Repair invalid or missing node owners in the edited scene."""
        return await _safe_call(
            "scene.owners.repair",
            {
                "dry_run": dry_run,
                "include_orphans": include_orphans,
            },
        )


    @mcp.tool()
    async def godot_normalize_scene_paths(dry_run: bool = True) -> dict[str, Any]:
        """Normalize script resource paths referenced by nodes in the edited scene."""
        return await _safe_call("scene.paths.normalize", {"dry_run": dry_run})


    @mcp.tool()
    async def godot_list_scene_dependencies(scene_path: str = "") -> dict[str, Any]:
        """List resource dependencies for a scene file or the currently edited scene."""
        params: dict[str, Any] = {}
        if scene_path.strip():
            params["scene_path"] = normalize_res_path(scene_path)
        return await _safe_call("scene.dependencies.list", params)


    @mcp.tool()
    async def godot_list_animation_players(start_path: str = ".") -> dict[str, Any]:
        """List AnimationPlayer nodes under a subtree."""
        return await _safe_call("animation.players.list", {"start_path": start_path})


    @mcp.tool()
    async def godot_create_animation_player(parent_path: str = ".", name: str = "AnimationPlayer") -> dict[str, Any]:
        """Create an AnimationPlayer node under parent."""
        return await _safe_call("animation.players.create", {"parent_path": parent_path, "name": name})


    @mcp.tool()
    async def godot_list_animations(player_path: str) -> dict[str, Any]:
        """List animations in the default library of an AnimationPlayer."""
        return await _safe_call("animation.animations.list", {"player_path": player_path})


    @mcp.tool()
    async def godot_create_animation(
        player_path: str,
        animation_name: str,
        length: float = 1.0,
        loop_mode: str = "none",
    ) -> dict[str, Any]:
        """Create an animation in an AnimationPlayer default library."""
        return await _safe_call(
            "animation.animations.create",
            {
                "player_path": player_path,
                "animation_name": animation_name,
                "length": length,
                "loop_mode": loop_mode,
            },
        )


    @mcp.tool()
    async def godot_remove_animation(player_path: str, animation_name: str) -> dict[str, Any]:
        """Remove an animation from an AnimationPlayer default library."""
        return await _safe_call(
            "animation.animations.remove",
            {
                "player_path": player_path,
                "animation_name": animation_name,
            },
        )


    @mcp.tool()
    async def godot_list_animation_tracks(player_path: str, animation_name: str) -> dict[str, Any]:
        """List tracks in an animation."""
        return await _safe_call(
            "animation.tracks.list",
            {
                "player_path": player_path,
                "animation_name": animation_name,
            },
        )


    @mcp.tool()
    async def godot_add_animation_track(
        player_path: str,
        animation_name: str,
        track_type: str = "value",
        track_path: str = "",
        at_index: int = -1,
    ) -> dict[str, Any]:
        """Add a track to an animation.

        track_type: "value" (property keyframes), "method" (method calls),
            "bezier", "audio", "animation".  Defaults to "value".
        track_path: NodePath the track targets, e.g. "Sprite2D:position".
            Required for value/bezier/method tracks; omit for audio/animation.
        at_index: insertion position; -1 appends to the end.
        """
        params: dict[str, Any] = {
            "player_path": player_path,
            "animation_name": animation_name,
            "track_type": track_type,
            "at_index": at_index,
        }
        if track_path.strip():
            params["track_path"] = track_path
        return await _safe_call("animation.tracks.add", params)


    @mcp.tool()
    async def godot_remove_animation_track(player_path: str, animation_name: str, track_index: int) -> dict[str, Any]:
        """Remove a track from an animation."""
        return await _safe_call(
            "animation.tracks.remove",
            {
                "player_path": player_path,
                "animation_name": animation_name,
                "track_index": track_index,
            },
        )


    @mcp.tool()
    async def godot_insert_animation_key(
        player_path: str,
        animation_name: str,
        track_index: int,
        time_sec: float,
        value: Any,
    ) -> dict[str, Any]:
        """Insert a keyframe in an animation track.

        value format depends on the track type:
          - value track targeting a Vector2: [x, y]
          - value track targeting a float: a number
          - value track targeting a Color: [r, g, b, a]
          - method track: {"method": "func_name", "args": [...]}
          - audio track: {"stream": "res://...wav", "start_offset": 0.0}
        time_sec: position on the timeline in seconds (must be >= 0).
        """
        return await _safe_call(
            "animation.keys.insert",
            {
                "player_path": player_path,
                "animation_name": animation_name,
                "track_index": track_index,
                "time": time_sec,
                "value": value,
            },
        )


    @mcp.tool()
    async def godot_remove_animation_key(
        player_path: str,
        animation_name: str,
        track_index: int,
        key_index: int,
    ) -> dict[str, Any]:
        """Remove a key from an animation track."""
        return await _safe_call(
            "animation.keys.remove",
            {
                "player_path": player_path,
                "animation_name": animation_name,
                "track_index": track_index,
                "key_index": key_index,
            },
        )


    @mcp.tool()
    async def godot_clear_animation_key_range(
        player_path: str,
        animation_name: str,
        track_index: int,
        time_from: float,
        time_to: float,
        include_edges: bool = True,
    ) -> dict[str, Any]:
        """Remove all keyframes in [time_from, time_to] from an animation track.

        include_edges: when True (default) keys exactly at time_from or time_to
            are also removed; when False only strictly interior keys are removed.
        """
        return await _safe_call(
            "animation.keys.clear_range",
            {
                "player_path": player_path,
                "animation_name": animation_name,
                "track_index": track_index,
                "time_from": time_from,
                "time_to": time_to,
                "include_edges": include_edges,
            },
        )


    @mcp.tool()
    async def godot_set_animation_length(player_path: str, animation_name: str, length: float) -> dict[str, Any]:
        """Set animation length in seconds."""
        return await _safe_call(
            "animation.length.set",
            {
                "player_path": player_path,
                "animation_name": animation_name,
                "length": length,
            },
        )


    @mcp.tool()
    async def godot_set_animation_loop(player_path: str, animation_name: str, loop_mode: str = "none") -> dict[str, Any]:
        """Set animation loop mode.

        loop_mode: "none" — play once and stop; "linear" — loop from start
            after reaching the end; "pingpong" — reverse direction at each end.
        """
        return await _safe_call(
            "animation.loop.set",
            {
                "player_path": player_path,
                "animation_name": animation_name,
                "loop_mode": loop_mode,
            },
        )


    @mcp.tool()
    async def godot_play_animation_preview(player_path: str, animation_name: str = "") -> dict[str, Any]:
        """Play animation preview in editor."""
        return await _safe_call(
            "animation.preview.play",
            {"player_path": player_path, "animation_name": animation_name},
        )


    @mcp.tool()
    async def godot_stop_animation_preview(player_path: str) -> dict[str, Any]:
        """Stop animation preview in editor."""
        return await _safe_call("animation.preview.stop", {"player_path": player_path})


    @mcp.tool()
    async def godot_scene_tree() -> dict[str, Any]:
        """Return the full scene tree for the edited scene."""
        return await _safe_call("scene.get_tree")


    @mcp.tool()
    async def godot_find_nodes(name_contains: str = "", node_type: str = "", max_results: int = 50) -> dict[str, Any]:
        """Find nodes by name fragment and/or class name."""
        return await _safe_call(
            "scene.find_nodes",
            {
                "name_contains": name_contains,
                "type": node_type,
                "max_results": clamp_limit(max_results, 50, 1, 1000),
            },
        )


    @mcp.tool()
    async def godot_add_node(
        parent_path: str,
        node_type: str,
        node_name: str,
        properties: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Add a node to the edited scene tree."""
        return await _safe_call(
            "node.add",
            {
                "parent_path": parent_path,
                "type": node_type,
                "name": node_name,
                "properties": properties or {},
            },
        )


    @mcp.tool()
    async def godot_update_node(node_path: str, properties: dict[str, Any]) -> dict[str, Any]:
        """Apply multiple property updates on a node."""
        started_at = time.time()
        trace_id = _new_trace_id()
        updates: list[dict[str, Any]] = []
        for key, value in properties.items():
            result = await _safe_call("node.set_property", {"node_path": node_path, "property": key, "value": value})
            updates.append({"property": key, "result": result})
        response = {"ok": all(update["result"].get("ok") for update in updates), "updates": updates}
        return _attach_response_meta(response, trace_id=trace_id, started_at=started_at, phase="execute")


    @mcp.tool()
    async def godot_batch_update_node(node_path: str, properties: dict[str, Any]) -> dict[str, Any]:
        """Apply a property dictionary using bridge batch API with fallback."""
        result = await _safe_call("node.batch_set_property", {"node_path": node_path, "properties": properties})
        if result.get("ok"):
            return result
        return await godot_update_node(node_path, properties)


    @mcp.tool()
    async def godot_list_node_signals(node_path: str = ".", include_connections: bool = True) -> dict[str, Any]:
        """List signals and optional connections for a node."""
        return await _safe_call(
            "node.signals.list",
            {"node_path": node_path, "include_connections": include_connections},
        )


    @mcp.tool()
    async def godot_connect_node_signal(
        node_path: str,
        signal_name: str,
        target_path: str = ".",
        method: str = "",
        flags: int = 0,
    ) -> dict[str, Any]:
        """Connect a node signal to a target callable."""
        return await _safe_call(
            "node.signals.connect",
            {
                "node_path": node_path,
                "signal_name": signal_name,
                "target_path": target_path,
                "method": method,
                "flags": flags,
            },
        )


    @mcp.tool()
    async def godot_disconnect_node_signal(
        node_path: str,
        signal_name: str,
        target_path: str = ".",
        method: str = "",
    ) -> dict[str, Any]:
        """Disconnect a previously connected node signal."""
        return await _safe_call(
            "node.signals.disconnect",
            {
                "node_path": node_path,
                "signal_name": signal_name,
                "target_path": target_path,
                "method": method,
            },
        )


    @mcp.tool()
    async def godot_list_node_groups(node_path: str = ".", include_internal: bool = False) -> dict[str, Any]:
        """List groups assigned to a node."""
        return await _safe_call(
            "node.groups.list",
            {"node_path": node_path, "include_internal": include_internal},
        )


    @mcp.tool()
    async def godot_add_node_group(node_path: str, group_name: str, persistent: bool = True) -> dict[str, Any]:
        """Add a node to a group."""
        return await _safe_call(
            "node.groups.add",
            {
                "node_path": node_path,
                "group_name": group_name,
                "persistent": persistent,
            },
        )


    @mcp.tool()
    async def godot_remove_node_group(node_path: str, group_name: str) -> dict[str, Any]:
        """Remove a node from a group."""
        return await _safe_call(
            "node.groups.remove",
            {
                "node_path": node_path,
                "group_name": group_name,
            },
        )


    @mcp.tool()
    async def godot_get_inspector_schema(node_path: str = ".", include_private: bool = False) -> dict[str, Any]:
        """Get inspector property schema for a node."""
        return await _safe_call(
            "inspector.schema.get",
            {
                "node_path": node_path,
                "include_private": include_private,
            },
        )


    @mcp.tool()
    async def godot_get_filtered_inspector_schema(
        node_path: str = ".",
        include_private: bool = False,
        exported_only: bool = False,
        script_only: bool = False,
        contains: str = "",
        type_hint: str = "",
    ) -> dict[str, Any]:
        """Get filtered inspector schema with optional name/type/scope filters."""
        return await _safe_call(
            "inspector.schema.get_filtered",
            {
                "node_path": node_path,
                "include_private": include_private,
                "exported_only": exported_only,
                "script_only": script_only,
                "contains": contains,
                "type_hint": type_hint,
            },
        )


    @mcp.tool()
    async def godot_get_inspector_values(
        node_path: str = ".",
        properties: list[str] | None = None,
        include_private: bool = False,
    ) -> dict[str, Any]:
        """Get current inspector values for selected/all node properties."""
        params: dict[str, Any] = {"node_path": node_path, "include_private": include_private}
        if properties is not None:
            params["properties"] = properties
        return await _safe_call("inspector.values.get", params)


    @mcp.tool()
    async def godot_patch_inspector_values(
        node_path: str,
        patches: list[dict[str, Any]],
        atomic: bool = True,
        validate_only: bool = False,
    ) -> dict[str, Any]:
        """Apply inspector property patches."""
        return await _safe_call(
            "inspector.values.patch",
            {
                "node_path": node_path,
                "patches": patches,
                "atomic": atomic,
                "validate_only": validate_only,
            },
        )


    @mcp.tool()
    async def godot_diff_inspector_values(node_path: str, values: dict[str, Any]) -> dict[str, Any]:
        """Diff current inspector values against expected values."""
        return await _safe_call("inspector.values.diff", {"node_path": node_path, "values": values})


    @mcp.tool()
    async def godot_preview_inspector_patch(
        node_path: str,
        patches: list[dict[str, Any]],
        atomic: bool = True,
    ) -> dict[str, Any]:
        """Preview inspector patch set without applying mutations."""
        return await _safe_call(
            "inspector.values.patch_preview",
            {
                "node_path": node_path,
                "patches": patches,
                "atomic": atomic,
            },
        )


    @mcp.tool()
    async def godot_batch_patch_inspector_values(
        node_paths: list[str],
        patches: list[dict[str, Any]],
        atomic: bool = True,
        dry_run: bool = True,
    ) -> dict[str, Any]:
        """Apply inspector patch set to multiple nodes (guarded when dry_run=False)."""
        return await _safe_call(
            "inspector.batch.apply",
            {
                "node_paths": node_paths,
                "patches": patches,
                "atomic": atomic,
                "dry_run": dry_run,
            },
        )


    @mcp.tool()
    async def godot_capture_inspector_preset(
        node_path: str = ".",
        properties: list[str] | None = None,
        include_private: bool = False,
    ) -> dict[str, Any]:
        """Capture inspector values into a reusable preset payload."""
        payload: dict[str, Any] = {"node_path": node_path, "include_private": include_private}
        if properties is not None:
            payload["properties"] = properties
        return await _safe_call("inspector.preset.capture", payload)


    @mcp.tool()
    async def godot_apply_inspector_preset(
        node_paths: list[str],
        preset: dict[str, Any],
        atomic: bool = True,
        dry_run: bool = True,
    ) -> dict[str, Any]:
        """Apply captured preset to multiple nodes (guarded when dry_run=False)."""
        return await _safe_call(
            "inspector.preset.apply",
            {
                "node_paths": node_paths,
                "preset": preset,
                "atomic": atomic,
                "dry_run": dry_run,
            },
        )


    @mcp.tool()
    async def godot_remove_node(node_path: str, force: bool = False) -> dict[str, Any]:
        """Remove a node from the scene tree."""
        params = {"node_path": node_path}
        if force:
            params["force"] = True
        return await _safe_call("node.remove", params)


    @mcp.tool()
    async def godot_duplicate_node(node_path: str, new_name: str = "") -> dict[str, Any]:
        """Duplicate a node in the scene tree."""
        params: dict[str, Any] = {"node_path": node_path}
        if new_name:
            params["new_name"] = new_name
        return await _safe_call("node.duplicate", params)


    @mcp.tool()
    async def godot_reparent_node(node_path: str, new_parent_path: str) -> dict[str, Any]:
        """Move a node under a different parent."""
        return await _safe_call("node.reparent", {"node_path": node_path, "new_parent_path": new_parent_path})


    @mcp.tool()
    async def godot_rename_node(node_path: str, new_name: str) -> dict[str, Any]:
        """Rename a node."""
        return await _safe_call("node.rename", {"node_path": node_path, "new_name": new_name})


    @mcp.tool()
    async def godot_attach_script(node_path: str, script_path: str) -> dict[str, Any]:
        """Attach a script resource to a node."""
        return await _safe_call(
            "script.attach",
            {
                "node_path": node_path,
                "script_path": normalize_res_path(script_path),
            },
        )


    @mcp.tool()
    async def godot_create_script(script_path: str, template: str = "node", class_name: str = "GeneratedScript") -> dict[str, Any]:
        """Create a script file from a built-in template."""
        return await _safe_call(
            "script.create",
            {
                "path": normalize_res_path(script_path),
                "template": template,
                "class_name": class_name,
            },
        )


    @mcp.tool()
    async def godot_read_script(script_path: str) -> dict[str, Any]:
        """Read script file content."""
        return await _safe_call("script.get_text", {"path": normalize_res_path(script_path)})


    @mcp.tool()
    async def godot_write_script(script_path: str, content: str, create_backup: bool = True) -> dict[str, Any]:
        """Write script file content."""
        normalized = normalize_res_path(script_path)
        if create_backup:
            backup_path = f"{normalized}.bak"
            existing = await _safe_call("filesystem.read_text", {"path": normalized})
            if existing.get("ok"):
                existing_content = existing.get("result", {}).get("content", "")
                await _safe_call(
                    "filesystem.write_text",
                    {"path": backup_path, "content": existing_content, "overwrite": False},
                )
        return await _safe_call("script.set_text", {"path": normalized, "content": content})


    @mcp.tool()
    async def godot_find_script_symbols(script_path: str) -> dict[str, Any]:
        """List class/function/variable/signal symbols from a GDScript file."""
        return await _safe_call("script.ast.find_symbols", {"path": normalize_res_path(script_path)})


    @mcp.tool()
    async def godot_rename_script_symbol(
        old_name: str,
        new_name: str,
        paths: list[str] | None = None,
        root_path: str = "res://",
        dry_run: bool = True,
        whole_word: bool = True,
        max_files: int = 500,
    ) -> dict[str, Any]:
        """Rename a symbol in selected/all scripts."""
        payload: dict[str, Any] = {
            "old_name": old_name,
            "new_name": new_name,
            "root_path": normalize_res_path(root_path),
            "dry_run": dry_run,
            "whole_word": whole_word,
            "max_files": int(max_files),
        }
        if paths is not None:
            payload["paths"] = [normalize_res_path(path) for path in paths]
        return await _safe_call("script.refactor.rename_symbol", payload)


    @mcp.tool()
    async def godot_add_script_method_stub(
        script_path: str,
        method_name: str,
        args: list[str] | None = None,
        return_type: str = "",
        body_lines: list[str] | None = None,
    ) -> dict[str, Any]:
        """Append a method stub to a script when missing."""
        payload: dict[str, Any] = {
            "path": normalize_res_path(script_path),
            "method_name": method_name,
        }
        if args is not None:
            payload["args"] = args
        if return_type:
            payload["return_type"] = return_type
        if body_lines is not None:
            payload["body_lines"] = body_lines
        return await _safe_call("script.refactor.add_method_stub", payload)


    @mcp.tool()
    async def godot_organize_script_regions(script_path: str, dry_run: bool = True) -> dict[str, Any]:
        """Organize script methods (deterministic ordering)."""
        return await _safe_call(
            "script.refactor.organize_regions",
            {"path": normalize_res_path(script_path), "dry_run": dry_run},
        )


    @mcp.tool()
    async def godot_list_resources(glob: str = "*.tres") -> dict[str, Any]:
        """Search project files by glob-like pattern substring."""
        started_at = time.time()
        trace_id = _new_trace_id()
        listing = await _safe_call(
            "filesystem.list_dir",
            {
                "path": "res://",
                "recursive": True,
                "include_files": True,
                "include_dirs": False,
            },
        )
        if not listing.get("ok"):
            return listing

        entries = listing.get("result", {}).get("entries", [])
        paths: list[str] = []
        for item in entries:
            if not isinstance(item, dict) or item.get("type") != "file":
                continue
            path = item.get("path")
            if not isinstance(path, str):
                continue
            relative = path.removeprefix("res://")
            filename = relative.rsplit("/", 1)[-1]
            if fnmatch.fnmatch(relative, glob) or fnmatch.fnmatch(filename, glob):
                paths.append(path)
        response = {"ok": True, "method": "godot_list_resources", "result": {"glob": glob, "paths": paths}}
        return _attach_response_meta(response, trace_id=trace_id, started_at=started_at, phase="execute")


    @mcp.tool()
    async def godot_get_resource_dependency_graph(
        root_path: str = "res://",
        max_depth: int = 3,
        include_extensions: list[str] | None = None,
    ) -> dict[str, Any]:
        """Build dependency graph from a root file/directory."""
        payload: dict[str, Any] = {"root_path": normalize_res_path(root_path), "max_depth": int(max_depth)}
        if include_extensions is not None:
            payload["include_extensions"] = include_extensions
        return await _safe_call("resource.dependencies.graph", payload)


    @mcp.tool()
    async def godot_find_resource_references(
        target_path: str,
        root_path: str = "res://",
        max_results: int = 200,
        include_extensions: list[str] | None = None,
    ) -> dict[str, Any]:
        """Find text references to a resource path in project files."""
        payload: dict[str, Any] = {
            "target_path": normalize_res_path(target_path),
            "root_path": normalize_res_path(root_path),
            "max_results": int(max_results),
        }
        if include_extensions is not None:
            payload["include_extensions"] = include_extensions
        return await _safe_call("resource.references.find", payload)


    @mcp.tool()
    async def godot_replace_resource_path(
        file_path: str,
        old_path: str,
        new_path: str,
        dry_run: bool = True,
    ) -> dict[str, Any]:
        """Replace one resource path with another in a file."""
        return await _safe_call(
            "resource.replace_path",
            {
                "file_path": normalize_res_path(file_path),
                "old_path": normalize_res_path(old_path),
                "new_path": normalize_res_path(new_path),
                "dry_run": dry_run,
            },
        )


    @mcp.tool()
    async def godot_batch_replace_resource_paths(
        replacements: list[dict[str, Any]],
        root_path: str = "res://",
        dry_run: bool = True,
        include_extensions: list[str] | None = None,
    ) -> dict[str, Any]:
        """Batch replace resource paths in files under root path."""
        payload_replacements: list[dict[str, Any]] = []
        for item in replacements:
            payload_replacements.append(
                {
                    "old_path": normalize_res_path(str(item.get("old_path", ""))),
                    "new_path": normalize_res_path(str(item.get("new_path", ""))),
                }
            )
        payload: dict[str, Any] = {
            "replacements": payload_replacements,
            "root_path": normalize_res_path(root_path),
            "dry_run": dry_run,
        }
        if include_extensions is not None:
            payload["include_extensions"] = include_extensions
        return await _safe_call("resource.batch_replace_paths", payload)


    @mcp.tool()
    async def godot_find_orphan_resources(
        root_path: str = "res://",
        max_results: int = 1000,
        include_extensions: list[str] | None = None,
    ) -> dict[str, Any]:
        """Find likely orphan files not referenced by text resources."""
        payload: dict[str, Any] = {
            "root_path": normalize_res_path(root_path),
            "max_results": int(max_results),
        }
        if include_extensions is not None:
            payload["include_extensions"] = include_extensions
        return await _safe_call("resource.orphans.find", payload)


    @mcp.tool()
    async def godot_duplicate_resource(
        source_path: str,
        target_path: str,
        overwrite: bool = False,
        dry_run: bool = True,
    ) -> dict[str, Any]:
        """Duplicate resource/file to a new path."""
        return await _safe_call(
            "resource.duplicate",
            {
                "source_path": normalize_res_path(source_path),
                "target_path": normalize_res_path(target_path),
                "overwrite": overwrite,
                "dry_run": dry_run,
            },
        )


    @mcp.tool()
    async def godot_move_resource(
        source_path: str,
        target_path: str,
        overwrite: bool = False,
        dry_run: bool = True,
    ) -> dict[str, Any]:
        """Move resource/file to target path."""
        return await _safe_call(
            "resource.move",
            {
                "source_path": normalize_res_path(source_path),
                "target_path": normalize_res_path(target_path),
                "overwrite": overwrite,
                "dry_run": dry_run,
            },
        )


    @mcp.tool()
    async def godot_rename_resource(
        source_path: str,
        new_name: str,
        overwrite: bool = False,
        dry_run: bool = True,
    ) -> dict[str, Any]:
        """Rename resource/file within its current directory."""
        return await _safe_call(
            "resource.rename",
            {
                "source_path": normalize_res_path(source_path),
                "new_name": new_name,
                "overwrite": overwrite,
                "dry_run": dry_run,
            },
        )


    @mcp.tool()
    async def godot_list_dir(path: str = "res://", recursive: bool = False) -> dict[str, Any]:
        """List files and directories under res:// path."""
        return await _safe_call(
            "filesystem.list_dir",
            {
                "path": normalize_res_path(path),
                "recursive": recursive,
                "include_files": True,
                "include_dirs": True,
            },
        )


    @mcp.tool()
    async def godot_read_file(path: str, max_bytes: int = 200_000) -> dict[str, Any]:
        """Read text file from the project."""
        result = await _safe_call("filesystem.read_text", {"path": normalize_res_path(path)})
        if result.get("ok"):
            content = result.get("result", {}).get("content", "")
            if isinstance(content, str) and len(content.encode("utf-8")) > max_bytes:
                return _err("filesystem.read_text", f"File too large for tool response (> {max_bytes} bytes)")
        return result


    @mcp.tool()
    async def godot_read_files(paths: list[str]) -> dict[str, Any]:
        """Read multiple text files from the project."""
        normalized = [normalize_res_path(path) for path in paths]
        return await _safe_call("filesystem.read_text_batch", {"paths": normalized})


    @mcp.tool()
    async def godot_write_file(path: str, content: str, overwrite: bool = False) -> dict[str, Any]:
        """Write text file under res://."""
        return await _safe_call(
            "filesystem.write_text",
            {
                "path": normalize_res_path(path),
                "content": content,
                "overwrite": overwrite,
            },
        )


    @mcp.tool()
    async def godot_write_files(items: list[dict[str, Any]]) -> dict[str, Any]:
        """Write multiple text files under res://."""
        payload_items: list[dict[str, Any]] = []
        for item in items:
            payload_items.append(
                {
                    "path": normalize_res_path(str(item.get("path", ""))),
                    "content": str(item.get("content", "")),
                    "overwrite": bool(item.get("overwrite", False)),
                }
            )
        return await _safe_call("filesystem.write_text_batch", {"items": payload_items})


    @mcp.tool()
    async def godot_search_in_project(pattern: str, include: str = "res://", max_results: int = 100) -> dict[str, Any]:
        """Search for a plain-text pattern in project files."""
        return await _safe_call(
            "filesystem.search",
            {
                "path": normalize_res_path(include),
                "pattern": pattern,
                "max_results": clamp_limit(max_results, 100, 1, MAX_SEARCH_RESULTS),
            },
        )


    @mcp.tool()
    async def godot_search_image_assets(
        query: str = "",
        root_path: str = "res://",
        limit: int = 200,
        extensions: list[str] | None = None,
        include_dimensions: bool = False,
    ) -> dict[str, Any]:
        """Search image assets under res:// with optional query and extension filters."""
        payload: dict[str, Any] = {
            "query": query,
            "root_path": normalize_res_path(root_path),
            "limit": clamp_limit(limit, 200, 1, MAX_SEARCH_RESULTS),
            "include_dimensions": include_dimensions,
        }
        if extensions is not None:
            payload["extensions"] = [str(item) for item in extensions]
        return await _safe_call("assets.images.search", payload)


    @mcp.tool()
    async def godot_preview_image_asset(
        path: str,
        include_base64: bool = False,
        max_base64_bytes: int = 0,
    ) -> dict[str, Any]:
        """Load image preview metadata and optionally inline base64 payload."""
        return await _safe_call(
            "assets.images.preview",
            {
                "path": normalize_res_path(path),
                "include_base64": include_base64,
                "max_base64_bytes": max(0, max_base64_bytes),
            },
        )


    @mcp.tool()
    async def godot_suggest_intent_payload(
        intent: str = "",
        method: str = "",
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Suggest likely Godot RPC payloads based on intent keywords or explicit method."""
        payload: dict[str, Any] = {"intent": intent, "method": method}
        if context is not None:
            payload["context"] = context
        return await _safe_call("intent.suggest_payload", payload)


    @mcp.tool()
    async def godot_get_main_scene() -> dict[str, Any]:
        """Get project main scene path from ProjectSettings."""
        return await _safe_call("project.get_main_scene")


    @mcp.tool()
    async def godot_set_main_scene(path: str) -> dict[str, Any]:
        """Set project main scene path in ProjectSettings."""
        return await _safe_call("project.set_main_scene", {"path": normalize_res_path(path)})


    @mcp.tool()
    async def godot_list_input_actions() -> dict[str, Any]:
        """List project InputMap actions with configured events."""
        return await _safe_call("project.inputmap.list", {})


    @mcp.tool()
    async def godot_set_input_action(
        action: str,
        events: list[dict[str, Any]],
        deadzone: float = 0.5,
        replace: bool = True,
    ) -> dict[str, Any]:
        """Create or update InputMap action events."""
        return await _safe_call(
            "project.inputmap.set",
            {
                "action": action,
                "events": events,
                "deadzone": deadzone,
                "replace": replace,
            },
        )


    @mcp.tool()
    async def godot_erase_input_action(action: str, ignore_missing: bool = True) -> dict[str, Any]:
        """Remove an InputMap action from project settings."""
        return await _safe_call(
            "project.inputmap.erase",
            {
                "action": action,
                "ignore_missing": ignore_missing,
            },
        )


    @mcp.tool()
    async def godot_list_autoloads() -> dict[str, Any]:
        """List configured autoload entries."""
        return await _safe_call("project.autoload.list", {})


    @mcp.tool()
    async def godot_add_autoload(
        name: str,
        path: str,
        singleton: bool = True,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        """Add or overwrite a project autoload entry."""
        return await _safe_call(
            "project.autoload.add",
            {
                "name": name,
                "path": normalize_res_path(path),
                "singleton": singleton,
                "overwrite": overwrite,
            },
        )


    @mcp.tool()
    async def godot_remove_autoload(name: str, ignore_missing: bool = True) -> dict[str, Any]:
        """Remove a project autoload entry."""
        return await _safe_call(
            "project.autoload.remove",
            {
                "name": name,
                "ignore_missing": ignore_missing,
            },
        )


    @mcp.tool()
    async def godot_play() -> dict[str, Any]:
        """Start play mode in the editor."""
        return await _safe_call("project.play")


    @mcp.tool()
    async def godot_stop() -> dict[str, Any]:
        """Stop play mode in the editor."""
        return await _safe_call("project.stop")


    @mcp.tool()
    async def godot_reload_project() -> dict[str, Any]:
        """Reload the currently open Godot project/editor session."""
        return await _safe_call("project.reload")


    @mcp.tool()
    async def godot_build(
        backend: str = "auto",
        configuration: str = "",
        target: str = "",
        command: str = "",
        args: list[str] | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Trigger project build (guarded) using auto/dotnet/export/command backend."""
        started_at = time.time()
        trace_id = _new_trace_id()
        try:
            payload = _validate_build_request(
                backend=backend,
                configuration=configuration,
                target=target,
                command=command,
                args=args,
                dry_run=dry_run,
            )
        except MCPValidationError as exc:
            err = _err("project.build", str(exc), error_category="validation", retryable=False)
            return _attach_response_meta(err, trace_id=trace_id, started_at=started_at, phase="execute")
        return await _safe_call("project.build", payload)


    @mcp.tool()
    async def godot_undo_begin_action(name: str = "mcp_action") -> dict[str, Any]:
        """Open an undo action scope for subsequent mutations."""
        return await _safe_call("undo.begin_action", {"name": name})


    @mcp.tool()
    async def godot_undo_end_action() -> dict[str, Any]:
        """Close current undo action scope without rollback."""
        return await _safe_call("undo.end_action")


    @mcp.tool()
    async def godot_undo_commit() -> dict[str, Any]:
        """Commit current undo action scope and keep applied changes."""
        return await _safe_call("undo.commit")


    @mcp.tool()
    async def godot_undo_rollback(force: bool = False) -> dict[str, Any]:
        """Rollback current undo action scope. Guarded by default."""
        params: dict[str, Any] = {}
        if force:
            params["__confirmed"] = True
        return await _safe_call("undo.rollback", params)


    @mcp.tool()
    async def godot_get_diagnostics(limit: int = 50) -> dict[str, Any]:
        """Return recent warnings and errors from bridge diagnostics."""
        started_at = time.time()
        trace_id = _new_trace_id()
        clamped = clamp_limit(limit, 50, 1, MAX_DIAGNOSTICS)
        errors = await _safe_call("diagnostics.get_errors", {"limit": clamped})
        warnings = await _safe_call("diagnostics.get_warnings", {"limit": clamped})
        response = {
            "ok": errors.get("ok") and warnings.get("ok"),
            "errors": errors,
            "warnings": warnings,
        }
        return _attach_response_meta(response, trace_id=trace_id, started_at=started_at, phase="verify")


    @mcp.tool()
    async def godot_capture_editor_screenshot(
        format: str = "png",
        include_base64: bool = False,
        max_base64_bytes: int = 0,
    ) -> dict[str, Any]:
        """Capture editor viewport screenshot (opt-in, no automatic capture)."""
        return await _safe_call(
            "screenshot.capture_editor",
            {
                "format": format,
                "include_base64": include_base64,
                "max_base64_bytes": max(0, max_base64_bytes),
            },
        )


    @mcp.tool()
    async def godot_capture_game_screenshot(
        format: str = "png",
        include_base64: bool = False,
        max_base64_bytes: int = 0,
    ) -> dict[str, Any]:
        """Capture running game screenshot (requires play mode)."""
        return await _safe_call(
            "screenshot.capture_game",
            {
                "format": format,
                "include_base64": include_base64,
                "max_base64_bytes": max(0, max_base64_bytes),
            },
        )


    @mcp.tool()
    async def godot_tail_runtime_logs(limit: int = 200, level: str = "all") -> dict[str, Any]:
        """Tail latest runtime log lines from Godot user logs."""
        return await _safe_call(
            "runtime.logs.tail",
            {
                "limit": clamp_limit(limit, 200, 1, MAX_RUNTIME_LOGS),
                "level": level,
            },
        )


    @mcp.tool()
    async def godot_stream_runtime_logs(
        cursor: int = 0,
        level: str = "all",
        limit: int = 200,
        source_file: str = "",
    ) -> dict[str, Any]:
        """Stream runtime logs incrementally using a cursor returned by previous call."""
        payload: dict[str, Any] = {
            "cursor": max(0, int(cursor)),
            "level": level,
            "limit": clamp_limit(limit, 200, 1, MAX_RUNTIME_LOGS),
        }
        if source_file.strip():
            payload["source_file"] = source_file.strip()
        return await _safe_call("runtime.logs.stream", payload)


    @mcp.tool()
    async def godot_get_runtime_parse_errors(limit: int = 100) -> dict[str, Any]:
        """Extract parse/script/runtime error entries from latest runtime logs."""
        return await _safe_call(
            "runtime.logs.parse_errors",
            {
                "limit": clamp_limit(limit, 100, 1, MAX_RUNTIME_LOGS),
            },
        )


    @mcp.tool()
    async def godot_get_runtime_debugger_snapshot(limit: int = 120) -> dict[str, Any]:
        """Get consolidated runtime/debugger snapshot: logs, parse errors, bridge diagnostics, and play state."""
        return await _safe_call(
            "runtime.debugger.snapshot",
            {
                "limit": clamp_limit(limit, 120, 1, MAX_RUNTIME_LOGS),
            },
        )


    @mcp.tool()
    async def godot_get_runtime_errors_delta(
        baseline: str = "default",
        limit: int = 200,
        reset: bool = False,
        update_baseline: bool = True,
    ) -> dict[str, Any]:
        """Return error/warning deltas vs a named baseline and optionally update baseline."""
        return await _safe_call(
            "runtime.errors.delta",
            {
                "baseline": baseline.strip() or "default",
                "limit": clamp_limit(limit, 200, 1, MAX_RUNTIME_LOGS),
                "reset": bool(reset),
                "update_baseline": bool(update_baseline),
            },
        )


    @mcp.tool()
    async def godot_ping_game(timeout_ms: int = 3000) -> dict[str, Any]:
        """Ping the running game through the debugger channel."""
        return await _safe_call("runtime.ping_game", {"timeout_ms": clamp_limit(timeout_ms, 3000, 100, 10000)})


    @mcp.tool()
    async def godot_eval_runtime(expr: str, timeout_ms: int = 3000) -> dict[str, Any]:
        """Evaluate a GDScript expression inside the running game."""
        clean_expr = expr.strip()
        if not clean_expr:
            started_at = time.time()
            trace_id = _new_trace_id()
            err = _err("runtime.eval", "expr must not be empty", error_category="validation", retryable=False)
            return _attach_response_meta(err, trace_id=trace_id, started_at=started_at, phase="execute")
        return await _safe_call(
            "runtime.eval",
            {"expr": clean_expr, "timeout_ms": clamp_limit(timeout_ms, 3000, 100, 10000)},
        )


    @mcp.tool()
    async def godot_inspect_runtime_node(
        node_path: str,
        property: str,
        timeout_ms: int = 3000,
    ) -> dict[str, Any]:
        """Read a runtime node property value from the running game."""
        return await _safe_call(
            "runtime.node.get_property",
            {
                "node_path": node_path.strip(),
                "property": property.strip(),
                "timeout_ms": clamp_limit(timeout_ms, 3000, 100, 10000),
            },
        )


    @mcp.tool()
    async def godot_call_runtime_method(
        node_path: str,
        method: str,
        args: list[Any] | None = None,
        timeout_ms: int = 3000,
    ) -> dict[str, Any]:
        """Call a method on a runtime node in the running game."""
        return await _safe_call(
            "runtime.node.call_method",
            {
                "node_path": node_path.strip(),
                "method": method.strip(),
                "args": args or [],
                "timeout_ms": clamp_limit(timeout_ms, 3000, 100, 10000),
            },
        )


    @mcp.tool()
    async def godot_find_runtime_nodes(
        node_type: str = "",
        group: str = "",
        name_contains: str = "",
        timeout_ms: int = 3000,
    ) -> dict[str, Any]:
        """Find runtime scene-tree nodes by type, group, or name filter."""
        clean_type = node_type.strip()
        clean_group = group.strip()
        clean_name = name_contains.strip()
        if not any([clean_type, clean_group, clean_name]):
            started_at = time.time()
            trace_id = _new_trace_id()
            err = _err(
                "runtime.node.find",
                "At least one of node_type, group, or name_contains must be non-empty",
                error_category="validation",
                retryable=False,
            )
            return _attach_response_meta(err, trace_id=trace_id, started_at=started_at, phase="execute")
        return await _safe_call(
            "runtime.node.find",
            {
                "type": clean_type,
                "group": clean_group,
                "name_contains": clean_name,
                "timeout_ms": clamp_limit(timeout_ms, 3000, 100, 10000),
            },
        )


    @mcp.tool()
    async def godot_run_behavior_checks(
        checks: list[dict[str, Any]],
        timeout_ms: int = 3000,
    ) -> dict[str, Any]:
        """Run runtime behavior checks (GDScript expressions) against the running game."""
        try:
            validated = [validate_behavior_check(item) for item in checks]
        except MCPValidationError as exc:
            started_at = time.time()
            trace_id = _new_trace_id()
            err = _err("runtime.behavior.check", str(exc), error_category="validation", retryable=False)
            return _attach_response_meta(err, trace_id=trace_id, started_at=started_at, phase="execute")
        return await _safe_call(
            "runtime.behavior.check",
            {
                "checks": [item.to_dict() for item in validated],
                "timeout_ms": clamp_limit(timeout_ms, 3000, 100, 10000),
            },
        )


    @mcp.tool()
    async def godot_observe_and_assert(
        run_seconds: float = 1.0,
        log_limit: int = 200,
        checks: list[dict[str, Any]] | None = None,
        capture_screenshot: bool | None = None,
        stop_on_fail: bool = True,
    ) -> dict[str, Any]:
        """Run observe_after_play and optional runtime behavior checks in a single call."""
        validated_checks: list[BehaviorCheck] | None = None
        if checks:
            try:
                validated_checks = [validate_behavior_check(item) for item in checks]
            except MCPValidationError as exc:
                started_at = time.time()
                trace_id = _new_trace_id()
                err = _err("observe_and_assert", str(exc), error_category="validation", retryable=False)
                return _attach_response_meta(err, trace_id=trace_id, started_at=started_at, phase="verify")
        return await _run_observe_and_assert(
            safe_call=_safe_call,
            run_seconds=run_seconds,
            log_limit=log_limit,
            checks=validated_checks,
            capture_screenshot=capture_screenshot,
            stop_on_fail=stop_on_fail,
        )


    @mcp.tool()
    async def godot_workflow_run_observe_verify(
        scene_path: str = "",
        run_seconds: float = 1.5,
        capture_screenshot: bool | None = None,
        capture_mode: str = "",
        log_limit: int = 200,
    ) -> dict[str, Any]:
        """Run project, observe logs/errors, optionally capture screenshot, and return verification verdict."""
        started_at = time.time()
        trace_id = _new_trace_id()
        timeline: list[dict[str, Any]] = []

        if scene_path.strip():
            opened = await _safe_call("scene.open", {"path": normalize_res_path(scene_path)})
            timeline.append(_step_entry("scene.open", opened))
            if not opened.get("ok", False):
                response = {
                    "ok": False,
                    "timeline": timeline,
                    "error": "Failed to open scene before runtime observation",
                }
                return _attach_response_meta(response, trace_id=trace_id, started_at=started_at, phase="verify")

        observe_payload: dict[str, Any] = {
            "run_seconds": max(0.0, float(run_seconds)),
            "log_limit": clamp_limit(log_limit, 200, 1, MAX_RUNTIME_LOGS),
        }
        if capture_screenshot is not None:
            observe_payload["capture_screenshot"] = bool(capture_screenshot)
        if capture_mode.strip():
            observe_payload["capture_mode"] = capture_mode.strip()

        observed = await _safe_call(
            "runtime.observe_after_play",
            observe_payload,
        )
        timeline.append(_step_entry("runtime.observe_after_play", observed))

        verdict = ""
        if observed.get("ok"):
            verdict = str(observed.get("result", {}).get("verdict", ""))
        ok = bool(observed.get("ok", False)) and verdict != "fail"
        response = {
            "ok": ok,
            "verdict": verdict,
            "observe": observed,
            "timeline": timeline,
        }
        return _attach_response_meta(response, trace_id=trace_id, started_at=started_at, phase="verify")


    @mcp.tool()
    async def godot_capabilities() -> dict[str, Any]:
        """Return bridge capabilities and feature flags."""
        return await _safe_call("capabilities.get")


    @mcp.tool()
    async def godot_session_state() -> dict[str, Any]:
        """Return live bridge session state snapshot."""
        return await _safe_call("session.get_state")


    @mcp.tool()
    async def godot_get_session_auto_capture() -> dict[str, Any]:
        """Get session-level runtime auto-capture settings."""
        return await _safe_call("session.auto_capture.get")


    @mcp.tool()
    async def godot_set_session_auto_capture(
        enabled: bool | None = None,
        mode: str = "",
        format: str = "",
        include_base64: bool | None = None,
        max_base64_bytes: int | None = None,
    ) -> dict[str, Any]:
        """Set session-level runtime auto-capture defaults used by observe workflow when not overridden."""
        payload: dict[str, Any] = {}
        if enabled is not None:
            payload["enabled"] = bool(enabled)
        if mode.strip():
            payload["mode"] = mode.strip()
        if format.strip():
            payload["format"] = format.strip()
        if include_base64 is not None:
            payload["include_base64"] = bool(include_base64)
        if max_base64_bytes is not None:
            payload["max_base64_bytes"] = max(0, max_base64_bytes)
        return await _safe_call("session.auto_capture.set", payload)


    @mcp.tool()
    async def godot_preflight_check(write_probe: bool = False) -> dict[str, Any]:
        """Run readiness checks for a live MCP+Godot session."""
        return await _run_preflight_check(safe_call=_safe_call, write_probe=write_probe)


    @mcp.tool()
    async def godot_workflow_scene_script_play(
        scene_path: str,
        node_name: str = "GeneratedNode",
        node_type: str = "Node2D",
        parent_path: str = ".",
        node_properties: dict[str, Any] | None = None,
        script_path: str = "",
        script_template: str = "node",
        script_class_name: str = "GeneratedScript",
        auto_stop: bool = True,
        wait_seconds: float = 1.0,
        dry_run: bool = False,
        idempotency_key: str = "",
    ) -> dict[str, Any]:
        """Run scene -> node -> script -> play -> diagnostics workflow."""
        return await _run_scene_script_play_workflow(
            safe_call=_safe_call,
            scene_path=scene_path,
            node_name=node_name,
            node_type=node_type,
            parent_path=parent_path,
            node_properties=node_properties,
            script_path=script_path,
            script_template=script_template,
            script_class_name=script_class_name,
            auto_stop=auto_stop,
            wait_seconds=wait_seconds,
            dry_run=dry_run,
            idempotency_key=idempotency_key,
        )


    @mcp.tool()
    async def godot_workflow_agentic_test_loop(
        scene_path: str = "",
        max_iterations: int = 3,
        run_seconds: float = 1.0,
        log_limit: int = 200,
        capture_screenshot: bool | None = None,
        capture_mode: str = "",
        stop_on_pass: bool = True,
        include_intent_suggestions: bool = True,
        baseline_name: str = "",
        behavior_checks: list[dict[str, Any]] | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Iterative run-observe loop with snapshot/delta and optional intent suggestions."""
        return await _run_agentic_test_loop(
            safe_call=_safe_call,
            scene_path=scene_path,
            max_iterations=max_iterations,
            run_seconds=run_seconds,
            log_limit=log_limit,
            capture_screenshot=capture_screenshot,
            capture_mode=capture_mode,
            stop_on_pass=stop_on_pass,
            include_intent_suggestions=include_intent_suggestions,
            baseline_name=baseline_name,
            behavior_checks=behavior_checks,
            dry_run=dry_run,
        )


    @mcp.tool()
    async def godot_workflow_debug_fix_loop(
        script_path: str,
        new_content: str,
        create_backup: bool = True,
        auto_run: bool = True,
        wait_seconds: float = 1.0,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Run diagnostics -> script update -> play/stop -> diagnostics comparison."""
        return await _run_debug_fix_loop(
            safe_call=_safe_call,
            script_path=script_path,
            new_content=new_content,
            create_backup=create_backup,
            auto_run=auto_run,
            wait_seconds=wait_seconds,
            dry_run=dry_run,
        )


    @mcp.tool()
    async def godot_checkpoint_create(
        name: str,
        paths: list[str] | None = None,
        include_scene_files: bool = True,
        include_script_files: bool = True,
    ) -> dict[str, Any]:
        """Create a lightweight text checkpoint for selected project files."""
        return await _checkpoint_create(
            safe_call=_safe_call,
            name=name,
            paths=paths,
            include_scene_files=include_scene_files,
            include_script_files=include_script_files,
        )


    @mcp.tool()
    async def godot_checkpoint_restore(name: str) -> dict[str, Any]:
        """Restore a previously created checkpoint."""
        return await _checkpoint_restore(safe_call=_safe_call, name=name)


    @mcp.tool()
    async def godot_confirm_and_execute(token: str, action: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        """Confirm and execute a previously guarded action."""
        started_at = time.time()
        trace_id = _new_trace_id()
        try:
            item = CONFIRMATIONS.consume(token, action)
        except MCPValidationError as exc:
            err = _err(action, str(exc), error_category="validation", retryable=False)
            return _attach_response_meta(err, trace_id=trace_id, started_at=started_at, phase="execute")

        merged_payload = dict(item.payload)
        if payload:
            merged_payload.update(payload)
        merged_payload["__confirmed"] = True

        try:
            result = await CLIENT.call(action, merged_payload)
            response = {
                "ok": True,
                "method": action,
                "result": result,
                "confirmed_token": token,
            }
            return _attach_response_meta(response, trace_id=trace_id, started_at=started_at, phase="execute")
        except GodotRPCError as exc:
            category, retryable = _classify_exception(exc, code=exc.code)
            err = _err(action, exc.message, code=exc.code, data=exc.data, error_category=category, retryable=retryable)
            return _attach_response_meta(err, trace_id=trace_id, started_at=started_at, phase="execute")
        except GodotTransportError as exc:
            category, retryable = _classify_exception(exc)
            err = _err(action, str(exc), error_category=category, retryable=retryable)
            return _attach_response_meta(err, trace_id=trace_id, started_at=started_at, phase="execute")


if __name__ == "__main__":
    if mcp is None:  # pragma: no cover - runtime dependency guard
        raise SystemExit(f"Missing MCP dependency: {_MCP_IMPORT_ERROR}")
    mcp.run(transport="stdio")
