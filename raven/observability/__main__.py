"""Scrolling Raven observer. Recording and display choices are independent."""

import argparse
import json
import os
import shutil
import sys
import time
from collections import Counter

from . import store
from .diagnose import RULES, Analysis

PUBLIC = frozenset(
    [
        "execution_retained",
        "execution_retrieved",
        "execution_unavailable",
        "execution_invalidated",
        "functional_check",
        "artifact_bound",
        "artifact_changed",
        "artifact_refreshed",
        "claim_rejected",
        "edit_refresh_needed",
        "attempt_link",
        "retry_blocked",
        "response_source",
        "recovery_reconciled",
        "session_started",
        "session_ended",
        "runtime_selected",
        "turn_started",
        "turn_completed",
        "turn_failed",
        "turn_cancelled",
        "tools_available",
        "context_prepared",
        "context_compacted",
        "route_selected",
        "inference_requested",
        "inference_completed",
        "first_visible",
        "first_chunk",
        "model_response",
        "tool_proposed",
        "tool_validated",
        "tool_dispatch",
        "tool_started",
        "tool_failed",
        "tool_completed",
        "tool_context",
        "tool_interrupted",
        "response_finalized",
        "history_commit",
        "objectives",
        "approval_requested",
        "approval_granted",
        "approval_denied",
        "process_started",
        "process_completed",
        "process_interrupted",
        "verification_started",
        "static_check",
        "verification_completed",
        "completion_checked",
        "numeric_check",
        "recovery_started",
        "evidence_created",
        "capture_changed",
        "fixture_injection",
        "malformed",
        "drops",
        "returned_after_recovery",
    ]
) | {"TSR" + code for code in RULES}

LEVEL = {"DEBUG": 0, "INFO": 1, "WARNING": 2, "ERROR": 3, "CRITICAL": 4}
GROUPS = {
    "tools": ("registry", "shell", "authorization"),
    "verification": ("verifier", "evidence"),
    "inference": ("model", "runtime", "context"),
}
COMMANDS = (
    "monitor",
    "sessions",
    "inspect",
    "diagnose",
    "report",
    "replay",
    "neural-replay",
)


def arguments(argv=None):
    p = argparse.ArgumentParser(
        prog="run.py debug" if argv and argv[0] == "neural-replay" else "run.py",
        description="Tarsier · local Raven observer"
    )
    commands = p.add_subparsers(dest="cmd", required=True)
    for cmd in COMMANDS:
        s = commands.add_parser(cmd)
        if cmd == "sessions":
            continue
        s.add_argument("--session", required=cmd != "monitor")
        s.add_argument("--turn", type=int)
        s.add_argument("--request", type=int)
        s.add_argument("--operation", type=int)
        s.add_argument("--slow-ms", type=float, default=15000)
        s.add_argument("--max-calls", type=int, default=8)
        if cmd == "monitor":
            s.add_argument(
                "--max-mib",
                type=int,
                default=10,
                help="per log part, 1 to 100 MiB, two backups",
            )
            s.add_argument(
                "--record", action="store_true", help="rotate private metadata logs"
            )
            s.add_argument(
                "--record-sensitive",
                action="store_true",
                help="include explicitly enabled trace data",
            )
        if cmd == "neural-replay":
            s.add_argument("--layer", type=int, default=0)
            continue
        if cmd == "report":
            s.add_argument(
                "--format", choices=("text", "json", "markdown"), default="text"
            )
        if cmd == "replay":
            s.add_argument("--speed", type=float, default=1)
            s.add_argument("--step", action="store_true")
        s.add_argument("--search")
        s.add_argument("--level", choices=LEVEL, default="INFO")
        for opt in (
            *GROUPS,
            "errors",
            "warnings",
            "performance",
            "verbose",
            "trace",
            "prompt",
            "json",
            "no-color",
        ):
            s.add_argument("--" + opt, action="store_true")
    return p.parse_args(argv)


def clean(text):
    return "".join(c if c.isprintable() else ascii(c)[1:-1] for c in str(text))


def log(text):
    print(clean(text), file=sys.stderr, flush=True)


def selected(row, args):
    return all(
        getattr(args, key) is None or getattr(args, key) == row[f"{key}_id"]
        for key in ("turn", "operation", "request")
    )


def display(r, a):
    if not selected(r, a):
        return
    if a.prompt and r["event"] != "inference_requested":
        return
    groups = [name for name in GROUPS if getattr(a, name)]
    if (groups or a.performance) and not (
        any(
            r["origin"] in GROUPS[g] or g == "tools" and r["event"] == "tool_proposed"
            for g in groups
        )
        or a.performance
        and r.get("duration_ms") is not None
    ):
        return
    threshold = (
        3
        if a.errors
        else 2
        if a.warnings
        else 0
        if a.verbose or a.trace
        else LEVEL[a.level]
    )
    if LEVEL.get(r["level"], 0) < threshold:
        return
    public = (
        r if a.trace or a.prompt else {k: v for k, v in r.items() if k != "private"}
    )
    raw = json.dumps(public, ensure_ascii=True)
    if a.search and a.search.casefold() not in raw.casefold():
        return
    if a.json:
        print(raw, flush=True)
        return
    info = " ".join(
        f"{k}={v}"
        for k, v in r["data"].items()
        if v is not None
        and (
            a.verbose
            or k not in ("signature", "roles", "workspace", "covered", "enabled")
        )
    )
    ms = r.get("duration_ms")
    stamp = r["timestamp"][11:23]
    label = f"{r['level']:<7} T{r['turn_id']:<3} {r['origin']:<13} {r['event']} {r['status']}"
    if a.verbose:
        label += f" #{r['sequence']} R{r['request_id']} O{r['operation_id']}"
    line = clean(
        f"{stamp} {label} {f'{ms:.1f}ms ' if ms is not None else ''}{info}"
    ).rstrip()
    if not a.verbose and not a.trace:
        line = line[: shutil.get_terminal_size((126, 24)).columns]
    if sys.stdout.isatty() and not a.no_color and "NO_COLOR" not in os.environ:
        color = {"ERROR": 31, "WARNING": 33}.get(
            r["level"],
            {"model": 35, "registry": 34, "runtime": 36}.get(r["origin"], 37),
        )
        line = f"\033[{color}m{line}\033[0m"
    print(line, flush=True)
    if public.get("private"):
        print(
            "    DATA " + json.dumps(public["private"], ensure_ascii=True), flush=True
        )
    if r.get("redacted") or r.get("truncated"):
        print("    [private fields withheld or oversized]", flush=True)


def consume(rows, args, session, recorder=None, previous=0):
    analysis = Analysis(args.slow_ms, args.max_calls)
    before = None
    counts, metrics = Counter(), Counter()
    for row in rows:
        if row is None:
            analysis.feed(None)
            log("TSR025 invalid or partial frame. Diagnostics limited.")
            continue
        if recorder:
            recorder.write(row)
        scoped = args.cmd == "report" and selected(row, args)
        if scoped:
            prev_counts, prev_metrics = analysis.counts.copy(), analysis.metrics.copy()
        try:
            alerts = analysis.feed(row)
            if scoped:
                counts.update(analysis.counts - prev_counts)
                metrics.update(analysis.metrics - prev_metrics)
        except (KeyError, TypeError, ValueError, AttributeError, IndexError):
            analysis.feed(None)
            log("TSR025 invalid payload")
            continue
        if row["sequence"] <= previous:
            continue
        if args.cmd != "report" and selected(row, args):
            if args.cmd == "replay":
                if args.step:
                    log("Enter to advance")
                    input()
                elif before is not None and args.speed > 0:
                    time.sleep(
                        max(
                            0,
                            min(30, (row["monotonic_ns"] - before) / 1e9 / args.speed),
                        )
                    )
                before = row["monotonic_ns"]
            if args.cmd != "diagnose" or args.verbose or not args.json:
                display(row, args)
            for alert in alerts:
                if (
                    args.cmd == "diagnose"
                    or args.verbose
                    or args.warnings
                    or args.errors
                    or alert["confidence"] in ("CONFIRMED", "PROBABLE")
                ):
                    print(
                        json.dumps(alert)
                        if args.json
                        else clean(
                            f"DIAG {alert['diagnostic']} T{alert['turn']} {alert['confidence']} {alert['message']} "
                            f"({alert['component']})"
                        ),
                        flush=True,
                    )
    if args.cmd == "diagnose" and not args.json:
        relevant = [
            x for x in analysis.alerts if args.turn is None or x["turn"] == args.turn
        ]
        if not relevant:
            print("No matching diagnostic. This does not verify completion.")
        for alert in relevant:
            print(
                clean(f"{alert['diagnostic']} evidence {', '.join(alert['evidence'])}")
            )
            if alert["missing"]:
                print("Missing", alert["missing"])
            print(alert["investigate"])
    if args.cmd == "report":
        report = {
            "session": session,
            "counts": {k: v for k, v in counts.items() if k in PUBLIC},
            "gap": analysis.gap,
            "totals": {k: round(v, 3) for k, v in metrics.items()},
            "diagnostics": [
                x
                for x in analysis.alerts
                if args.turn is None or args.turn == x["turn"]
            ],
        }
        if args.format == "json" or args.json:
            print(json.dumps(report, indent=2))
        else:
            print(
                ("# " if args.format == "markdown" else "")
                + "TARSIER SESSION REPORT "
                + session
            )
            for key, value in report["counts"].items():
                print(f"- {key}  {value}")
            print(f"- session gaps  {analysis.gap}")
            for key, value in report["totals"].items():
                print(f"- {key}  {value}")
            for item in report["diagnostics"]:
                print(
                    f"- {item['diagnostic']} T{item['turn']} {item['confidence']} {item['message']}"
                )
    elif args.cmd == "monitor":
        c = analysis.counts
        log(
            f"Summary {session} turns={c['turn_completed']} inference={c['inference_requested']} "
            f"tools={c['tool_started']} failed={c['tool_failed']} drops={c['drops']} gaps={analysis.gap} "
            f"turn_ms={analysis.metrics['turn_completed_ms']:.1f} generated={analysis.metrics['generated']} "
            f"approval_ms={analysis.metrics['approval_granted_ms'] + analysis.metrics['approval_denied_ms']:.1f}"
        )
    return analysis.seq


def monitor(args):
    if not 1 <= args.max_mib <= 100:
        raise ValueError("--max-mib must be between 1 and 100")
    waiting = False
    last, previous = "", 0
    while True:
        for session, path in store.sockets():
            if args.session and args.session != session:
                continue
            try:
                writer = (
                    store.Recorder(
                        session, args.record_sensitive, args.max_mib * 1024 * 1024
                    )
                    if args.record or args.record_sensitive
                    else None
                )
                log(
                    f"TARSIER LIVE · {session} · "
                    + (
                        "SENSITIVE RECORDING"
                        if args.record_sensitive
                        else "METADATA RECORDING"
                        if writer
                        else "no recording"
                    )
                )
                if args.trace or args.prompt:
                    log(
                        "Private view requested. Enable /debug trace on in Raven for future events."
                    )
                previous = consume(
                    store.attach(path, session),
                    args,
                    session,
                    writer,
                    previous if last == session else 0,
                )
                last = session
                if args.session:
                    return
                waiting = False
            except (ConnectionError, TimeoutError, FileNotFoundError):
                continue
            break
        if not waiting:
            log(
                "Waiting for Raven. Start python3 run.py or use /debug on. Ctrl+C detaches."
            )
            waiting = True
        time.sleep(0.15)


def main(argv=None):
    a = arguments(argv)
    if os.name != "posix":
        raise RuntimeError("Live sockets and private recording permissions require Unix.")
    if a.cmd == "sessions":
        for session, path in store.sockets():
            print("LIVE", session, "pid", path.name.split("-")[0])
        for session in store.recordings():
            print("RECORDED", session)
    elif not store.SESSION.fullmatch(a.session or "0" * 16):
        raise ValueError("invalid session id")
    elif a.cmd == "monitor":
        monitor(a)
    elif a.cmd == "neural-replay":
        from .neural import replay

        replay(a)
    else:
        if a.cmd == "replay":
            log("Offline timeline only. No model or tools will run.")
        consume(store.offline(a.session), a, a.session)


def run(argv):
    try:
        main(argv)
    except KeyboardInterrupt:
        pass
    except (ValueError, OSError, ImportError, RuntimeError) as exc:
        log(f"Tarsier: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(run(None))
