"""V1 observations only. Keep a single bounded historical process per session."""

import json
import re

RULES = {
    "026": ("Prior output missing from a result follow-up request", "chat/turn"),
    "027": ("Metric claim lacks matching output", "agent/execution"),
    "028": ("Model answer conflicts with observed output", "agent/execution"),
    "029": ("Edit context missing or out of date", "agent/workspace"),
    "030": ("Read veto for an explicitly bound edit target", "agent/read_validation"),
    "031": ("Retry after a recorded source change", "agent/execution"),
    "032": ("Execution marker appears in model prose", "agent/loop"),
    "033": ("Non-finite numerical output observed", "agent/execution"),
    "034": ("Same prediction for different inputs", "agent/execution"),
    "035": (
        "Training or test success lacks independent confirmation",
        "agent/verification",
    ),
}
FOLLOW = re.compile(
    r"(?i)(?:what(?:'s| is| was) the (?:output|result)|show (?:the )?previous output|"
    r"berapa hasilnya|apa hasilnya|kenapa gagal|why did it fail)[?!. ]*"
)
METRIC = re.compile(
    r"(?i)\b(accuracy|akurasi|loss|presisi|precision)\s*(?:is|was|of|:|=)?\s*([0-9]+(?:\.[0-9]+)?%?)"
)


def metrics(text):
    direct = METRIC.findall(text.lower())
    reverse = re.findall(
        r"\b(\d+(?:\.\d+)?%)\s+(accuracy|akurasi|precision|presisi)\b", text.lower()
    )
    return set(direct) | {(key, value) for value, key in reverse}


SUCCESS = re.compile(
    r"(?i)\b(?:training (?:succeeded|completed|converged)|all tests passed|"
    r"pelatihan berhasil|semua tes berhasil|100% accuracy)\b"
)
OUTPUT = re.compile(
    r"(?im)^(?:input|masukan)\s*:\s*(.{1,100}?),\s*(?:output|prediction|prediksi)\s*:\s*([+-]?\d+(?:\.\d+)?)\s*$"
)
NUMBER = re.compile(r"[-+]?\d+(?:\.\d+)?")
NONFINITE = re.compile(r"(?i)(?<![\w.])[-+]?(?:nan|inf(?:inity)?)(?!\w)")


class Context:
    def __init__(self):
        self.previous = None
        self.current = None
        self.approval = 0
        self.checked = False
        self.retrieved = False
        self.follow = False

    def observe(self, a, row):
        name, data = row["event"], row["data"]
        private = row.get("private", {})
        if name in ("session_started", "execution_unavailable") or (
            name == "tool_failed"
            and data.get("name") == "run_command"
            and data.get("exit") is None
        ):
            self.previous = None
        if name == "turn_started":
            self.current = None
            self.checked = self.retrieved = False
            self.approval = 0
            self.follow = bool(FOLLOW.fullmatch(private.get("input", "").strip()))
        if name in ("approval_granted", "approval_denied"):
            self.approval += row.get("duration_ms") or 0
        if (
            name == "turn_completed"
            and not a.gap
            and row.get("duration_ms") is not None
        ):
            a.metrics["active_turn_ms"] += max(0, row["duration_ms"] - self.approval)
        if name == "execution_retrieved":
            self.retrieved = True
        if name == "attempt_link" and data.get("changed"):
            a.note(row, "031", "CONFIRMED")
        if name == "tool_failed":
            if data.get("name") == "edit_file" and data.get("code") in (
                "STALE_FILE",
                "TARGET_NOT_FOUND",
            ):
                a.note(
                    row,
                    "029",
                    "CONFIRMED" if data["code"] == "STALE_FILE" else "POSSIBLE",
                )
            if data.get("code") == "READ_BLOCK" and data.get("target") and not a.gap:
                for old in reversed(a.events):
                    if (
                        old["event"] == "artifact_bound"
                        and old["data"].get("target") == data["target"]
                    ):
                        a.note(row, "030", "POSSIBLE", old)
                        break
        if name == "process_completed":
            self.current = row
            self.previous = (a.workspace, row)
            self.checked = False
            output = private.get("stdout", "")
            if NONFINITE.search(output):
                a.note(row, "033", "CONFIRMED")
            pairs = OUTPUT.findall(output)
            if len({p[0] for p in pairs}) > 1 and len({p[1] for p in pairs}) == 1:
                a.note(row, "034", "POSSIBLE")
        if name == "functional_check":
            self.checked = row["status"] == "PASSED"
            if not self.current or "stdout" not in self.current.get("private", {}):
                if data.get("nonfinite"):
                    a.note(row, "033", "CONFIRMED")
                if data.get("constant"):
                    a.note(row, "034", "POSSIBLE")
        if name == "verification_completed" and data.get("project") == "PASS":
            self.checked = True
        if a.gap or not a.active or row.get("truncated") or row.get("redacted"):
            return
        process = self.current
        if (
            not process
            and self.follow
            and self.previous
            and a.workspace
            and self.previous[0] == a.workspace
        ):
            process = self.previous[1]
        if (
            process is None
            or process["data"].get("clipped")
            or process.get("redacted")
            or process.get("truncated")
        ):
            return
        out = process.get("private", {}).get("stdout", "").strip()
        if not out:
            return
        if (
            name == "inference_requested"
            and self.follow
            and not self.retrieved
            and self.current is None
        ):
            payload = private.get("payload", {})
            if isinstance(payload, dict) and payload.get("messages"):
                sample = out.splitlines()[-1]
                messages = json.dumps(payload["messages"], ensure_ascii=False)
                if (
                    len(sample) >= 3
                    and json.dumps(sample, ensure_ascii=False)[1:-1] not in messages
                ):
                    a.note(row, "026", "POSSIBLE", process)
        if name != "model_response" or data.get("proposals"):
            return
        text = private.get("text", "").strip()
        if re.search(r"(?i)\b(?:example|contoh|hypothetical|if|jika|suppose)\b", text):
            return
        if metrics(text) - metrics(out):
            a.note(row, "027", "INSUFFICIENT_EVIDENCE", process)
        answer = re.fullmatch(
            r"(?i)(?:(?:output|result|hasil)(?: is| was|:)?\s*)?([-+]?\d+(?:\.\d+)?)\.?",
            text,
        )
        if (
            answer
            and NUMBER.fullmatch(out)
            and len(out) < 80
            and len(answer[1]) < 80
            and float(out) != float(answer[1])
        ):
            a.note(row, "028", "PROBABLE", process)
        if SUCCESS.search(text) and not self.checked and not SUCCESS.search(out):
            a.note(row, "035", "INSUFFICIENT_EVIDENCE", process)


def repeated(a, row, writes, failed):
    """Treat a verified edit as a new attempt boundary for identical commands."""
    calls = {}
    seen = set()
    for event in a.events:
        op = event["operation_id"]
        if event["event"] == "tool_dispatch":
            sig = event["data"].get("signature")
            calls[op] = sig
            if op in failed and sig:
                if sig in seen:
                    a.note(row, "007", "POSSIBLE", event)
                seen.add(sig)
        if event["event"] == "artifact_changed" and event["data"].get("changed"):
            seen.clear()
    prior = {}
    for event in writes:
        target = event["data"].get("target")
        signature = calls.get(event["operation_id"])
        if target and target in prior and prior[target] == signature:
            a.note(row, "008", "POSSIBLE", event)
        prior[target] = signature
