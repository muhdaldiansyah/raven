"""Deterministic tool registry, strict argument validation, and authorization gate."""
from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
import json
import os
from pathlib import Path
import threading
from typing import TYPE_CHECKING

from raven import observations as obs
from raven.authorization import ActionClass, AuthorizationDecision, AuthorizationRequest, authorize_action
from raven.chat.history import neutralize
from .documents import FORMATS
from .execution import Execution, retained
from .read_validation import ReadDecision, assess_read, read_target

if TYPE_CHECKING:
    from .workspace import ApplyChange, Workspace

MAX_TOOL_OUTPUT_BYTES = 12_288


@dataclass(frozen=True)
class EffectRecord:
    tool_name: str
    action_class: ActionClass
    summary: str
    status: str  # "ok", "error", "denied", "cancelled", "uncertain", "unchanged", "rejected"
    detail: str = ""
    target_path: str | None = None
    exit_code: int | None = None


@dataclass(frozen=True)
class Evidence:
    """An exact value computed by Raven's own code, and the file versions it was derived from."""
    value: str
    sources: tuple[tuple[str, tuple], ...] = ()
    label: str = ""  # from validated parts only: never cell text
    group: tuple[tuple[str, str], ...] = ()  # untrusted data, never place in instructions
    metric: str = ""
    operation: str = ""
    unit: str = ""
    currency: str = ""
    scale: str = ""
    parents: tuple[str, ...] = ()
    view: str = ""


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    output: str
    error: str = ""
    action_class: ActionClass = ActionClass.READ_ONLY
    effect_status: str = "ok"
    truncated: bool = False
    target_path: str | None = None
    exit_code: int | None = None
    summary: str = ""
    code: str = ""
    source_changed: bool = False
    stdout: str = ""
    stderr: str = ""
    stdout_truncated: bool | None = None
    guidance: str = ""
    rejection_attempts: int = 0
    evidence: tuple[Evidence, ...] = ()  # exact values the turn may offer by ID to later operations
    consumed: frozenset[str] | None = None  # request numbers this checked operation used
    references: tuple[str, ...] = ()  # result IDs this operation actually used
    group_rows: tuple[dict, ...] = ()  # one numeric total per row, in evidence order
    arguments: str = ""  # JSON arguments as executed after Raven's binding (paths, result IDs)
    pdf_pages: tuple[tuple[int, int], ...] = ()  # (physical page, first visible line) in this window
    next_cursor: str | None = None
    execution: Execution | None = None


@dataclass(frozen=True)
class ToolContext:
    """Trusted inputs to a handler, separate from the model's validated arguments."""
    cancel_event: threading.Event | None
    question: str
    apply_change: ApplyChange | None
    evidence: dict[str, Evidence] | None = None
    workspace: Workspace | None = None


def object_schema(required: list[str], **properties) -> dict:
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, object]
    action_class: ActionClass
    handler: Callable[[dict[str, object], ToolContext], ToolResult]
    describe_action: Callable[[dict[str, object]], tuple[str, ActionClass, str]] | None = None
    requires_workspace: bool = True
    workspace: Workspace | None = None


class EffectLedger:
    """Thread-safe bounded ledger of actual tool effects that survives turn cancellation."""

    def __init__(self, max_records: int = 128) -> None:
        self._lock = threading.Lock()
        self._records: deque[EffectRecord] = deque(maxlen=max_records)
        self._sequence = 0
        self._command_missing = False
        self._turn = 0
        self._artifact_turn = -1
        self._targets: set[str] = set()
        self._runs: deque[Execution] = deque(maxlen=12)

    def begin_turn(self):
        with self._lock:
            self._turn += 1

    def artifact(self):
        with self._lock:
            return next(iter(self._targets)) if len(self._targets) == 1 else ""

    def latest(self) -> Execution | None:
        with self._lock:
            return self._runs[-1] if self._runs and not self._command_missing else None

    def missing_command(self):
        with self._lock:
            return self._command_missing

    def record(self, entry: EffectRecord, run: Execution | None = None) -> Execution | None:
        with self._lock:
            self._records.append(entry)
            self._sequence += 1
            if entry.tool_name == "run_command":
                self._command_missing = run is None
            if run or (entry.target_path and entry.status == "ok"):
                if self._artifact_turn != self._turn:
                    self._targets.clear()
                    self._artifact_turn = self._turn
                name = run.script if run else entry.target_path
                if entry.tool_name == "delete_file":
                    self._targets.discard(name)
                else:
                    if len(self._targets) < 2:
                        self._targets.add(name)
            if run:
                run = replace(run, key=f"R{self._sequence}", turn=self._turn)
                self._runs.append(run)
                return run
        return None

    def position(self) -> int:
        with self._lock:
            return self._sequence

    def snapshot(self, *, since: int = 0) -> tuple[EffectRecord, ...]:
        with self._lock:
            start = max(0, len(self._records) - (self._sequence - since))
            return tuple(self._records)[start:]

    def clear(self) -> None:
        with self._lock:
            self._records.clear()
            self._command_missing = False
            self._runs.clear()
            self._targets.clear()


def strict_parse_arguments(raw: str) -> dict[str, object]:
    """Parse tool arguments strictly: JSON object, no duplicate keys, no NaN/Infinity."""
    if not isinstance(raw, str) or "\0" in raw:
        raise ValueError("Tool arguments must be valid UTF-8 JSON text")
    text = raw.strip() or "{}"

    def _no_dupes(pairs: list[tuple[str, object]]) -> dict[str, object]:
        obj: dict[str, object] = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError(f"Duplicate argument key: {key}")
            obj[key] = value
        return obj

    def _bad_constant(token: str) -> None:
        raise ValueError(f"Non-finite JSON constant not allowed: {token}")

    parsed = json.loads(text, object_pairs_hook=_no_dupes, parse_constant=_bad_constant)
    if not isinstance(parsed, dict):
        raise ValueError("Tool arguments must decode to a JSON object")
    return parsed


def validate_arguments(schema: dict[str, object], args: dict[str, object]) -> None:
    """Deterministically validate parsed arguments against a flat JSON Schema object."""
    props = schema.get("properties", {})
    if not isinstance(props, dict):
        raise ValueError("Invalid tool schema")
    required = schema.get("required", [])
    for req in required:
        if req not in args:
            raise ValueError(f"Missing required argument: {req}")
    if schema.get("additionalProperties") is False:
        unknown = [k for k in args if k not in props]
        if unknown:
            raise ValueError(f"Unexpected argument(s): {', '.join(sorted(unknown))}")
    for key, value in args.items():
        if key not in props:
            continue
        spec = props[key]
        expected = spec.get("type")
        if expected == "string":
            if not isinstance(value, str) or "\0" in value:
                raise ValueError(f"Argument '{key}' must be a string without NUL bytes")
        elif expected == "integer":
            if type(value) is not int:
                raise ValueError(f"Argument '{key}' must be an integer")
            if "minimum" in spec and value < spec["minimum"]:
                raise ValueError(f"Argument '{key}' must be >= {spec['minimum']}")
            if "maximum" in spec and value > spec["maximum"]:
                raise ValueError(f"Argument '{key}' must be <= {spec['maximum']}")
        elif expected == "boolean":
            if type(value) is not bool:
                raise ValueError(f"Argument '{key}' must be a boolean")
        elif expected == "number":
            if type(value) not in (int, float):
                raise ValueError(f"Argument '{key}' must be a number")
        elif expected == "array":
            if not isinstance(value, list):
                raise ValueError(f"Argument '{key}' must be a JSON array")


def bound_tool_output(text: str, *, max_bytes: int = MAX_TOOL_OUTPUT_BYTES) -> tuple[str, bool]:
    """Neutralize template control markers and cap tool output bytes for model context."""
    safe = neutralize(text.replace("\0", ""))
    encoded = safe.encode("utf-8", errors="replace")
    if len(encoded) <= max_bytes:
        return safe, False
    marker = "\n... [output truncated]"
    budget = max(0, max_bytes - len(marker.encode("utf-8")))
    clipped = encoded[:budget].decode("utf-8", errors="ignore")
    return clipped + marker, True


def _one_time_scope(name, args, root):
    """Identify the full operation before any handler can inspect a target."""
    path = args.get("path", ".")
    suffix = Path(path).suffix.lower()
    label = {
        "list_files": "List recursively",
        "search_files": "Search contents recursively",
        "read_file": "Read",
        "query_csv": "Analyze CSV",
        "write_file": "Write (may overwrite)" if args.get("overwrite") and suffix not in FORMATS else "Create",
        "edit_file": "Append PDF pages to" if suffix == ".pdf" and not args.get("old_text") else "Edit",
        "delete_file": "Permanently delete",
    }.get(name, name)
    absolute = Path(path).is_absolute()
    summary = f"{label} {path!r} once?" if absolute else f"{label} {path!r} once in {root!r}?"
    if name == "edit_file" and suffix not in FORMATS:
        edit = args["old_text"] + args["new_text"]
        if "\n" in edit and "\r" not in edit:
            summary += " In files with only CRLF endings, this edit uses CRLF."
    # repr keeps embedded control characters and newlines out of the prompt.
    preview = [f"{key} = {value!r}" for key, value in args.items() if key != "path"]
    if name in {"write_file", "edit_file"}:
        if not absolute or Path(path).is_relative_to(root):
            preview.append("Includes checking local verification settings (.raven-verify.json).")
    elif name != "delete_file":
        preview.append("Small results can stay in this RAM conversation until reset.")
        if name == "query_csv":
            preview.append("Reusing a result checks this file’s identity and timestamps.")
        if name == "read_file":
            preview.append("For PDFs, Raven caches the last extraction in RAM until replacement or reset.")
    return summary, "\n".join(preview)


class ToolRegistry:
    """Shared deterministic tool registry with strict validation and authorization."""

    def __init__(self, *, confirm_reads: bool = False) -> None:
        self.confirm_reads = confirm_reads
        self.bound: dict[str, str] = {}  # invented /workspace/ paths whose read Raven bound, to the file read
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if not spec.name or spec.name in self._tools:
            raise ValueError(f"Invalid or duplicate tool name: {spec.name!r}")
        if not callable(spec.handler):
            raise ValueError("Expected a tool handler")
        self._tools[spec.name] = spec

    def schemas(self) -> list[dict[str, object]]:
        def visible_parameters(spec):
            if not self.confirm_reads:
                return spec.parameters
            props = {k: {"type": v["type"]} for k, v in spec.parameters["properties"].items()}
            return dict(spec.parameters, properties=props)

        return [
            {
                "type": "function",
                "function": {
                    "name": spec.name,
                    "description": spec.description,
                    "parameters": visible_parameters(spec),
                },
            }
            for spec in self._tools.values()
        ]

    @obs.dispatch
    def dispatch(
        self,
        name: str,
        raw_arguments: str,
        *,
        authorizer: Callable[[AuthorizationRequest], AuthorizationDecision] | None = None,
        cancel_event: threading.Event | None = None,
        question: str = "",
        untrusted: Iterable[str] = (),
        workspace_root: str = "",
        ledger: EffectLedger | None = None,
        apply_change: ApplyChange | None = None,
        evidence: dict[str, Evidence] | None = None,
        exact_path: bool = False,
    ) -> tuple[ToolResult, EffectRecord]:
        if cancel_event is not None and cancel_event.is_set():
            raise KeyboardInterrupt

        def _record(res: ToolResult, eff: EffectRecord) -> tuple[ToolResult, EffectRecord]:
            if ledger is not None:
                item = ledger.record(eff, res.execution)
                if item:
                    retained(item)
                    res = replace(res, execution=item)
            return res, eff

        spec = self._tools.get(name)
        if spec is None:
            msg = f"Unknown tool: {name}"
            res = ToolResult(ok=False, output="", error=msg, effect_status="error", summary=f"unknown tool {name}")
            # Only registered names are trusted metadata for owner-reviewed lessons.
            return _record(res, EffectRecord("unknown", ActionClass.READ_ONLY, res.summary, "error", msg))

        read = name == "read_file" and spec.requires_workspace
        args = None
        try:
            args = strict_parse_arguments(raw_arguments)
            validate_arguments(spec.parameters, args)
            for value in args.values():
                if isinstance(value, str):
                    value.encode("utf-8")
        except (ValueError, RecursionError) as exc:
            if read and args is not None and "path" not in args:
                return _record(*_read_stop(ReadDecision.CLARIFY))
            msg = f"Invalid arguments for {name}: {exc}"
            res = ToolResult(ok=False, output="", error=msg, action_class=spec.action_class,
                             effect_status="error", summary=f"{name} (invalid arguments)")
            return _record(res, EffectRecord(name, spec.action_class, res.summary, "error", msg))

        # Use the handler's actual root, never a caller-supplied grant. No filesystem probes here.
        external = False
        bound = ""
        if spec.workspace is not None:
            workspace_root = str(spec.workspace.root)
            if "path" in args:
                target = read_target(args["path"], workspace_root)
                external = target.is_absolute()
                if (external and target.parts[1:2] == ("workspace",) and len(target.parts) > 2
                        and spec.action_class == ActionClass.READ_ONLY and not self.confirm_reads
                        and isinstance(args["path"], str) and args["path"] not in question):
                    # A container-style root the model invented (/workspace/x) means this workspace.
                    # Lexical only: no probe outside the root, and access can only narrow.
                    bound, target, external = args["path"], Path(*target.parts[2:]), False
                    args["path"] = str(target)
                    if len(self.bound) < 64:
                        self.bound[bound] = args["path"]
                elif external and self.bound.get(args["path"]) and args["path"] not in question:
                    # The exact path whose read Raven bound names the file that was read. Approval shows it.
                    bound, args["path"] = args["path"], self.bound[args["path"]]
                    target, external = Path(args["path"]), False
                if external or Path(args["path"]).parts[:1] == ("..",):
                    args["path"] = str(target)
                elif Path(args["path"]).is_absolute():
                    args["path"] = str(spec.workspace.root / target)

        if read:
            verdict, reason = assess_read(question, args["path"], workspace_root, untrusted)
            if verdict is not ReadDecision.PASS:
                return _record(*_read_stop(verdict, reason, args["path"], workspace_root))

        # Bind a missing path to the one file it unambiguously names before approval, so the person
        # approves the real target. Only where listing is already allowed, and never for writes.
        resolved = (f"Raven took {bound!r} as {args['path']!r} in this workspace. Use {args['path']!r}."
                    if bound else "")
        locating = (not exact_path and spec.workspace is not None and not self.confirm_reads and not external
                    and isinstance(args.get("path"), str))
        if locating and spec.action_class == ActionClass.READ_ONLY:
            located, _ = spec.workspace.locate(args["path"], cancel_event)
            if located is not None:
                resolved = f"Raven resolved {args['path']!r} to the existing {located!r}. Use that path."
                args["path"] = located

        if spec.describe_action is not None:
            summary, action_class, preview = spec.describe_action(args)
        else:
            summary, action_class, preview = name, spec.action_class, ""

        if cancel_event is not None and cancel_event.is_set():
            raise KeyboardInterrupt

        obs.emit("tool_validated", "registry", name=obs.tool(name), level="DEBUG",
                 target=obs.tag(args.get("path")), external=external, private={"resolved": args})
        one_time = external or (self.confirm_reads and spec.requires_workspace)
        if one_time or name in {"write_file", "edit_file", "delete_file"}:
            summary, preview = _one_time_scope(name, args, workspace_root)
        if one_time or action_class != ActionClass.READ_ONLY:
            decision = authorize_action(
                AuthorizationRequest(
                    tool_name=name,
                    action_class=action_class,
                    arguments=dict(args),
                    summary=summary,
                    workspace_root=workspace_root,
                    preview=preview,
                ), authorizer,
            )
            if not decision.approved:
                reason = decision.reason or "User denied authorization."
                res = ToolResult(ok=False, output="", error=f"AUTHORIZATION_DENIED: {reason}",
                                 action_class=action_class, effect_status="denied", summary=summary,
                                 code="AUTHORIZATION_DENIED")
                return _record(res, EffectRecord(name, action_class, summary, "denied", reason))

        if cancel_event is not None and cancel_event.is_set():
            raise KeyboardInterrupt

        try:
            scope = spec.workspace
            if external:
                scope = scope.for_operation(args["path"], recursive=name in {"list_files", "search_files"})
            obs.emit("tool_started", "registry", name=obs.tool(name), action=action_class.value,
                     approval="explicit" if one_time or action_class != ActionClass.READ_ONLY else "policy")
            result = spec.handler(args, ToolContext(cancel_event, question, apply_change, evidence, scope))
        except KeyboardInterrupt:
            if ledger is not None and action_class != ActionClass.READ_ONLY:
                ledger.record(EffectRecord(
                    tool_name=name,
                    action_class=action_class,
                    summary=summary,
                    status="uncertain",
                    detail="Cancelled during execution; side effects may be partial.",
                ))
            raise
        except Exception as exc:
            msg = f"Tool execution error: {exc}"
            if locating and str(exc).startswith("Path does not exist"):
                msg = msg.rstrip(".") + _alternatives(spec.workspace, args["path"], cancel_event)
            res = ToolResult(ok=False, output="", error=msg, action_class=action_class,
                             effect_status="error", summary=summary)
            return _record(res, EffectRecord(name, action_class, summary, "error", msg))

        if result.ok and not result.arguments:
            result = replace(result, arguments=json.dumps(args))
        if resolved:
            result = replace(result, guidance=f"{resolved} {result.guidance}".strip())
        elif locating and not result.ok and result.error.startswith(("Path does not exist", "FILE_NOT_FOUND")):
            result = replace(result, error=result.error.rstrip(".") + _alternatives(spec.workspace, args["path"], cancel_event))
        final = _bounded_result(result, action_class, summary)
        return _record(final, EffectRecord(
            name, final.action_class, final.summary, final.effect_status,
            final.error if not final.ok else "", final.target_path, final.exit_code,
        ))


def _alternatives(workspace, path, cancel_event) -> str:
    """Valid targets instead of a bare 'does not exist': the model can correct without listing."""
    located, candidates = workspace.locate(path, cancel_event)
    candidates = (located,) if located else candidates
    if candidates:
        return ". Existing similar paths: " + ", ".join(candidates)
    try:
        top = sorted(os.listdir(workspace.root))[:40]
    except OSError:
        return ""
    from .workspace import _is_secret_path
    shown = [n + ("/" if (workspace.root / n).is_dir() else "") for n in top
             if not n.startswith(".") and not _is_secret_path(Path(n))][:12]
    return (". No file with that name in the workspace. Top level: " + ", ".join(shown)) if shown else ""


def _read_stop(verdict: ReadDecision, reason="", path="", root="") -> tuple[ToolResult, EffectRecord]:
    summary = reason or verdict.value
    error, guidance, target = summary, "", None
    if verdict is ReadDecision.BLOCK:
        target = str(read_target(path, root))
        error = neutralize(json.dumps({"operation": "read_file", "target": path[:512],
                                       "decision": "BLOCK", "reason": reason}))
        guidance = ("No file was read by this call. Recheck the user's instruction. "
                    "Correct the read_file proposal only if supported. Otherwise answer directly "
                    "or ask for clarification. Do not retry that target or switch tools.")
    result = ToolResult(False, "", error=error, code=f"READ_{verdict.name}", guidance=guidance,
                        effect_status="rejected", summary=summary, target_path=target)
    return result, EffectRecord("read_file", ActionClass.READ_ONLY, summary, "rejected")


def _bounded_result(result, action_class, summary):
    bounded_out, was_truncated = bound_tool_output(result.output)
    bounded_err, _ = bound_tool_output(result.error, max_bytes=2048) if result.error else ("", False)
    return replace(
        result,
        output=bounded_out,
        error=bounded_err,
        action_class=result.action_class if result.action_class != ActionClass.READ_ONLY else action_class,
        truncated=result.truncated or was_truncated,
        summary=result.summary or summary,
        stdout="", stderr="",
    )
