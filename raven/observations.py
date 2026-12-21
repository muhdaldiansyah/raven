"""Instrumentation at production boundaries. All formatting is best-effort."""
from functools import wraps
import json
import re
import shlex

from . import telemetry as tap
from .telemetry import emit, now, scope, tag, tool


def safe(fn):
    @wraps(fn)
    def report(*args, **kwargs):
        if tap.current:
            try:
                return fn(*args, **kwargs)
            except Exception:
                if tap.current:
                    tap.current.drops += 1
    return report


@safe
def runtime(manager):
    if manager is None:
        return
    identity = manager.identity
    from .engine.server import KAPITSA_DFLASH, KAPITSA_IDENTITY
    if identity in (KAPITSA_IDENTITY, KAPITSA_DFLASH):
        emit("runtime_selected", "runtime", runtime=identity.runtime, decoding=identity.decoding,
             checkpoint=identity.checkpoint, model=identity.model)
    else:
        emit("runtime_selected", "runtime", runtime="other", private={"identity": str(identity)})


def turn(fn):
    @wraps(fn)
    def observed(port, alias, prompt, **options):
        active = tap.current
        if not active:
            return fn(port, alias, prompt, **options)
        active.turn += 1
        scope.turn, scope.request, scope.operation = active.turn, 0, 0
        start = now()
        agent = options.get("agent")
        emit("turn_started", "user", chars=len(prompt), agent=bool(agent),
             max_tokens=options.get("max_tokens"), private={"input": prompt})
        if agent:
            capabilities(agent)
        sink = options.get("on_text")
        if sink:
            seen = False

            def receive(text):
                nonlocal seen
                if not seen and text:
                    seen = True
                    emit("first_visible", "response", since=start)
                return sink(text)
            options["on_text"] = receive
        try:
            reply = fn(port, alias, prompt, **options)
            finish(reply, start)
            return reply
        except BaseException as exc:
            emit("turn_cancelled" if isinstance(exc, KeyboardInterrupt) else "turn_failed",
                 level="ERROR", since=start, error=type(exc).__name__)
            raise
        finally:
            scope.turn = scope.request = scope.operation = 0
    return observed


@safe
def capabilities(agent):
    emit("tools_available", "registry", confirm_reads=agent.registry.confirm_reads,
         workspace=tag(agent.workspace.root), enabled=[tool(s["function"]["name"]) for s in agent.registry.schemas()])


@safe
def finish(reply, start):
    emit("response_finalized", "response", chars=len(reply.text), finish=reply.finish,
         private={"text": reply.text, "verification": reply.verification_status})
    emit("turn_completed", status=reply.check_outcome or "returned", since=start,
         level="WARNING" if reply.check_outcome in ("incomplete", "unverified") else "INFO",
         requests=scope.request, operations=scope.operation)


@safe
def committed(reply, committed, history):
    emit("history_commit", "history", status="committed" if committed else "discarded",
         source_turn=tap.current.turn, effects=len(getattr(reply, "effects", ())),
         private={"assistant": history} if committed else None)


@safe
def request(body):
    scope.request = getattr(scope, "request", 0) + 1
    scope.started = now()
    scope.first = False
    payload = json.loads(body)
    messages = payload.get("messages", [])
    emit("inference_requested", "runtime", bytes=len(body), messages=len(messages),
         selected_tools=[tool(s.get("function", {}).get("name")) for s in payload.get("tools", [])],
         system_chars=sum(len(m.get("content") or "") for m in messages if m.get("role") == "system"),
         roles=[m["role"] if m.get("role") in ("user", "assistant", "tool", "system") else "other"
                for m in messages[-64:]], tools=len(payload.get("tools", [])), limit=payload.get("max_tokens"),
         cache_requested=payload.get("cache_prompt"), temperature=payload.get("temperature"), seed=payload.get("seed"),
         private={"payload": payload})


@safe
def received(outcome):
    calls = outcome.tool_calls + outcome.dropped
    emit("inference_completed", "runtime", since=scope.started, status=outcome.finish,
         input_tokens=outcome.input_tokens, generated=outcome.output_tokens, tps=outcome.decode_tps,
         level="WARNING" if outcome.finish == "length" else "INFO")
    emit("model_response", "model", chars=len(outcome.text), proposals=len(calls),
         private={"text": outcome.text}, level="DEBUG" if not outcome.text else "INFO")
    for index, call in enumerate(calls):
        emit("tool_proposed", "model", name=tool(call.name), proposal=index+1, dropped=index > 0,
             truncated_call=outcome.finish == "length", signature=tag((call.name, call.arguments)),
             private={"arguments": call.arguments, "raw_text": call.text})


@safe
def objectives(turn, event):
    pending = sorted(turn.required_writes)
    emit(event, "verifier", pending=[tag(p) for p in pending[:16]], missing=len(pending),
         unread=len(turn.pending_reads), unresolved=len(turn.unresolved), deferred=len(turn.not_run),
         failed=[tool(e.tool_name) for e, _ in turn.unresolved.values()][:24],
         private={"pending": pending, "unread": sorted(turn.pending_reads)})


@safe
def process(command, workspace, result, start):
    try:
        args = shlex.split(command)
    except ValueError:
        args = []
    simple = (len(args) >= 2 and args[0] in ("python", "python3") and args[1].endswith(".py")
              and re.fullmatch(r"[\w./ -]+", command))
    error = re.search(r"(?m)^(ModuleNotFoundError|ImportError|SyntaxError|IndentationError|TypeError|ValueError|"
                      r"FileNotFoundError|PermissionError|NameError|IndexError|UnboundLocalError|OverflowError|"
                      r"ZeroDivisionError|AssertionError|RuntimeError):",
                      result.stderr)
    emit("process_completed", "shell", status=result.effect_status, since=start,
         level="INFO" if result.ok else "ERROR", exit=result.exit_code, timeout=result.code == "TIMEOUT",
         interpreter=args[0] if simple else None, equivalent=tag((workspace.root, args[1:])) if simple else None,
         stdout_chars=len(result.stdout), stderr_chars=len(result.stderr), clipped=result.truncated,
         exception=error[1] if error else None, functional="NOT_TESTED",
         private={"command": command, "cwd": str(workspace.root), "stdout": result.stdout, "stderr": result.stderr})


def shell(fn):
    @wraps(fn)
    def run(workspace, command, **kwargs):
        if not tap.current:
            return fn(workspace, command, **kwargs)
        start = now()
        try:
            result = fn(workspace, command, **kwargs)
        except BaseException as exc:
            emit("process_interrupted", "shell", level="ERROR", error=type(exc).__name__, since=start)
            raise
        process(command, workspace, result, start)
        return result
    return run


def dispatch(fn):
    @wraps(fn)
    def run(self, name, raw_arguments, **params):
        if not tap.current:
            return fn(self, name, raw_arguments, **params)
        scope.operation = getattr(scope, "operation", 0)+1
        start = now()
        emit("tool_dispatch", "registry", name=tool(name), signature=tag((name, raw_arguments)),
             private={"arguments": raw_arguments})
        try:
            result, effect = fn(self, name, raw_arguments, **params)
        except BaseException as exc:
            emit("tool_interrupted", "registry", level="ERROR", since=start, error=type(exc).__name__)
            raise
        tool_result(effect, result, start)
        return result, effect
    return run


@safe
def tool_result(effect, result, start):
    emit("tool_completed" if result.ok else "tool_failed", "registry", name=tool(effect.tool_name),
         since=start, level="INFO" if result.ok else "ERROR", status=effect.status,
         target=tag(effect.target_path or result.target_path), code=result.code, exit=effect.exit_code, changed=result.source_changed,
         references=list(result.references), clipped=result.truncated, output_chars=len(result.output),
         private={"path": effect.target_path, "output": result.output, "error": result.error})


@safe
def evidence(key, result):
    emit("evidence_created", "evidence", key=key, parents=list(result.parents),
         sources=[tag(s[0]) for s in result.sources], versions=[tag(s) for s in result.sources], aggregate=result.operation if result.operation in
         ("SUM", "MIN", "MAX", "AVG", "COUNT") else None,
         private={"value": result.value, "label": result.label, "group": result.group, "metric": result.metric,
                  "unit": result.unit, "scale": result.scale, "currency": result.currency, "sources": [s[0] for s in result.sources]})
