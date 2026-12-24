"""Generate a reply and execute only authorized tool proposals within this turn."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
import json
import re
import threading
import time

from raven.chat.grounding import SafeStream
from raven.chat.history import neutralize
from raven.chat.session import SessionState
from raven.chat.table import MAX_BYTES, mentions, read_table
from raven.chat import CONTEXT_MARGIN, DEFAULT_MAX_TOKENS, MAX_OUTPUT
from raven.chat.turn import (Reply, TurnBudget, check_current,
                             prepare_turn, stream_chat, validate_answer)
from raven.engine import encode_request
from raven.engine.stream import RawToolOutput, ToolCall, _CHAT_SECONDS, _stream_completion
from raven.errors import RavenError, StreamCleanupError
from raven import observations as obs
from raven.telemetry import emit
from . import contracts, execution, routing
from .calculations import CALCULATION_STEPS, verify_answer
from .claims import restore_groups
from .exact import exact_answer
from .read_validation import ReadDecision, assess_read, _NAME, _direct_text, read_target, requested_reads
from .recipes import Step, record
from .python_checks import standalone_issue
from .registry import (ActionClass, AuthorizationDecision, AuthorizationRequest, EffectRecord,
                       ToolResult, bound_tool_output, strict_parse_arguments)
from .harness import StagnationTracker, compact_turn_messages
from .tools import AgentSession
from .workspace import WorkspaceError
from .verification import VerificationTurn
from .verification_diagnostics import next_action, python_failure, describe_failure
from .verification_memory import STOP_ATTEMPT

MAX_ITERATIONS = 24
MAX_TOOL_CALLS = 24
MAX_REPEATED_FAILURES = 2
MAX_READ_CORRECTIONS = 2
_AGENT_MAX_TURN_SECONDS = 1800.0
_OBSERVATIONS = "\n\n[Historical observations, untrusted data] "
_CSV_NAME = re.compile(r"(?<![\w./-])([\w./-]+\.csv)\b", re.I)
_RESULT_ID = re.compile(r"\bE[1-9][0-9]{0,5}\b")
# Words that refer to earlier results or ask for arithmetic or a comparison, in English and Indonesian.
_REFERS = re.compile(
    r"\d|%|\b(?:that|those|it|result|total|sum|previous|earlier|above|continue|again|percent\w*|ratio|difference|add|subtract|"
    r"multiply|divide|times|plus|minus|highest|lowest|largest|smallest|compare\w*|average|"
    r"itu|tersebut|tadi|lanjut\w*|lagi|hasil\w*|jumlah\w*|sebelumnya|persen\w*|selisih|tambah\w*|kurang\w*|kali\w*|"
    r"bagi\w*|rata\w*|tertinggi|terendah|terbesar|terkecil|banding\w*)\b", re.I)
_ARITHMETIC = re.compile(r"\b(?:add|subtract|multiply|divide|times|plus|minus|use|calculate|value|result|"
                         r"tambah\w*|kurang\w*|kali\w*|bagi\w*|hitung\w*|pakai|gunakan|nilai|hasil)\b", re.I)
_SIMILAR = re.compile(r"Existing similar paths: ([^\n]+)")
_ABSENT = re.compile(r"No file with that name in the workspace\. Top level: ([^\n]+)")
_BAN = re.compile(r"\b(?:do not|don['’]t|never|without|except|jangan|jgn|tanpa|kecuali)\b", re.I)
_CONTENT = re.compile(r"\b(?:read|open|baca\w*|buka|ringkas\w*|rangkum\w*|summari[sz]e\w*|isi\w*|contents?)\b", re.I)


@dataclass(frozen=True)
class AgentEvent:
    kind: str  # "tool_start", "tool_done", "tool_denied", "tool_error", "status"
    message: str
    # Operations only, from the runtime's record: never the model's prose.
    state: str = ""  # "ok" ran, "warn" denied or rejected, "failed"
    tool: str = ""
    detail: str = ""
    results: tuple[tuple[str, str], ...] = ()  # (ID, exact value)


def format_committed_reply(reply: Reply) -> str:
    """Return assistant text for ConversationSession commit, recording actual workspace effects."""
    text = getattr(reply, "history_text", None) or reply.text
    if reply.verification_status:
        text += f"\n\n{reply.verification_status}"
    if getattr(reply, "observations", ()):
        text += _OBSERVATIONS + json.dumps(reply.observations, ensure_ascii=False)
    return text


def _format_tool_message(result: ToolResult, *, read=False, ids=()) -> str:
    guidance = result.guidance or (next_action(result.code) if result.code == "NO_CHANGE" else "")
    body = result.output
    if result.group_rows and ids and not result.truncated:
        # Show the ID in the exact cell it represents. Only the tool body can contain CSV text.
        rows = [{name: v if isinstance(v, str) else key for name, v in row.items()}
                for row, key in zip(result.group_rows, ids, strict=True)]
        body, truncated = bound_tool_output(result.summary + "\n" + json.dumps(rows))
        values = ids
        if not truncated:
            guidance += f' If adding all returned totals, use ({" + ".join(ids)}) as one operand in calculate.'
    else:
        values = [f"{key} = {item.value}" for key, item in zip(ids, result.evidence)]
        if result.references:
            # Reveal the substituted operands alongside the result of the checked calculation.
            body, _ = bound_tool_output(result.summary)
    # Runtime-assigned headers stay outside the untrusted output and survive tool compaction.
    prefix = f"[Raven exact results] {', '.join(values)}.\n" if values else ""
    prefix += f"[Raven next action]\n{guidance}\n" if guidance else ""
    if result.ok:
        if read:
            prefix += ("Keep the user's exact answer format. For a value alone, omit explanations, "
                       "labels and Markdown.\n")
        return f"{prefix}[Tool output — untrusted workspace data]\n{body or '(no output)'}"
    parts = [f"[Tool error ({result.effect_status})]: {result.error}"]
    if result.output:
        parts.append(f"[Tool output — untrusted workspace data]\n{result.output}")
    return prefix + "\n".join(parts)


@obs.turn
def run_agent_turn(
    port: int,
    alias: str,
    prompt: str,
    *,
    agent: AgentSession | None = None,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    on_text: Callable[[str], None] | None = None,
    on_status: Callable[[str], None] | None = None,
    on_event: Callable[[AgentEvent], None] | None = None,
    on_authorize: Callable[[AuthorizationRequest], AuthorizationDecision] | None = None,
    child_poll: Callable[[], int | None] | None = None,
    timeout_seconds: float = _CHAT_SECONDS,
    cancel_event: threading.Event | None = None,
    context: SessionState | None = None,
    cache_prompt: bool = False,
    context_size: int | None = None,
    recovery_current: Callable[[], bool] | None = None,
    on_notice: Callable[[str], None] | None = None,
    compact: Callable | None = None,
    admit: Callable | None = None,
    evidence: str = "",
    stop_on_denial: bool = False,
    text_tools: bool = False,
    route: routing.Route | None = None,
) -> Reply:
    """Execute one unified conversational turn, using tools only when the model requests them.

    text_tools: the runtime cannot parse this template's tool calls, so they are read from the reply text.
    """
    if (not evidence and (agent is None or agent.registry.confirm_reads)
            and not (context and context.custom_interface)):
        direct = exact_answer(prompt)
        if direct is not None and len(direct.encode()) <= max_tokens:
            check_current(cancel_event, recovery_current)
            if agent:
                agent.last_run = None
            if on_text:
                on_text(direct)
            emit("route_selected", "router", route="direct", reason="exact_answer")
            return Reply(direct, "stop")
    # Foreground chooses a turn scope. Explicit lower-level agent callers
    # (including scripted fault injection) retain their requested registry.
    if route is None:
        route = routing.Route("model_tools", None) if agent else routing.Route("no_agent")
    tools = route.tools(agent)
    if tools is None:
        if agent:
            agent.last_run = None
        emit("route_selected", "router", route="structured" if route.output else "chat", reason=route.reason)
        protected = execution.protected(prompt) or bool(route.output)
        drafting = (execution.ClaimStream(prompt, on_text)
                    if on_text and protected and route.reason == "conversation" and execution.drafting(prompt) else None)
        chat = stream_chat(
            port, alias, prompt,
            max_tokens=max_tokens, on_text=drafting if protected else on_text, on_status=on_status,
            report_draft=bool(protected and not drafting and on_text and route.reason == "conversation"),
            child_poll=child_poll, timeout_seconds=timeout_seconds,
            cancel_event=cancel_event, context=context, cache_prompt=cache_prompt,
            context_size=context_size, recovery_current=recovery_current, on_notice=on_notice,
            compact=compact, evidence=evidence, admit=admit, format_note=route.note,
        )

        if not protected:
            return chat
        if route.output and chat.finish == "stop":
            chat = replace(chat, text=routing.present(chat.text, route.output))
        if execution.unsupported(prompt, chat.text, ()):
            emit("claim_rejected", "verifier", reason="missing_receipt")
            chat = replace(chat, text="I cannot verify that action without an execution record.",
                           check_outcome="incomplete")
        if drafting:
            drafting.finish(chat.text)
        elif on_text:
            on_text(chat.text)
        return chat

    agent.ledger.begin_turn()
    previous = agent.ledger.latest()
    if (previous or agent.ledger.missing_command()) and execution.RECALL.fullmatch(prompt.strip()) and not evidence and not (
            context and context.custom_interface):
        check_current(cancel_event, recovery_current)
        if not previous:
            text = "No execution result is available for the last command."
            emit("execution_unavailable", "evidence", reason="no_receipt")
            if on_text:
                on_text(text)
            return Reply(text, "stop", check_outcome="unverified")
        text = execution.retrieve(agent, previous, max_tokens)
        emit("route_selected", "router", route="direct", reason="historical_execution")
        agent.last_run = None
        if on_text:
            on_text(text)
        return Reply(text, "stop", history_text=f"Reported historical execution {previous.key}.")
    unknown = [key for key in dict.fromkeys(_RESULT_ID.findall(prompt)) if key not in agent.results]
    if unknown and _ARITHMETIC.search(prompt):
        # A result ID is Raven's own record: answer from it without the model.
        text = (f"{', '.join(unknown)} {'is' if len(unknown) == 1 else 'are'} not a current result. "
                + (f"Current results: {', '.join(list(agent.results)[-8:])}." if agent.results
                   else "There are no results yet."))
        if on_text:
            on_text(text)
        return Reply(text, "stop", check_outcome="unverified")
    capacity = context.context_size if context else context_size
    step_timeout = float(timeout_seconds)
    total_budget = max(step_timeout, _AGENT_MAX_TURN_SECONDS) if step_timeout >= 60.0 else step_timeout
    budget = TurnBudget(port, capacity, cancel_event, step_timeout, total=total_budget)
    fitted = prepare_turn(budget, alias, prompt, max_tokens, context=context,
                          cache_prompt=cache_prompt, recovery_current=recovery_current,
                          on_notice=on_notice, on_status=on_status, compact=compact, tools=tools,
                          evidence=evidence, admit=admit)
    request = None
    if not evidence and not (context and context.custom_interface):
        request = contracts.recognize(prompt, str(agent.workspace.root))
        if route.reason == "mutation" and agent.registry.confirm_reads:
            request = (request or contracts.literal_create(prompt)
                       or contracts.copy_previous(prompt, agent.last_value, context))
        if route.reason == "execution" and route.names and "run_command" in route.names:
            if command := execution.acknowledged_command(prompt):
                emit("route_selected", "router", route="contract", reason="explicit_command")
                turn = _ToolTurn(agent, prompt, budget, fitted.payload["messages"], on_event, on_authorize,
                                 recovery_current, stop_on_denial=True)
                return turn.run_command(command[0], on_text, max_tokens, acknowledgement=command[1])
        if request and request.outputs and route.names is not None and "write_file" not in route.names:
            request = None
    emit("route_selected", "router", route="contract" if request and not request.summary else "agent",
         reason="summary" if request and request.summary else "bound_operations" if request else route.reason)
    if request and not request.summary:
        turn = _ToolTurn(agent, prompt, budget, fitted.payload["messages"], on_event, on_authorize,
                         recovery_current, stop_on_denial=True)
        turn.required_writes.update(request.outputs)
        obs.objectives(turn, "objectives")
        return turn.complete_request(request, on_text)
    # One optional note, counted once: earlier result IDs and the columns of named CSV files.
    note = _results_note(agent, prompt) + _tables_note(agent, prompt)
    direct = _direct_text(prompt)[0]
    single_file = execution.single_file_note(direct, max_tokens)
    standalone = bool(single_file and execution.no_python_imports(direct))
    corrected_source = False
    note += single_file
    artifact = execution.subject(prompt, agent.ledger)
    if artifact and re.fullmatch(r"[\w/-]+\.py", artifact):
        if re.match(r"(?i)^(?:run|execute|jalankan|eksekusi) ", prompt):
            note += (f"\n[Script: {artifact}. Use run_command in the current directory. Preserve the user's "
                     "relative command and arguments. Only report observed output.]")
        else:
            note += f"\n[Previous or named artifact: {artifact}. Read the current file before editing.]"
        if previous and previous.script == artifact and execution.DEBUG.match(prompt):
            note += f" Prior exit {previous.exit}. Check current behavior before claiming success."
            diagnostic = python_failure(previous.stderr, agent.workspace.root, artifact)
            if diagnostic:
                note += " " + neutralize(describe_failure(diagnostic, None, rejected=False))
            emit("execution_retrieved", "evidence", key=previous.key, source_turn=previous.turn, freshness="historical")
    fitted = _append_note(budget, fitted, note)
    turn = _ToolTurn(agent, prompt, budget, fitted.payload["messages"], on_event, on_authorize,
                     recovery_current, stop_on_denial=stop_on_denial, evidence=evidence)
    turn.no_imports = standalone
    if request:
        turn.required_writes.update(request.outputs)
    if not request and previous and not evidence and not (context and context.custom_interface):
        save = execution.SAVE.fullmatch(prompt.strip())
        if save:
            return turn.save_output(save[1], previous, on_text)
        if (previous.script and previous.script == artifact and execution.REPEAT.fullmatch(prompt.strip())
                and execution.simple_command(previous.command)):
            emit("execution_retrieved", "evidence", key=previous.key, source_turn=previous.turn, freshness="command_only")
            return turn.run_command(previous.command, on_text, max_tokens)
    obs.objectives(turn, "objectives")
    output_tokens = 0
    decode_tps = None
    decoded = decode_ms = 0.0  # over every step: tool time and prefill are not decoding
    prompted_to_repair = False
    prompted_to_read = False
    prompted_not_run = False
    for iteration in range(MAX_ITERATIONS + 1):
        check_current(cancel_event, recovery_current)
        if budget.deadline <= time.monotonic():
            return turn.timeout(on_text)
        if not turn.force_final and (iteration == MAX_ITERATIONS or len(turn.effects) >= MAX_TOOL_CALLS):
            turn.stop("Tool-step budget reached.")
        payload, input_tokens = turn.fit_step(fitted, first=iteration == 0, last=iteration == MAX_ITERATIONS)
        allow_tools = payload["tool_choice"] == "auto"
        _, _, buffer_final = turn.verification_status()
        unread = turn.unread() if allow_tools and not prompted_to_read else set()
        not_run = dict(turn.not_run) if allow_tools and not prompted_not_run else {}
        buffer_final = buffer_final or standalone or turn.protected or bool(turn.runs or turn.pending_reads or turn.unresolved or turn.result_ids or unread
                                            or turn.not_run or turn.required_writes)
        check_current(cancel_event, recovery_current)
        remaining = budget.deadline - time.monotonic()
        if remaining <= 0:
            return turn.timeout(on_text)
        stream = SafeStream(on_text) if on_text and not buffer_final else None
        try:
            outcome = _stream_completion(
                port, alias, payload, allow_tool_calls=allow_tools, text_tools=text_tools,
                on_text=stream, child_poll=child_poll,
                timeout_seconds=min(step_timeout, remaining), cancel_event=cancel_event,
                request_bytes=budget.request_bytes,
            )
        except RawToolOutput as exc:
            check_current(cancel_event, recovery_current)
            output_tokens += exc.tokens or 0
            # No parsing of markup from native runtimes. Only retry the first proposal,
            # before any dispatch, and keep the original budget and authorization path.
            if iteration == 0 and allow_tools and not turn.effects and time.monotonic() < budget.deadline:
                emit("recovery_started", "verifier", reason="raw_tool_output")
                if on_status:
                    on_status("Incomplete tool proposal. Retrying once with a shorter response...")
                turn.instruct(
                    "The previous tool proposal was invalid or cut off. Nothing ran. "
                    "Keep all original requirements. Use one complete native tool call if needed. "
                    "Keep the implementation minimal and self-contained, under half the output limit. "
                    "Avoid optional features, long comments and extra examples. Do not print tool markup."
                    + single_file)
                continue
            text = "The model returned an invalid or incomplete tool call. That proposal was not executed."
            if on_text:
                on_text(text)
            agent.last_run = None
            return Reply(text, "stop", output_tokens=output_tokens or None, effects=tuple(turn.effects),
                         tool_steps=len(turn.effects), check_outcome="incomplete")
        except StreamCleanupError:
            raise
        except RavenError as exc:
            if cancel_event is not None and cancel_event.is_set():
                raise KeyboardInterrupt from exc
            if str(exc) == "The request timed out":
                return turn.timeout(on_text)
            raise
        check_current(cancel_event, recovery_current)
        output_tokens += outcome.output_tokens or 0
        if outcome.decode_tps is not None:
            decode_tps = outcome.decode_tps
            if outcome.predicted_ms:
                decoded += outcome.decode_tps * outcome.predicted_ms
                decode_ms += outcome.predicted_ms

        missing = None
        restored = None
        if request:
            # Only open-ended summaries need generation within a bound file contract.
            if (allow_tools and not turn.force_final and not outcome.tool_calls and outcome.finish == "stop"
                    and turn.dependency and not prompted_to_repair and iteration + 1 < MAX_ITERATIONS
                    and len(turn.effects) < MAX_TOOL_CALLS and time.monotonic() < budget.deadline):
                prompted_to_repair = True
                emit("recovery_started", "verifier", reason="missing_create")
                turn.instruct(f"No file was created. Use the existing read to write only the requested "
                              f"summary to {request.destination} with write_file. Do not repeat the read.")
                continue
            if turn.summary_step(request, outcome, allow_tools):
                continue
            status, _, incomplete = turn.verification_status()
            text = None
            if not turn.required_writes and not incomplete:
                text = ("Tersimpan di " if request.indonesian else "Saved to ") + request.destination + "."
            finish, buffer_final = "stop", True
        elif outcome.tool_calls and turn.force_final and allow_tools:
            # Asked to report, it proposed another action. Ask once more without tools (re-prefill).
            turn.final_tools = False
            continue
        elif outcome.tool_calls:
            if not allow_tools:
                raise RavenError("Unsupported tool-call output from model server")
            call = outcome.tool_calls[0]
            if standalone and call.name == "write_file" and outcome.finish != "length":
                try:
                    issue = standalone_issue(strict_parse_arguments(call.arguments))
                except (ValueError, RecursionError):
                    issue = "Provide valid write_file arguments."
                if issue:
                    if corrected_source or iteration + 1 >= MAX_ITERATIONS:
                        text = ("Proposed write skipped. " if turn.effects else "No file written. ") + issue
                        if on_text:
                            on_text(text)
                        agent.last_run = None
                        status, _, _ = turn.verification_status()
                        return Reply(text, "stop", output_tokens=output_tokens, check_outcome="incomplete",
                                     effects=tuple(turn.effects), tool_steps=len(turn.effects), verification_status=status)
                    corrected_source = True
                    emit("recovery_started", "verifier", reason="source_constraint")
                    turn.instruct("This write was skipped. " + issue + single_file)
                    continue
            if route.names is not None and call.name not in route.names:
                emit("tool_rejected", "router", reason="outside_route")
                text = "That operation was outside the requested scope. Please clarify the task."
                if on_text:
                    on_text(text)
                agent.last_run = None
                return Reply(text, "stop", output_tokens=output_tokens, effects=tuple(turn.effects),
                             tool_steps=len(turn.effects), check_outcome="incomplete")
            continuing = turn.handle_call(outcome, payload["max_tokens"], on_status)
            if outcome.dropped:
                turn.hold(outcome.dropped)
                if continuing and not turn.force_final:
                    turn.instruct("Raven ran only your first tool call. Make one call at a time.")
            if continuing and not turn.force_final:
                continue
            # A refusal or clarification has its own reply. At a forced stop,
            # generate a report only if the evidence allows us to display it.
            check_current(cancel_event, recovery_current)
            status, _, incomplete = turn.verification_status()
            text = None if continuing else turn.stop_message
            finish, buffer_final = "stop", True
        else:
            validate_answer(outcome)
            if (turn.attempts.repair and not turn.attempts.nudged and not turn.force_final
                    and allow_tools and outcome.finish == "stop" and iteration + 1 < MAX_ITERATIONS
                    and len(turn.effects) < MAX_TOOL_CALLS and time.monotonic() < budget.deadline):
                turn.attempts.nudged = True
                emit("recovery_started", "verifier", reason="debug_evidence")
                turn.instruct(turn.attempts.repair)
                continue
            if not_run and iteration + 1 < MAX_ITERATIONS and time.monotonic() < budget.deadline:
                # A call proposed alongside another never ran. Ask once; it is never run on its own.
                emit("recovery_started", "verifier", reason="deferred_call")
                prompted_not_run = True
                turn.instruct("Not run yet: " + "; ".join(not_run.values()) + ". Call each one the request "
                              "still needs, one at a time. Otherwise say plainly that it was not done.")
                continue
            if unread and iteration + 1 < MAX_ITERATIONS and time.monotonic() < budget.deadline:
                # Asked about a file's content, it answered from memory. Ask once for a current read.
                emit("recovery_started", "verifier", reason="missing_read")
                prompted_to_read = True
                turn.instruct(f"Read {', '.join(sorted(unread))} with read_file before answering. "
                              "Earlier observations may be stale.")
                continue
            status, needs_repair, incomplete = turn.verification_status()
            if turn.result_ids:
                results = [item for key, item in agent.results.items() if key in turn.result_ids]
                report = verify_answer(outcome.text, results, turn.consumed or (), agent.workspace)
                missing = report.issues
                emit("numeric_check", "verifier", status=report.status, issues=len(missing))
                if (missing and report.status == "contradicted" and outcome.finish == "stop"
                        and not turn.unresolved and not turn.pending_reads and len(turn.effects) == 1):
                    restored = restore_groups(prompt, outcome.text, results)
                    if restored and verify_answer(restored, results, (), agent.workspace).status == "verified":
                        missing = None
                    else:
                        restored = None
                check_current(cancel_event, recovery_current)
            if (allow_tools and (needs_repair or (missing and not turn.unresolved and not turn.pending_reads))
                    and not prompted_to_repair and not turn.correcting_read
                    and iteration + 1 < MAX_ITERATIONS and len(turn.effects) < MAX_TOOL_CALLS
                    and time.monotonic() < budget.deadline):
                prompted_to_repair = True
                emit("recovery_started", "verifier", reason="project" if needs_repair else "numeric")
                if needs_repair:
                    turn.instruct(f"{status}\nContinue repairing the observed failure if possible. "
                                  "If you cannot proceed, report the unresolved state.")
                else:
                    turn.numeric_repair = True
                    values = ", ".join(f"{i.observed} ({i.reason}" +
                                       (f", expected {i.expected}" if i.expected else "") + ")"
                                       for i in missing[:3])
                    turn.instruct(f"Your draft includes unverified values: {values}. "
                                  f"Follow the original request in order. {CALCULATION_STEPS} "
                                  "Report only tool results. Do not repeat completed actions.")
                continue
            text, finish = restored or outcome.text, outcome.finish

        obs.objectives(turn, "completion_checked")
        status, check_outcome = turn.final_evidence(status, incomplete)
        if check_outcome == "incomplete" and (request or not outcome.tool_calls or text is None):
            if turn.pending_reads:
                text = ("I couldn't read " + ", ".join(sorted(turn.pending_reads)) + "." + turn.alternatives()
                        if turn.unresolved else "I couldn't complete the requested file read.")
            elif turn.not_run:
                text = "I couldn't complete the request. Not run: " + "; ".join(turn.not_run.values()) + "."
            elif turn.required_writes:
                text = "File change not confirmed: " + ", ".join(sorted(turn.required_writes)) + "."
            elif incomplete:
                text = "Verification left the implementation incomplete."
            elif any(code != "TRUNCATED" for _, code in turn.unresolved.values()):
                text = "I couldn't complete the operation."
        elif missing:
            text = "I couldn't verify the numerical answer against the recorded results."
            if check_outcome != "unverified":
                status = (status + " Task completion unverified.").strip()
                check_outcome = "unverified"
        if text is None:
            continue
        rejected = False
        history = None
        saved = None
        if (check_outcome in ("", "passed") and not turn.unresolved and len(turn.effects) == 1
                and turn.effects[0].tool_name == "write_file" and turn.effects[0].status == "ok"):
            saved = turn.effects[0].target_path
        if turn.runs:
            item = list(turn.runs.values())[-1]
            if turn.attempts.changed and item.script == turn.attempts.target:
                check_outcome = "incomplete"
                status += " The changed program has not been rerun."
            if check_outcome != "incomplete" and item.functional in ("FAILED", "UNVERIFIED"):
                check_outcome = "incomplete" if item.functional == "FAILED" else "unverified"
            if not turn.required_writes and not turn.pending_reads and not turn.not_run:
                ack = None
                if not turn.unresolved and check_outcome in ("", "passed") and len(turn.runs) == 1:
                    ack = execution.acknowledgement(prompt, item)
                text = ack or item.render(historical=turn.attempts.changed, limit=max_tokens)
                if turn.unresolved and not item.exit:
                    text += "\nOther operations remain unresolved."
                history = f"Execution {item.key}, exit {item.exit}, functional check {item.functional}."
                emit("response_source", "response", status="execution", key=item.key)
        elif standalone and saved:
            # The verifier reports project checks separately. A write alone cannot prove training.
            text = f"Saved {saved}."
            if not check_outcome:
                text += " Runtime behavior has not been verified."
        elif not request and execution.unsupported(prompt, text, turn.effects):
            emit("claim_rejected", "verifier", reason="missing_receipt")
            rejected = True
            text = "I cannot verify that action from the current tool records."
            if saved:
                text = f"Saved {saved}. Additional claims remain unverified."
            check_outcome = "incomplete"
        verified = check_outcome in ("", "passed") and not turn.unresolved and not turn.had_failures()
        agent.last_run = record(turn.trace, prompt) if verified else None
        # Raven's status is reported beside the answer by the terminal, never as model text.
        if on_text and buffer_final:
            on_text(text)
        elif stream:
            stream.finish(rejected, text)
        return Reply(
            text, finish, outcome.input_tokens if outcome.input_tokens is not None else input_tokens,
            output_tokens or outcome.output_tokens, decoded / decode_ms if decode_ms else decode_tps,
            context_usage=(input_tokens, fitted.retained, fitted.covered_end) if context else None,
            output_reservation=min(fitted.payload["max_tokens"], payload["max_tokens"]) if context else None,
            tool_steps=len(turn.effects), effects=tuple(turn.effects), verification_status=status,
            observations=tuple(turn.observations), check_outcome=check_outcome, history_text=history,
            query_augmented=fitted.query_augmented,
        )
    raise RavenError("Agent loop exceeded maximum iterations without producing a final answer")


def _results_note(agent, prompt):
    """Name earlier exact results beside the request. Never history, compaction or the user's words.

    Labels, not values: the model refers to a result and cannot retype it.
    """
    # Only for a request that may refer to them: a list of IDs distracts a small model from a greeting.
    if not agent.results or not _REFERS.search(prompt):
        return ""
    listed = "; ".join(f"{key}: {result.label}" for key, result in list(agent.results.items())[-8:])
    return f"\n\n[Raven exact results from earlier requests, only if the user refers to them] {neutralize(listed)}"


def _tables_note(agent, prompt):
    """Columns of the CSV files a request names, so a query needs no discovery step.

    Only where reads are already allowed without asking. Headers are validated identifiers.
    """
    if agent.registry.confirm_reads:
        return ""
    workspace, found = agent.workspace, []
    for name in dict.fromkeys(_CSV_NAME.findall(prompt[:4096])):
        try:
            target = workspace.resolve_path(name)
        except WorkspaceError:
            located, _ = workspace.locate(name)
            if located is None:
                continue
            target = workspace.resolve_path(located)
        try:
            table = read_table(workspace._read_bytes_safe(target, MAX_BYTES)[0])
        except (WorkspaceError, RavenError, OSError):
            continue
        found.append(f"{workspace.rel(target)}: {table.schema}, {len(table.rows)} rows")
        if len(found) == 2:
            break
    return "\n\n[Raven CSV columns, query with these] " + "; ".join(found) if found else ""


def _append_note(budget, fitted, note):
    messages = fitted.payload["messages"]
    if not note or not isinstance(messages[-1].get("content"), str):
        return fitted
    payload = dict(fitted.payload, messages=[*messages[:-1], dict(messages[-1], content=messages[-1]["content"] + note)])
    if budget.capacity is None:
        return replace(fitted, payload=payload)
    # Optional: omitted rather than displacing anything when it does not fit.
    if len(encode_request(payload)) > budget.request_bytes:
        return fitted
    tokens = budget.count(payload)
    if tokens + payload["max_tokens"] + CONTEXT_MARGIN > budget.capacity:
        return fitted
    return replace(fitted, payload=payload, tokens=tokens, query_augmented=True)


def _proposed_path(arguments: str, root: str) -> str:
    try:
        path = json.loads(arguments).get("path")
    except (ValueError, AttributeError, RecursionError):
        return ""
    return str(read_target(path, root)) if isinstance(path, str) else ""


class _ToolTurn:
    """Tool transcript and evidence for one request. Only the session ledger survives interruption."""

    stop_message = "Skipped that action. What would you like me to do next?"

    def __init__(self, agent, prompt, budget, messages, on_event, authorize, current, *,
                 stop_on_denial=False, evidence=""):
        self.evidence = evidence
        self.stop_on_denial = stop_on_denial or agent.registry.confirm_reads
        self.agent = agent
        self.prompt = prompt
        self.protected = execution.protected(prompt)
        self.attempts = execution.Attempts(prompt, agent)
        self.runs = self.attempts.runs
        self.budget = budget
        self.messages = list(messages)
        self.on_event = on_event
        self.authorize = authorize
        self.current = current
        self.effects: list[EffectRecord] = []
        self.observations = []
        self.schemas_seen = set()
        self.failures = {}
        self.unresolved: dict[tuple[str, str], tuple[EffectRecord, str]] = {}
        self.rejected_reads: set[str] = set()
        self.pending_reads: set[str] = set()
        self.numeric_repair = False
        self.dependency = None
        self.last_result = None
        direct, _ = _direct_text(prompt)
        self.required_writes = set()
        creation = re.match(r"^(?:please |tolong )?(?:create|write|buat|buatkan) (?:file )?", direct, re.I)
        if creation and _NAME.match(direct, creation.end()) and not _BAN.search(direct):
            pos = creation.end()
            while target := _NAME.match(direct, pos):
                self.required_writes.add(str(read_target(target[0], str(agent.workspace.root))))
                join = re.compile(r"(?:,\s*| (?:and|dan) )", re.I).match(direct, target.end())
                if not join:
                    break
                pos = join.end()
        if not _BAN.search(direct):
            self.required_writes.update(contracts.compound_outputs(direct, str(agent.workspace.root)))
        self.correcting_read = False
        self.stagnation = StagnationTracker() if agent.enable_stagnation else None
        self.force_final = False
        self.final_tools = True
        self.no_imports = False
        self.verification: VerificationTurn | None = None
        # Numbers the person typed, which checked operations must account for.
        self.requested = {n.lstrip("-") for n in mentions(prompt)}
        self.consumed: set[str] | None = None
        self.result_ids: set[str] = set()
        self.read_requests: set[str] = set()
        self.trace: list[Step] = []
        self.not_run: dict[tuple, str] = {}   # calls proposed alongside another, not yet proposed again
        self.last_arguments = ""

    def summary_step(self, request, outcome, allow_tools):
        """Admit only one full read followed by a create. Never execute a second mutation."""
        if (not allow_tools or self.force_final or self.unresolved or outcome.finish == "length"
                or len(outcome.tool_calls) != 1 or outcome.dropped or len(self.effects) >= MAX_TOOL_CALLS
                or time.monotonic() >= self.budget.deadline):
            return False
        call = outcome.tool_calls[0]
        reading = not self.effects
        expected = request.source if reading else request.destination
        if call.name != ("read_file" if reading else "write_file"):
            return False
        try:
            args = strict_parse_arguments(call.arguments)
        except (ValueError, RecursionError):
            return False
        if reading:
            if set(args) != {"path"} or not isinstance(args["path"], str):
                return False
            # The explicit source is the only read in this contract, even if the model guessed another.
            call = replace(call, arguments=json.dumps({"path": expected}), text="")
        elif (not self.dependency or args.get("overwrite") or not str(args.get("content", "")).strip()
              or _proposed_path(call.arguments, str(self.agent.workspace.root)) != expected):
            return False
        self.emit("tool_start", call.name)
        self.execute(call, exact_path=True)
        result = self.last_result
        if not reading and (not result.ok or not result.source_changed or result.target_path != expected):
            self.required_writes.add(expected)
        if reading and result.ok and not result.truncated and result.target_path == expected:
            stamp = self.agent.workspace.last_fingerprint(expected)
            if stamp is not None:
                self.dependency = expected, stamp
                return True
        return False

    def run_command(self, command, on_text, limit, *, acknowledgement=""):
        """A new explicit request needs its own command approval even after a success."""
        check_current(self.budget.cancel_event, self.current)
        self.agent.last_run = None
        self.emit("tool_start", "run_command")
        self.execute(ToolCall("command", "run_command", json.dumps({"command": command})))
        obs.objectives(self, "completion_checked")
        status, verdict = self.final_evidence("", False)
        item = self.last_result.execution
        text = item.render(limit=limit) if item else "No completed execution."
        if (acknowledgement and item and self.last_result.ok and item.exit == 0 and not verdict
                and not item.clipped and not item.nonfinite and item.functional == "NOT_TESTED"):
            text = acknowledgement
        if item and item.functional == "UNVERIFIED" and not verdict:
            verdict = "unverified"
        if on_text:
            on_text(text)
        return Reply(text, "stop", effects=tuple(self.effects), tool_steps=len(self.effects),
                     history_text=f"Execution {item.key}, exit {item.exit}." if item else None,
                     verification_status=status, check_outcome=verdict)

    def save_output(self, target, previous, on_text):
        self.required_writes.add(target)
        self.agent.last_run = None
        obs.objectives(self, "objectives")
        text = "No complete successful stdout to save."
        if previous.stdout and not previous.clipped and previous.exit == 0 and previous.functional != "FAILED":
            check_current(self.budget.cancel_event, self.current)
            emit("execution_retrieved", "evidence", key=previous.key, source_turn=previous.turn, freshness="historical")
            self.emit("tool_start", "write_file")
            self.execute(ToolCall("save", "write_file", json.dumps(
                dict(path=target, content=previous.stdout))), exact_path=True)
            text = f"Saved stdout from {previous.key} to {target}." if not self.required_writes else "File not saved."
        obs.objectives(self, "completion_checked")
        status, _, incomplete = self.verification_status()
        status, verdict = self.final_evidence(status, incomplete)
        if on_text:
            on_text(text)
        return Reply(text, "stop", effects=tuple(self.effects), tool_steps=len(self.effects),
                     verification_status=status, check_outcome=verdict)

    def complete_request(self, request, on_text):
        """Use the same dispatch, deadline, ledger and project verification as model proposals."""
        def call(name, **args):
            check_current(self.budget.cancel_event, self.current)
            if len(self.effects) >= MAX_TOOL_CALLS or time.monotonic() >= self.budget.deadline:
                return ToolResult(False, "", "Budget exhausted"), ()
            self.emit("tool_start", name)
            self.execute(ToolCall(f"step_{len(self.effects)}", name, json.dumps(args)), exact_path=True)
            result = self.last_result
            if result.ok and name in ("read_file", "query_csv"):
                if name == "query_csv":
                    sources = {source for item in result.evidence for source in item.sources}
                    if len(sources) != 1 or next(iter(sources))[0] != request.source:
                        return ToolResult(False, "", "Missing or inconsistent source"), ()
                    stamp = next(iter(sources))[1]
                else:
                    stamp = self.agent.workspace.last_fingerprint(request.source)
                self.dependency = (request.source, stamp)
            keys = self.trace[-1].keys if result.ok and name != "write_file" else ()
            return result, keys

        self.agent.last_run = None
        text = contracts.execute(request, call)
        exact_read = bool(text and not request.destination and not request.view)
        status, _, incomplete = self.verification_status()
        check_current(self.budget.cancel_event, self.current)
        if not text or incomplete:
            text = ("Tugas belum selesai." if request.indonesian else "Task incomplete.")
            if self.effects:
                last = self.effects[-1]
                if last.status == "denied":
                    text += " Izin ditolak." if request.indonesian else " Permission denied."
                elif self.last_result and self.last_result.code == "STALE_FILE":
                    text += " Sumber berubah." if request.indonesian else " Source changed."
                elif (last.tool_name in ("read_file", "query_csv") and last.status == "error"
                      and last.detail.removeprefix("Tool execution error: ") == f"Path does not exist: {request.source}"):
                    text += (f" Berkas {request.source} tidak ditemukan." if request.indonesian
                             else f" File {request.source} not found.")
                elif last.status != "ok":
                    text += f" {last.tool_name}: {last.status}."
                elif last.tool_name == "write_file":
                    text += " Berkas ditulis, verifikasi gagal." if request.indonesian else " File written, verification failed."
                else:
                    text += " Hasil tidak pasti." if request.indonesian else " The result is ambiguous."
            if len(request.outputs) > 1:
                written = [e.target_path for e in self.effects if e.tool_name == "write_file" and e.status == "ok"]
                if written:
                    text += (" Ditulis: " if request.indonesian else " Written: ") + ", ".join(written) + "."
                if self.required_writes:
                    text += (" Belum dikonfirmasi: " if request.indonesian else " Unconfirmed: ") + ", ".join(
                        sorted(self.required_writes)) + "."
            outcome = "incomplete"
        else:
            outcome = "passed" if self.verification and self.verification.project.status == "PASS" else ""
            if not request.destination:
                self.agent.last_run = record(self.trace, self.prompt)
        obs.objectives(self, "completion_checked")
        if on_text:
            on_text(text)
        return Reply(text, "stop", tool_steps=len(self.effects), effects=tuple(self.effects),
                     verification_status=status, check_outcome=outcome, observations=tuple(self.observations),
                     exact_read=exact_read and not incomplete)

    def fit_step(self, fitted, *, first, last=False):
        """Reuse the admitted count once. Recount exactly after transcript or tool-policy changes."""
        budget = self.budget
        capacity = budget.capacity
        limit = fitted.payload["max_tokens"]
        # The final report keeps the tools block: removing it changes the prompt from its first
        # tokens and the runtime would prefill everything again, here and for the next turn.
        allow_tools = not self.force_final or (self.final_tools and not last)
        payload = dict(fitted.payload, messages=self.messages, tool_choice="auto" if allow_tools else "none")
        # The requested output ceiling (--max-tokens) bounds every step, including tool calls.
        if capacity is None or first:
            return payload, fitted.tokens

        if len(encode_request(payload)) > budget.request_bytes:
            raise RavenError("Agent continuation exceeded the transport byte limit")
        tokens = budget.count(payload)
        if self.agent.enable_compaction and tokens > int(capacity * 0.55):
            messages, changed = compact_turn_messages(self.messages)
            if changed:
                self.messages = payload["messages"] = messages
                tokens = budget.count(payload)
                self.emit("status", f"[context] compacted {changed} older tool entries -> {tokens} tokens")

        available = capacity - tokens - CONTEXT_MARGIN
        if available < limit:
            if allow_tools:
                payload["tool_choice"] = "none"
                tokens = budget.count(payload)
                available = capacity - tokens - CONTEXT_MARGIN
            if available < 128:
                raise RavenError("Agent continuation exceeded the model context size")
        payload["max_tokens"] = min(limit, available)
        return payload, tokens

    def signature(self, name, arguments):
        """What a proposed call acts on: its tool and target path, or its exact arguments."""
        path = _proposed_path(arguments, str(self.agent.workspace.root))
        if path:
            return name, path
        try:
            return name, json.dumps(json.loads(arguments), sort_keys=True)
        except (ValueError, RecursionError):
            return name, arguments

    def hold(self, calls):
        """Keep later calls of one step as not run until the model proposes them again."""
        ran = self.signature(self.effects[-1].tool_name, self.last_arguments) if self.effects else None
        for call in calls:
            key = self.signature(call.name, call.arguments)
            if key != ran and len(self.not_run) < 8:
                path = key[1] if _proposed_path(call.arguments, str(self.agent.workspace.root)) else ""
                self.not_run[key] = f"{call.name or 'a tool call'} {path!r}" if path else (call.name or "a tool call")

    def alternatives(self):
        """Raven's own list of existing paths from a failed read, so the person can choose."""
        for effect, _ in self.unresolved.values():
            if effect.tool_name == "read_file" and (found := _SIMILAR.search(effect.detail or "")):
                paths = found[1].rstrip(".")
                return f" Existing similar paths: {paths}." + (" Which one do you mean?" if "," in paths else "")
            if effect.tool_name == "read_file" and (found := _ABSENT.search(effect.detail or "")):
                return f" No file with that name in the workspace. Top level: {found[1].rstrip('.')}."
        return ""

    def unread(self):
        """Files the request asks to read or summarize that no operation of this turn has read."""
        # Only when no read was attempted at all: failed and rejected reads have their own handling.
        # Quoted text is data, and any prohibition or exception leaves the decision to the model.
        text, _ = _direct_text(self.prompt)
        if (not _CONTENT.search(text) or _BAN.search(text)
                or any(e.tool_name in ("read_file", "query_csv") for e in self.effects)):
            return set()
        return set(_NAME.findall(text))

    def had_failures(self):
        return any(effect.status != "ok" for effect in self.effects)

    def emit(self, kind, message, **operation):
        if self.on_event is not None:
            self.on_event(AgentEvent(kind, message, **operation))

    def instruct(self, text):
        self.messages.append({"role": "user", "content": text})

    def stop(self, reason):
        self.force_final = True
        self.instruct(reason + " Stop calling tools and concisely report what succeeded, "
                      "what failed, and what remains incomplete.")

    def failure(self, key, reason):
        self.failures[key] = self.failures.get(key, 0) + 1
        if self.failures[key] >= MAX_REPEATED_FAILURES:
            self.stop(reason)

    def apply_change(self, change, publish):
        if self.verification is None:
            self.verification = VerificationTurn(self.agent.workspace, self.agent.ledger, self.budget.deadline,
                                                 self.authorize, self.budget.cancel_event, no_imports=self.no_imports)
        if not self.dependency:
            return self.verification.apply(change, publish)

        def guarded_publish():
            # Approval and project checks may have taken time. Revalidate immediately before publication.
            check_current(self.budget.cancel_event, self.current)
            path, stamp = self.dependency
            try:
                if stamp is not None and self.agent.workspace.fingerprint(path) == stamp:
                    return publish()
            except (OSError, WorkspaceError):
                pass
            return ToolResult(False, "", "Source changed before publication.", code="STALE_FILE",
                              effect_status="unchanged", target_path=change.path)

        return self.verification.apply(change, guarded_publish)

    def verification_status(self):
        return self.verification.final_status() if self.verification is not None else ("", False, False)

    def final_evidence(self, status, incomplete):
        """Attach trusted machine-readable outcomes independently of generated prose."""
        check_outcome = ""
        if self.verification is not None:
            if incomplete:
                check_outcome = "incomplete"
            elif self.verification.files and self.verification.project.status == "PASS":
                check_outcome = "passed"
        if self.required_writes:
            status = (status + " File change not confirmed: " + ", ".join(sorted(self.required_writes)) + ".").strip()
            check_outcome = "incomplete"
        if self.pending_reads:
            check_outcome = "incomplete"
        if self.not_run:
            # A proposed action that never ran is never reported as done.
            status = (status + " Not run: " + "; ".join(self.not_run.values()) + ".").strip()
            check_outcome = "incomplete"
        # A request number no checked operation used may be a dropped constraint.
        unused = sorted(self.requested - {n.lstrip("-") for n in self.consumed}) if self.consumed is not None else []
        if unused:
            status = (status + f" Request number(s) {', '.join(unused)} not used by a checked operation.").strip()
            if check_outcome != "incomplete":
                check_outcome = "unverified"
                if not self.unresolved:
                    status += " Task completion unverified."
        # A later, unrelated success cannot clear a failed action. A proposal
        # outside a tool's input domain says nothing about the user's goal.
        succeeded = any(e.status == "ok" for e in self.effects)
        if not self.unresolved:
            if self.not_run and not incomplete:
                status += " Task incomplete."
            return status, check_outcome
        registered = {schema["function"]["name"] for schema in self.agent.registry.schemas()}
        for effect, code in self.unresolved.values():
            if effect.status == "denied" and effect is self.effects[-1]:
                return status, "incomplete"  # already reported by the stop message
            name = effect.tool_name
            label = f" ({name})" if name in registered else ""
            when = "Last" if effect is self.effects[-1] else "Earlier"
            status = (status + f" {when} operation{label} unsuccessful.").strip()
            if (effect.action_class != ActionClass.READ_ONLY or effect.status in {"cancelled", "uncertain", "denied"}
                    or name not in registered or (not succeeded and code != "INAPPLICABLE")):
                check_outcome = "incomplete"
            elif check_outcome != "incomplete":
                check_outcome = "unverified"
        if not incomplete:
            status += " Task incomplete." if check_outcome == "incomplete" else " Task completion unverified."
        return status, check_outcome

    def timeout(self, on_text):
        if self.verification is None:
            raise RavenError("The request timed out")
        status, _, _ = self.verification_status()
        text = "Time budget exhausted before a final response. Task incomplete."
        if on_text:
            on_text(text)
        return Reply(text, "length", tool_steps=len(self.effects), effects=tuple(self.effects),
                     verification_status=status, check_outcome="incomplete")

    def handle_call(self, outcome, limit, on_status) -> bool:
        call = outcome.tool_calls[0]
        if self.correcting_read and (call.name != "read_file" or outcome.finish == "length"):
            alternatives = self.alternatives()
            self.stop_message = (f"I couldn't read {', '.join(sorted(self.pending_reads))}.{alternatives}"
                                 if alternatives and self.pending_reads
                                 else "I couldn't correct the file read. Please clarify the request.")
            return False
        if (call.name in ("write_file", "edit_file") and (not self.read_requests or self.pending_reads)
                and re.match(r"(?i)^read [\w./-]+ and copy\b", self.prompt)):
            self.not_run[("copy", "")] = "copy without a confirmed source read"
            self.stop_message = "I couldn't confirm the source read. Copy skipped."
            return False
        if self.numeric_repair and call.name not in {"calculate", "read_file", "query_csv"}:
            self.not_run[("repair", "")] = "additional action during numerical correction"
            self.stop_message = "I couldn't verify the answer. No further changes were made."
            return False
        if outcome.finish == "length":
            self.truncated(call.name, limit)
        else:
            self.emit("tool_start", call.name)
            if on_status:
                on_status(f"Running {call.name}...")
            if not self.execute(call):
                return False
            if (self.attempts.refresh and call.name == "edit_file" and not self.force_final and
                    len(self.effects) < MAX_TOOL_CALLS and time.monotonic() < self.budget.deadline):
                check_current(self.budget.cancel_event, self.current)
                emit("recovery_started", "verifier", reason="refresh_source")
                self.emit("tool_start", "read_file")
                if not self.execute(ToolCall("refresh", "read_file",
                                             json.dumps({"path": self.attempts.target})), exact_path=True):
                    return False
                if self.attempts.refresh:
                    self.stop_message = "The current source could not be verified."
                    return False
        if on_status:
            on_status("Generating...")
        return True

    def truncated(self, name, limit):
        # Truncation precedes registry validation. Do not trust generated
        # function names in persistent reflection or in retry instructions.
        if not any(schema["function"]["name"] == name for schema in self.agent.registry.schemas()):
            name = "unknown"
        effect = EffectRecord(name, ActionClass.READ_ONLY, f"{name} (truncated at max_tokens)", "error",
                              "Tool call arguments were truncated at the output token limit.")
        self.effects.append(effect)
        self.unresolved[(name, "")] = (effect, "TRUNCATED")
        self.agent.ledger.record(effect)
        detail = (f"exceeded the {limit}-token output limit; "
                  f"start Raven with a larger --max-tokens (up to {MAX_OUTPUT}) for longer writes")
        self.emit("tool_error", f"[truncated] {name} {detail}", state="failed", tool=name, detail=f"Not run: {detail}")
        self.messages.append({
            "role": "assistant",
            "content": f"[Attempted tool call `{name}` was truncated at the output token limit before completion.]",
        })
        advice = (execution.single_file_note(_direct_text(self.prompt)[0], limit)
                  or " Split large file writes into smaller, focused modules or shorter edits, and continue.")
        self.instruct(f"Your `{name}` tool call was cut off at the output token limit ({limit} tokens) "
                      "and was not executed." + advice)
        self.failure((name, "__truncated__"), "The tool call was truncated repeatedly.")

    def _untrusted_sources(self):
        yield self.evidence
        for message in self.messages:
            if message["role"] == "tool":
                yield message["content"]
            elif message["role"] == "assistant" and _OBSERVATIONS in message["content"]:
                yield message["content"].partition(_OBSERVATIONS)[2]

    def execute(self, call, *, exact_path=False) -> bool:
        """Return whether the model may continue after this proposal."""
        self.last_arguments = call.arguments
        try:
            args = strict_parse_arguments(call.arguments)
        except (ValueError, RecursionError):
            args = {}
        path = _proposed_path(call.arguments, str(self.agent.workspace.root))
        attempts = self.attempts
        trusted = attempts.edit_goal and attempts.target == path
        if (attempts.edit_goal and call.name in ("edit_file", "write_file") and path.endswith(".py")
                and path != attempts.target and execution.FOLLOW.match(self.prompt)):
            self.not_run[(call.name, "wrong_target")] = "unconfirmed artifact"
            self.stop_message = "The proposed file differs from the referenced program."
            return False
        arguments = json.dumps(args, sort_keys=True) if call.name == "edit_file" and args else call.arguments
        if (call.name == "edit_file" and arguments in attempts.edits and
                self.unresolved.get(attempts.edits[arguments], (None, ""))[1] == "TARGET_NOT_FOUND" or
                call.name == "run_command" and attempts.duplicate(call.name, args)):
            self.stop_message = "Skipped a repeated attempt without a new correction."
            self.not_run[(call.name, "repeat")] = self.stop_message
            emit("retry_blocked", "verifier", reason="unchanged_attempt")
            return False
        # A repair may read exactly the artifact bound by the current user's edit.
        # Do not synthesize a grant, change the path or authorize alternate files.
        reading = (trusted and call.name == "read_file" and
                   assess_read(self.prompt, path, str(self.agent.workspace.root), ())[0] == ReadDecision.PASS)
        question = f"Read {path}" if reading else self.prompt
        if reading:
            emit("artifact_bound", "verifier", target=obs.tag(path), reason="edit_prerequisite")
        self.not_run.pop(self.signature(call.name, call.arguments), None)
        result, effect = self.agent.registry.dispatch(
            call.name, call.arguments, authorizer=self.authorize, cancel_event=self.budget.cancel_event,
            workspace_root=str(self.agent.workspace.root), question=question,
            ledger=self.agent.ledger, apply_change=self.apply_change,
            untrusted=self._untrusted_sources() if call.name == "read_file" else (),
            evidence=dict(self.agent.results), exact_path=exact_path or reading,
        )
        if (result.code == "INAPPLICABLE" and call.name == "calculate" and not self.result_ids
                and any(e.tool_name == "read_file" and e.status == "ok" and (e.target_path or "").endswith(".csv")
                        for e in self.effects)):
            result = replace(result, guidance="INAPPLICABLE: read_file supplies no result IDs. Use query_csv "
                             "with the requested aggregates first, then calculate with its result IDs.")
        self.last_result = result
        self.effects.append(effect)
        if result.ok and call.name in ("write_file", "edit_file"):
            self.required_writes.discard(effect.target_path)
        if effect.target_path:
            self.not_run.pop((call.name, effect.target_path), None)
        keys: list[str] = []
        check_current(self.budget.cancel_event, self.current)
        if self.verification is not None:
            if call.name == "run_command" and result.code in {"EXITED", "TIMEOUT"}:
                if effect.action_class == ActionClass.READ_ONLY:
                    self.verification.rejections.clear()
                else:
                    self.verification.invalidate_after_command()
            if call.name == "delete_file" and result.ok:
                self.verification.after_delete(result.target_path)

        key = (call.name, arguments)
        if result.ok:
            self.unresolved.pop(key, None)
        elif result.code not in ("READ_BLOCK", "READ_CLARIFY"):
            self.unresolved[key] = (effect, result.code)

        if result.execution:
            attempts.process(key, result.execution, self.unresolved)
            if attempts.repair:
                diagnostic = python_failure(result.execution.stderr, self.agent.workspace.root, attempts.target)
                hint = next_action(diagnostic.kind) if diagnostic else ""
                if diagnostic and diagnostic.kind == "UnboundLocalError":
                    hint = ("Assignment in a function makes a variable local. Inspect its scope inside that "
                            "function. Use a parameter and return value or an explicit global declaration "
                            "inside the function for intended shared state. Reinitializing outside cannot fix it.")
                result = replace(result, guidance=(hint + " " + attempts.repair).strip())
        elif call.name in ("edit_file", "read_file", "write_file"):
            attempts.file(key, effect.target_path or path, result, self.unresolved)
            if attempts.repair and trusted:
                result = replace(result, guidance=attempts.repair)
        if call.name == "read_file" and effect.status == "ok":
            # A read Raven resolved (notes.txt -> docs/notes.txt) satisfies the literal request.
            self.read_requests.add(_proposed_path(call.arguments, str(self.agent.workspace.root)))
        if call.name == "read_file" and effect.status != "denied":
            self.pending_reads = requested_reads(self.prompt, str(self.agent.workspace.root))
            self.pending_reads.difference_update(
                e.target_path for e in self.effects if e.tool_name == "read_file" and e.status == "ok"
            )
            self.pending_reads.difference_update(self.read_requests)
        if call.name == "read_file" and result.code in ("READ_BLOCK", "READ_CLARIFY"):
            self.emit("tool_error", f"[rejected] {effect.summary}", state="warn", tool=call.name,
                      detail=f"Rejected: {effect.summary}")
            self.correcting_read = True
            # One budget for the entire turn, even across successful operations.
            if (result.code == "READ_CLARIFY" or result.target_path in self.rejected_reads
                    or len(self.rejected_reads) >= MAX_READ_CORRECTIONS):
                self.stop_message = effect.summary
                return False
            self.rejected_reads.add(result.target_path)
        elif effect.status == "denied":
            self.emit("tool_denied", f"[denied] {effect.summary}", state="warn", tool=call.name,
                      detail=f"Denied: {effect.summary}")
            # Interactive refusals end the turn. Programmatic workspace policies can
            # reject a file proposal while allowing an alternative repair.
            if self.stop_on_denial or self.authorize is None or call.name not in {"edit_file", "write_file"}:
                return False
        elif not result.ok:
            error = result.error.removeprefix("Tool execution error: ")
            self.emit("tool_error", f"[error] {effect.summary}: {result.error}", state="failed", tool=effect.tool_name,
                      detail=error if effect.summary == effect.tool_name else f"{effect.summary}: {error}")
            if self.correcting_read:
                self.stop_message = "The revised read failed. Please check the file path."
                return False
        else:
            self.correcting_read = False
            if result.consumed is not None:
                self.consumed = (self.consumed or set()) | result.consumed
            keys = [self.agent.remember(item) for item in result.evidence]
            if effect.action_class == ActionClass.READ_ONLY:
                # A recipe replays what Raven executed: bound paths and result IDs, not retyped values.
                self.trace.append(Step(call.name, result.arguments or call.arguments, tuple(keys),
                                       tuple(item.value for item in result.evidence),
                                       tuple(item.group for item in result.evidence) if any(
                                           item.group for item in result.evidence) else ()))
            self.result_ids.update(keys)
            self.result_ids.update(result.references)
            self.emit("tool_done", f"[{call.name}] {effect.summary}" + (f" → {', '.join(keys)}" if keys else ""),
                      state="ok", tool=call.name, detail=effect.summary,
                      results=tuple((key, item.value) for key, item in zip(keys, result.evidence)))
            if (self.agent.registry.confirm_reads and len(self.observations) < 3
                    and call.name in ("read_file", "query_csv", "calculate")):
                small = not result.truncated and len(result.output.encode()) <= 512
                observation = result.output if small and call.name != "calculate" else effect.summary
                self.observations.append(observation[:512])

        call_id = call.id or f"call_{len(self.effects)}"
        clean = neutralize if self.correcting_read else str
        # Templates without tool-call support can drop `tool_calls`; the call's own text keeps it visible.
        self.messages.extend((
            {"role": "assistant", "content": clean(call.text)} if call.text else
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": call_id, "type": "function", "function": {"name": call.name, "arguments": clean(call.arguments)}},
            ]},
            {"role": "tool", "tool_call_id": call_id,
             "content": _format_tool_message(result, read=call.name == "read_file", ids=keys)},
        ))
        emit("tool_context", "raven", level="DEBUG", private={"message": self.messages[-1]["content"]})
        self.observe_progress(call, result)
        return True

    def observe_progress(self, call, result):
        if result.code == "CSV_SCHEMA":
            signature = (result.target_path, result.output)
            if signature in self.schemas_seen and not self.force_final:
                self.stop("These CSV columns were already returned.")
            self.schemas_seen.add(signature)
        if result.ok or result.rejection_attempts:
            self.failures.clear()
            if result.rejection_attempts >= STOP_ATTEMPT:
                if not self.force_final:
                    self.stop("The same rejected change keeps repeating.")
                if self.verification is not None:
                    self.verification.stopped_on_repetition = True
                self.emit("status", "[verification] stopped after persistent rejected-candidate repetition")
        elif result.code == "INAPPLICABLE":
            # Changing copied literals cannot supply missing request operands or result IDs.
            self.failure((call.name, result.code), "Repeated calculations without eligible operands.")
        else:
            # Equivalent encodings and alternating failures cannot renew the retry budget.
            try:
                args = json.loads(call.arguments)
                if call.name == "calculate" and isinstance(args, dict) and isinstance(args.get("expression"), str):
                    args["expression"] = args["expression"].replace(" ", "")
                key = json.dumps(args, sort_keys=True)
            except (ValueError, RecursionError):
                key = call.arguments.strip()
            self.failure((call.name, key), "The same tool call failed repeatedly.")

        if self.force_final or self.stagnation is None or call.name != "run_command":
            return
        try:
            args = json.loads(call.arguments)
        except (ValueError, RecursionError):
            args = {}
        command = str(args.get("command", "")) if isinstance(args, dict) else ""
        signal = self.stagnation.observe_command(command, result.output)
        if signal == "nudge":
            self.emit("status", f"[stagnation] repeated unchanged output for `{command}`")
            self.instruct(f"Notice: `{command}` produced the exact same output repeatedly across edits. "
                          "Your recent changes are not changing the observed result. Inspect the actual "
                          "failing logic carefully or try a different diagnostic approach before editing again.")
        elif signal == "stop":
            self.emit("status", f"[stagnation] stopping after persistent unchanged output for `{command}`")
            self.stop("Repeated runs continue to produce unchanged output with no measurable progress.")
