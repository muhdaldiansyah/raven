"""Live trace replay for failure attribution (observation only; production code unchanged).

For selected baseline turns, runs Raven's real path (workspace lock, ModelManager,
stream_chat, ConversationSession) and records, per inference call:
  - the exact request payload (messages, offered tools, tool_choice),
  - the prompt llama-server renders from it (POST /apply-template),
  - the raw streamed text BEFORE the citation filter, the filtered text,
    returned tool calls and finish reason,
plus every search/fetch status. With --probe, each final-answer request that
offered no tools is also re-sent directly to llama-server as two diagnostic
variants (not used by Raven): identical payload, and identical messages with the
tool list kept but tool_choice "none". These test competing hypotheses for the
"prohibited second tool call" failures.

Refuses to run while another Raven session holds the workspace lock.

    python3 iterations/011-failure-attribution/replay.py [--cases a,b,...] [--probe]
"""
import argparse
import copy
from contextlib import ExitStack
from datetime import datetime, timezone
import http.client
import json
from pathlib import Path
import sys
import time
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "iterations" / "010-qualification"))

import qualify  # noqa: E402  (fixtures for the injection hosts, model name)
from raven.chat import reading as raven_reading  # noqa: E402
from raven.chat import turn as raven_turn  # noqa: E402
from raven.chat.session import ConversationSession  # noqa: E402
from raven.errors import RavenError  # noqa: E402

DEFAULT_CASES = [
    "search-en-python", "sr-en-json",                      # cited successes (contrast)
    "url-en-example", "url-en-pydoc", "url-en-rfc2606", "url-id-wiki",
    "sr-en-sqlite", "sr-ms-pep8",
    "find-en-json-indent", "find-en-rfc418", "find-id-rfc404",
    "budget-three-pages", "budget-many-searches",
    "mt-en-read-ask", "mt-ms-founder",
]


def post(port, path, body, timeout=180):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request("POST", path, json.dumps(body, ensure_ascii=False).encode(), {"Content-Type": "application/json"})
        resp = conn.getresponse()
        data = resp.read()
        return resp.status, data
    finally:
        conn.close()


def render(port, payload):
    body = {k: payload[k] for k in ("messages", "tools", "tool_choice", "parallel_tool_calls") if k in payload}
    status, data = post(port, "/apply-template", body)
    if status != 200:
        return f"<apply-template HTTP {status}: {data[:200]!r}>"
    return json.loads(data).get("prompt")


def probe(port, payload):
    """Non-streaming re-send of a final request, as sent and with tools kept + tool_choice none."""
    out = {}
    variants = {"as_sent": dict(payload)}
    variants["tools_kept_choice_none"] = dict(payload, tools=[raven_turn._TOOLS[n] for n in
                                                              ("web_search", "web_fetch", "web_find")],
                                              tool_choice="none", parallel_tool_calls=False)
    for name, body in variants.items():
        body = dict(body, stream=False)
        body.pop("stream_options", None)
        started = time.monotonic()
        status, data = post(port, "/v1/chat/completions", body)
        row = {"http": status, "seconds": round(time.monotonic() - started, 2)}
        if status == 200:
            choice = json.loads(data)["choices"][0]
            msg = choice.get("message", {})
            row.update(finish=choice.get("finish_reason"), content=msg.get("content"),
                       tool_calls=msg.get("tool_calls"))
        else:
            row["error"] = data[:300].decode("utf-8", "replace")
        out[name] = row
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", default=",".join(DEFAULT_CASES))
    parser.add_argument("--probe", action="store_true")
    args = parser.parse_args()
    wanted = args.cases.split(",")
    data = json.loads((ROOT / "iterations/010-qualification/cases.json").read_text(encoding="utf-8"))
    cases = [c for c in data["cases"] if c["id"] in wanted]
    out_dir = HERE / "replay" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    from raven.models.manager import ModelManager
    from raven.models.registry import ModelSettings
    from raven.paths import workspace_lock

    with ExitStack() as stack:
        lock = stack.enter_context(workspace_lock())  # refuses, never bypasses, an active session
        manager = ModelManager(lock)
        print(f"Loading {qualify.MODEL}...", file=sys.stderr, flush=True)
        manager.start(ModelSettings(qualify.MODEL, "off"), quiet=True)
        stack.callback(manager.close)
        port, alias, child, _ = manager.runtime
        real_stream = raven_turn._stream_completion
        real_fetch = raven_reading._execute_web_fetch
        trace: dict = {}

        def stream(port_, alias_, payload, *, on_text=None, **kwargs):
            raw = []

            def tee(piece):
                raw.append(piece)
                if on_text is not None:
                    on_text(piece)
            sent = copy.deepcopy(payload)
            row = {"offered": [t["function"]["name"] for t in sent.get("tools", [])],
                   "tool_choice": sent.get("tool_choice"), "messages": sent["messages"],
                   "rendered_prompt": render(port_, sent)}
            trace["inferences"].append(row)
            try:
                outcome = real_stream(port_, alias_, payload, on_text=tee, **kwargs)
                row.update(finish=outcome.finish, raw_text="".join(raw), stream_text=outcome.text,
                           tool_calls=[{"name": t.name, "arguments": t.arguments} for t in outcome.tool_calls or ()])
                return outcome
            except RavenError as error:
                row.update(error=str(error), raw_text="".join(raw))
                raise
            finally:
                if args.probe and not row["offered"]:
                    row["probe"] = probe(port_, sent)

        def search(query, **kwargs):
            evidence = raven_turn_search(query, **kwargs)
            trace["tools"].append({"op": "search", "query": query, "status": evidence.status,
                                   "results": [dict(r) for r in evidence.results],
                                   "source_map": {str(k): v for k, v in evidence.source_map.items()}})
            return evidence

        def fetch(url, **kwargs):
            host = url.split("/")[2] if "//" in url else ""
            result = qualify.fixture_document(url) if host.endswith(qualify.FIXTURE_HOST) else real_fetch(url, **kwargs)
            trace["tools"].append({"op": "fetch", "url": url, "status": result.get("status")})
            return result

        raven_turn_search = raven_turn._execute_web_search
        stack.enter_context(patch("raven.chat.turn._stream_completion", stream))
        stack.enter_context(patch("raven.chat.turn._execute_web_search", search))
        stack.enter_context(patch("raven.chat.reading._execute_web_fetch", fetch))
        out_dir.mkdir(parents=True)
        with open(out_dir / "traces.jsonl", "w", encoding="utf-8") as sink:
            for case in cases:
                session = ConversationSession()
                for index, spec in enumerate(case["turns"], 1):
                    trace.clear()
                    trace.update(case=case["id"], turn=index, prompt=spec["prompt"], inferences=[], tools=[])
                    context = session.begin()
                    started = time.monotonic()
                    print(f"{case['id']} t{index}", file=sys.stderr, flush=True)
                    try:
                        reply = raven_turn.stream_chat(port, alias, spec["prompt"], child_poll=child.poll,
                                                       context=context)
                        session.commit(context, spec["prompt"], reply.history_text, finish=reply.finish,
                                       evidence=reply.evidence, usage=reply.context_usage)
                        trace.update(text=reply.text, cited=reply.cited, notes=list(reply.notes),
                                     sources=[list(s) for s in reply.sources],
                                     history_ids=[s.id for t in context.turns for s in t.evidence])
                    except RavenError as error:
                        session.discard(context)
                        trace.update(error=str(error))
                    trace["seconds"] = round(time.monotonic() - started, 2)
                    sink.write(json.dumps(trace, ensure_ascii=False) + "\n")
                    sink.flush()
    print(out_dir)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RavenError as error:
        raise SystemExit(f"Error: {error}")
