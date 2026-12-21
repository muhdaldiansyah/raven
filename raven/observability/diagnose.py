"""Conservative rules over provenance, not arbitrary strings in untrusted event data."""

import re
from collections import Counter, deque

from . import correlation

RULES = {
    **correlation.RULES,
    "001": ("Claim lacks a matching write in observed history", "agent/loop"),
    "002": ("Command failure claim after exit zero", "agent/loop.final_evidence"),
    "003": ("Success statement despite failed command", "agent/shell"),
    "004": (
        "Equivalent Python invocation succeeded after exit 127, earlier failure remains",
        "agent/loop.final_evidence",
    ),
    "005": ("Explicit write still pending", "agent/contracts"),
    "006": ("Completion claim while obligations remain", "agent/loop"),
    "007": ("Identical tool failed twice", "agent/loop.observe_progress"),
    "008": ("Multiple successful mutations on same target", "agent/registry"),
    "009": ("Dependency explanation lacks matching stderr evidence", "agent/shell"),
    "010": ("Target rejected or claim names a different file", "agent/read_validation"),
    "011": ("Action marker in model output is not a runtime receipt", "agent/loop"),
    "012": (
        "Checked value has no observed use in the requested result",
        "agent/calculations",
    ),
    "013": ("Numerical verifier found a contradiction", "agent/calculations"),
    "014": ("Stale source rejected", "agent/verification"),
    "015": ("Final text does not match an explicit integer-only suffix", "agent/exact"),
    "016": ("Successful mutation followed by numeric rejection", "agent/loop"),
    "017": ("Generation reached length limit", "engine/stream"),
    "018": ("Tool proposal truncated", "engine/stream"),
    "019": ("Inference count exceeds configured threshold", "agent/loop"),
    "020": ("Elapsed time exceeds configured threshold", "engine/stream"),
    "021": (
        "No history retained despite prior turns and no reported summary",
        "chat/turn",
    ),
    "022": ("Claim repeated or later read conflicts with prior claim", "agent/loop"),
    "023": ("Capability denial despite available command tool", "agent/tools"),
    "024": ("Execution claim extends beyond observed tests", "agent/verification"),
    "025": ("Incomplete telemetry. Absence cannot prove non-execution", "telemetry"),
}
CLAIM = re.compile(
    r"(?i)^(?:i(?:'ve| have)? |saya (?:telah |sudah )?)?(?:created|saved|wrote|membuat|menyimpan)"
    r" (?:a |the |single |python |file |berkas )*[\x60']?([\w./-]+\.\w+)[\x60']?[.!]?(?:\s|$)"
)
MISSING = re.compile(
    r"(?i)\b(?:missing (?:module |dependency )?|no module named ['\"]?|"
    r"cannot import )([a-z][a-z0-9_]*)"
)


class Analysis:
    def __init__(self, slow=15000, calls=8):
        self.slow, self.calls = slow, calls
        self.seq = 0
        self.gap = False
        self.counts = Counter()
        self.alerts = deque(maxlen=256)
        self.written = deque(maxlen=128)
        self.claims = deque(maxlen=128)
        self.active = False
        self.events = deque(maxlen=512)
        self.workspace = None
        self.metrics = Counter()
        self.context = correlation.Context()

    def note(self, row, code, confidence, *refs):
        message, hint = RULES[code]
        alert = {
            "diagnostic": "TSR" + code,
            "confidence": confidence,
            "severity": "WARNING",
            "provenance": "INFERRED" if confidence != "CONFIRMED" else "DERIVED",
            "session": row["session_id"],
            "turn": row["turn_id"],
            "message": message,
            "component": hint,
            "evidence": [x["event_id"] for x in (*refs, row)],
            "missing": "telemetry gap"
            if self.gap
            else "independent confirmation"
            if confidence != "CONFIRMED"
            else "",
            "investigate": "Compare referenced events and replay an isolated regression test.",
        }
        if code == "031":
            alert["severity"] = "INFO"
        self.alerts.append(alert)
        self.counts["TSR" + code] += 1
        self.fresh.append(alert)

    def feed(self, row):
        self.fresh = []
        if row is None:
            self.gap = True
            self.counts["malformed"] += 1
            return []
        if row["sequence"] != self.seq + 1 or row["drops"] > self.counts["drops"]:
            self.gap = True
            self.note(row, "025", "CONFIRMED")
        self.seq = row["sequence"]
        self.counts["drops"] = row["drops"]
        name, data = row["event"], row["data"]
        self.counts[name] += 1
        if name in (
            "turn_completed",
            "first_visible",
            "inference_completed",
            "approval_granted",
            "approval_denied",
            "process_completed",
            "verification_completed",
        ):
            self.metrics[name + "_ms"] += round(row.get("duration_ms") or 0, 3)
        if name == "inference_completed":
            for key in ("input_tokens", "generated"):
                if type(data.get(key)) is int:
                    self.metrics[key] += data[key]
        if name == "numeric_check" and row["status"] == "contradicted":
            self.note(row, "013", "CONFIRMED")
        if (
            name == "context_prepared"
            and data.get("prior")
            and data.get("retained") == 0
            and not data.get("covered")
        ):
            self.note(row, "021", "POSSIBLE")
        if name == "turn_started":
            self.workspace = None
            self.events.clear()
            self.active = True
        if len(self.events) == self.events.maxlen:
            self.gap = True
        self.events.append(row)
        if name == "tools_available":
            self.workspace = data["workspace"]
        if name == "tool_failed":
            if data.get("code") == "READ_BLOCK":
                self.note(row, "010", "CONFIRMED")
            if data.get("code") == "STALE_FILE":
                self.note(row, "014", "CONFIRMED")
            detail = row.get("private", {})
            if "Path does not exist" in detail.get("error", ""):
                start = next(
                    (
                        r
                        for r in reversed(self.events)
                        if r["event"] == "tool_validated"
                    ),
                    {},
                )
                path = start.get("private", {}).get("resolved", {}).get("path")
                if (
                    (self.workspace, path) in self.claims
                    and (self.workspace, path) not in self.written
                    and not self.gap
                ):
                    self.note(row, "022", "POSSIBLE")
        if name == "inference_completed" and row["status"] == "length":
            self.note(row, "017", "CONFIRMED")
        if name == "tool_proposed" and data.get("truncated_call"):
            self.note(row, "018", "CONFIRMED")
        if (
            name in ("inference_completed", "process_completed", "context_prepared")
            and (row.get("duration_ms") or 0) > self.slow
        ):
            self.note(row, "020", "CONFIRMED")
        self.context.observe(self, row)
        if name == "turn_completed":
            self.finish(row)
            self.active = False
        return self.fresh

    def finish(self, row):
        def entries(name):
            return [r for r in self.events if r["event"] == name]

        if not self.active:
            return
        calls = entries("inference_requested")
        if len(calls) > self.calls:
            self.note(row, "019", "CONFIRMED")
        checks = entries("completion_checked")
        pending = checks and checks[-1]["data"]["missing"]
        if pending:
            self.note(row, "005", "CONFIRMED", checks[-1])
        writes = [
            r
            for r in entries("tool_completed")
            if r["data"]["name"] in ("write_file", "edit_file")
        ]
        for r in writes:
            path = r.get("private", {}).get("path")
            if path:
                self.written.append((self.workspace, path))
        if not self.gap:
            correlation.repeated(
                self, row, writes, {r["operation_id"] for r in entries("tool_failed")}
            )
        if self.gap:
            return
        self.output_checks(row)
        processes = entries("process_completed")
        if (
            len(processes) == 2
            and checks
            and checks[-1]["data"]["unresolved"] == 1
            and checks[-1]["data"].get("failed") == ["run_command"]
            and not checks[-1]["data"].get("unread")
            and not checks[-1]["data"].get("deferred")
            and processes[0]["operation_id"] != processes[1]["operation_id"]
            and row["status"] == "incomplete"
            and not pending
            and not entries("approval_denied")
        ):
            a, b = (r["data"] for r in processes)
            if (
                a["exit"] == 127
                and b["exit"] == 0
                and a["equivalent"]
                and a["equivalent"] == b["equivalent"]
                and a["interpreter"] != b["interpreter"]
            ):
                self.note(row, "004", "PROBABLE", *processes)
        if (
            writes
            and row["status"] == "incomplete"
            and any(r["data"]["issues"] for r in entries("numeric_check"))
        ):
            self.note(row, "016", "POSSIBLE", *writes)
        if (
            entries("recovery_started")
            and row["status"] in ("passed", "returned")
            and not pending
        ):
            self.counts["returned_after_recovery"] += 1
        for draft in entries("model_response"):
            text = draft.get("private", {}).get("text", "").strip()
            if not text:
                continue
            if re.search(r"(?m)^\[Workspace actions: .+\]$", text) and not re.search(
                r"(?i)example|contoh|quoting|hypothetical", text
            ):
                self.note(row, "011", "CONFIRMED", draft)
                self.note(row, "032", "CONFIRMED", draft)
            claim = CLAIM.match(text)
            if claim:
                key = (self.workspace, claim[1])
                if key not in self.written:
                    if key in self.claims:
                        self.note(row, "022", "POSSIBLE", draft)
                    if (
                        writes
                        and not processes
                        and all(w.get("private", {}).get("path") for w in writes)
                    ):
                        self.note(row, "010", "POSSIBLE", draft, *writes)
                    if not writes and not processes:
                        self.note(row, "001", "POSSIBLE", draft)
                    if pending:
                        self.note(row, "006", "POSSIBLE", draft)
                    self.claims.append(key)
            if (
                processes
                and re.match(r"(?i)^(?:all tests passed|semua tes berhasil)", text)
                and all(r["data"].get("functional") == "NOT_TESTED" for r in processes)
                and not any(
                    r["data"].get("project") == "PASS"
                    for r in entries("verification_completed")
                )
            ):
                self.note(row, "024", "INSUFFICIENT_EVIDENCE", draft, *processes)
            if (
                processes
                and (dep := MISSING.search(text))
                and not any(
                    dep[1].lower() in r.get("private", {}).get("stderr", "").lower()
                    for r in processes
                )
            ):
                self.note(row, "009", "INSUFFICIENT_EVIDENCE", draft, *processes)
            if re.match(r"(?i)^I (cannot|can't) (?:run|execute) code", text) and any(
                "run_command" in r["data"]["enabled"]
                for r in entries("tools_available")
            ):
                self.note(row, "023", "POSSIBLE", draft)
            if len(processes) == 1 and not entries("approval_denied"):
                code = processes[0]["data"]["exit"]
                if code == 0 and re.match(r"(?i)^the command failed", text):
                    self.note(row, "002", "POSSIBLE", draft, *processes)
                if code and re.match(r"(?i)^the command succeeded", text):
                    self.note(row, "003", "POSSIBLE", draft, *processes)

    def output_checks(self, row):
        start = self.events[0]
        prompt = start.get("private", {}).get("input", "")
        if not re.search(
            r"(?i)[.?!]\s*(?:integer only|bilangan bulat saja)[.!]?\s*$", prompt
        ):
            return
        if row["status"] not in ("passed", "returned"):
            return
        final = next(
            (r for r in reversed(self.events) if r["event"] == "response_finalized"), {}
        )
        text = final.get("private", {}).get("text")
        if text is None:
            return
        if not re.fullmatch(r"[+-]?[0-9]+", text.strip()):
            self.note(row, "015", "POSSIBLE", start, final)
        values = [r for r in self.events if r["event"] == "evidence_created"]
        if len(values) == 1:
            value = values[0].get("private", {}).get("value", "")
            if (
                re.fullmatch(r"-?[0-9]+", value)
                and value not in text
                and not any(
                    values[0]["data"]["key"] in r["data"].get("references", [])
                    for r in self.events
                )
            ):
                self.note(row, "012", "POSSIBLE", values[0], final)
