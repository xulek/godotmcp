"""Typed schemas and validation helpers for the Godot MCP server."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass
import secrets
import time
from typing import Any


MAX_SEARCH_RESULTS = 2000
MAX_DIAGNOSTICS = 200
MAX_RUNTIME_LOGS = 2000

# Public set of all action names that have a guard rule.
# Kept for external inspection (e.g. tests, documentation generators).
# The authoritative source of truth is GUARD_RULES defined further below;
# both must stay in sync.
GUARDED_ACTIONS = {
    "node.remove",
    "filesystem.write_text",
    "filesystem.write_text_batch",
    "script.set_text",
    "scene.instances.replace",
    "scene.owners.repair",
    "resource.batch_replace_paths",
    "resource.move",
    "resource.rename",
    "script.refactor.rename_symbol",
    "script.refactor.organize_regions",
    "inspector.batch.apply",
    "inspector.preset.apply",
    "editor.docks.layout.set",
    "editor.inspector.batch_edit",
    "undo.rollback",
    "project.build",
}


class MCPValidationError(ValueError):
    """Raised when MCP input data does not satisfy validation constraints."""


@dataclass(slots=True)
class NodeRef:
    scene_path: str
    node_path: str
    node_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class PropertyPatch:
    path: str
    value: Any
    type_hint: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class DiagnosticEntry:
    level: str
    message: str
    source: str
    file: str | None = None
    line: int | None = None
    column: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class GuardedAction:
    action: str
    risk_level: str
    reason: str
    token: str
    expires_at: float
    payload: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class BehaviorCheck:
    """A single runtime behavioral assertion."""

    description: str
    expr: str
    expected: bool = True
    delay_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class Capabilities:
    godot_version: str
    supported_methods: list[str]
    limits: dict[str, int]
    feature_flags: dict[str, bool]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def validate_behavior_check(raw: dict[str, Any]) -> BehaviorCheck:
    """Parse and validate a behavior-check payload."""

    description = str(raw.get("description", "")).strip()
    if not description:
        raise MCPValidationError("BehaviorCheck.description must not be empty")

    expr = str(raw.get("expr", "")).strip()
    if not expr:
        raise MCPValidationError("BehaviorCheck.expr must not be empty")

    expected = bool(raw.get("expected", True))
    delay_ms = max(0, int(raw.get("delay_ms", 0)))
    return BehaviorCheck(
        description=description,
        expr=expr,
        expected=expected,
        delay_ms=delay_ms,
    )


class ConfirmationStore:
    """In-memory token store for guarded actions.

    Parameters
    ----------
    ttl_seconds:
        How long each issued token stays valid before expiry.
    max_tokens:
        Maximum number of live (unexpired) tokens that can exist simultaneously.
        Prevents unbounded memory growth when clients repeatedly request
        confirmations without consuming them.  Expired tokens are purged before
        the check, so the cap applies only to genuinely live entries.
    """

    def __init__(self, ttl_seconds: int = 120, max_tokens: int = 100) -> None:
        self._ttl_seconds = ttl_seconds
        self._max_tokens = max_tokens
        self._tokens: dict[str, GuardedAction] = {}

    def issue(self, action: str, payload: dict[str, Any], reason: str, risk_level: str = "high") -> GuardedAction:
        self._purge_expired()
        if len(self._tokens) >= self._max_tokens:
            raise MCPValidationError(
                f"Too many pending confirmation tokens ({self._max_tokens}). "
                "Consume or wait for existing tokens to expire before issuing new ones."
            )
        token = secrets.token_urlsafe(24)
        item = GuardedAction(
            action=action,
            risk_level=risk_level,
            reason=reason,
            token=token,
            expires_at=time.time() + self._ttl_seconds,
            payload=payload,
        )
        self._tokens[token] = item
        return item

    def consume(self, token: str, action: str) -> GuardedAction:
        self._purge_expired()
        item = self._tokens.get(token)
        if item is None:
            raise MCPValidationError("Invalid or expired confirmation token")
        if item.action != action:
            raise MCPValidationError("Token action mismatch")
        del self._tokens[token]
        return item

    def peek(self, token: str) -> GuardedAction | None:
        self._purge_expired()
        return self._tokens.get(token)

    def _purge_expired(self) -> None:
        now = time.time()
        expired = [token for token, item in self._tokens.items() if item.expires_at <= now]
        for token in expired:
            del self._tokens[token]


def normalize_res_path(path: str) -> str:
    normalized = path.strip()
    if not normalized:
        raise MCPValidationError("Path is empty")

    if _looks_absolute(normalized):
        raise MCPValidationError("Absolute paths are not allowed")

    if normalized.startswith("res://"):
        if ".." in normalized:
            raise MCPValidationError("Path traversal is not allowed")
        return normalized

    if normalized.startswith("./"):
        normalized = normalized[2:]

    if ".." in normalized:
        raise MCPValidationError("Path traversal is not allowed")

    normalized = normalized.lstrip("/")
    return f"res://{normalized}"


def clamp_limit(value: int | None, default: int, minimum: int, maximum: int) -> int:
    if value is None:
        value = default
    return max(minimum, min(maximum, int(value)))


def validate_node_path(path: str, *, allow_dot: bool = True) -> str:
    """Validate and normalise a scene-tree node path.

    Node paths are relative paths inside the scene tree, e.g. ``"."`` (current
    node), ``"Child"`` or ``"Parent/Child"``.  They are *not* ``res://`` resource
    paths; use :func:`normalize_res_path` for those.

    Parameters
    ----------
    path:
        Raw node path string provided by the caller.
    allow_dot:
        Whether ``"."`` (self-reference) is accepted.  Some operations that
        mutate or delete nodes should reject self-references.

    Raises
    ------
    MCPValidationError
        If the path is empty, contains path-traversal sequences, or is ``"."``
        when ``allow_dot=False``.
    """
    stripped = path.strip()
    if not stripped:
        raise MCPValidationError("node_path is empty")
    if ".." in stripped.split("/"):
        raise MCPValidationError("node_path must not contain '..' segments")
    if not allow_dot and stripped == ".":
        raise MCPValidationError("node_path '.' (self-reference) is not allowed for this operation")
    return stripped


def validate_animation_player_path(player_path: str) -> str:
    """Validate an AnimationPlayer node path.

    Thin wrapper around :func:`validate_node_path` with a clearer error message
    for the animation-specific context.

    Raises
    ------
    MCPValidationError
        If *player_path* is empty or invalid.
    """
    try:
        return validate_node_path(player_path)
    except MCPValidationError as exc:
        raise MCPValidationError(f"animation player_path invalid: {exc}") from exc


# ---------------------------------------------------------------------------
# Guard rule helpers
# ---------------------------------------------------------------------------

_GuardRule = Callable[[dict[str, Any]], tuple[bool, str]]


def _guard_always(reason: str) -> _GuardRule:
    """Rule factory: always require confirmation regardless of payload."""
    def _rule(_payload: dict[str, Any]) -> tuple[bool, str]:
        return True, reason
    return _rule


def _guard_dry_run(reason: str) -> _GuardRule:
    """Rule factory: require confirmation unless ``dry_run`` is True."""
    def _rule(payload: dict[str, Any]) -> tuple[bool, str]:
        if not bool(payload.get("dry_run", False)):
            return True, reason
        return False, ""
    return _rule


def _guard_node_remove(payload: dict[str, Any]) -> tuple[bool, str]:
    node_path = str(payload.get("node_path", ""))
    if node_path in {"", ".", "/root"}:
        return True, "Removing root/empty node path is high risk"
    return False, ""


def _guard_filesystem_write(payload: dict[str, Any]) -> tuple[bool, str]:
    if bool(payload.get("overwrite", False)):
        return True, "Overwriting an existing file requires confirmation"
    return False, ""


def _guard_filesystem_write_batch(payload: dict[str, Any]) -> tuple[bool, str]:
    items = payload.get("items", [])
    if isinstance(items, list):
        for item in items:
            if isinstance(item, dict) and bool(item.get("overwrite", False)):
                return True, "Batch overwrite requires confirmation"
    return False, ""


def _guard_script_set_text(payload: dict[str, Any]) -> tuple[bool, str]:
    content = str(payload.get("content", ""))
    if len(content) > 3000:
        return True, "Large script rewrite requires confirmation"
    return False, ""


# Mapping from action name to its guard rule callable.
# Adding a new guarded action only requires one entry here.
GUARD_RULES: dict[str, _GuardRule] = {
    "node.remove": _guard_node_remove,
    "filesystem.write_text": _guard_filesystem_write,
    "filesystem.write_text_batch": _guard_filesystem_write_batch,
    "script.set_text": _guard_script_set_text,
    "project.build": _guard_always("Build command is guarded"),
    "undo.rollback": _guard_always("Undo rollback can revert multiple changes and is guarded"),
    "scene.instances.replace": _guard_dry_run("Replacing scene instances mutates the scene and requires confirmation"),
    "scene.owners.repair": _guard_dry_run("Owner repair mutates scene ownership and requires confirmation"),
    "resource.batch_replace_paths": _guard_dry_run("Batch resource path replacement is guarded"),
    "resource.move": _guard_dry_run("Moving project resources is guarded"),
    "resource.rename": _guard_dry_run("Renaming project resources is guarded"),
    "script.refactor.rename_symbol": _guard_dry_run("Cross-file symbol rename is guarded"),
    "script.refactor.organize_regions": _guard_dry_run("Script region organization is guarded"),
    "inspector.batch.apply": _guard_dry_run("Batch inspector mutations are guarded"),
    "inspector.preset.apply": _guard_dry_run("Applying inspector presets is guarded"),
    "editor.docks.layout.set": _guard_dry_run("Applying editor layout is guarded"),
    "editor.inspector.batch_edit": _guard_dry_run("Batch editor inspector edits are guarded"),
}


def should_require_confirmation(action: str, payload: dict[str, Any]) -> tuple[bool, str]:
    """Return ``(requires_confirmation, reason)`` for the given guarded action.

    The ``__confirmed`` key in *payload* is an internal bypass mechanism used
    **exclusively by workflow helpers** (``_run_debug_fix_loop``, preflight
    write-probe, etc.) that already have implicit user consent baked in.
    It must **never** be surfaced to external MCP clients as a documented
    feature — doing so would allow clients to silently bypass the guard system.

    Security note: the ``__confirmed`` key is intentionally undocumented in the
    public tool schemas.  External callers that set it will have it stripped by
    the bridge or ignored; only server-side ``_execute()`` calls reach this
    function with the key set.

    Adding a new guarded action: add an entry to :data:`GUARD_RULES` above.
    """
    if bool(payload.get("__confirmed", False)):
        return False, ""

    rule = GUARD_RULES.get(action)
    if rule is None:
        return False, ""
    return rule(payload)


def _looks_absolute(path: str) -> bool:
    if path.startswith("/") or path.startswith("\\"):
        return True
    return len(path) >= 2 and path[1] == ":"
