"""Owner-approved plans and local reminders. No inference or general-purpose execution."""
from datetime import datetime, timedelta
import json
import sys
import time
from uuid import uuid4

from .store import clean
from . import skills

MODES = {"reactive", "suggestive", "supervised", "delegated"}
COMMANDS = {"/goal", "/tasks", "/task", "/initiative", "/delegate"}
HELP = """Create /goal title | first step | next step. Use /tasks to review current numbers.
 /task NUMBER next, pause, resume, cancel, done, or after OTHER_NUMBER
 /task NUMBER due 15m or due YYYY-MM-DD HH:MM (local time), by DATE TIME for expiry
 /task NUMBER event for a verified local tool result. /delegate NUMBER SKILL_NUMBER input
 /task NUMBER run confirms one bound text transformation. Results appear in /tasks.
 /initiative reactive, suggestive, supervised or delegated. Reactive stops every timer.
 /initiative quiet 22 7 or quiet off. /initiative interval MINUTES. /initiative power ac or any.
All controls apply to this session and scope. Delegation never runs shell, file tools or inference."""


def when(text, now):
    if text.endswith("m") and text[:-1].isdigit():
        minutes = int(text[:-1])
        if 0 <= minutes <= 525600:
            return now + 60 * minutes
    return datetime.strptime(text, "%Y-%m-%d %H:%M").timestamp()


def on_ac():
    if sys.platform != "darwin":
        return False
    # Query the current source at execution time. Never cache an AC grant.
    import ctypes as c
    try:
        io = c.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
        cf = c.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        io.IOPSCopyPowerSourcesInfo.argtypes, io.IOPSCopyPowerSourcesInfo.restype = [], c.c_void_p
        io.IOPSGetProvidingPowerSourceType.argtypes = [c.c_void_p]
        io.IOPSGetProvidingPowerSourceType.restype = c.c_void_p
        cf.CFRelease.argtypes, cf.CFRelease.restype = [c.c_void_p], None
        cf.CFStringGetCString.argtypes = [c.c_void_p, c.c_char_p, c.c_long, c.c_uint32]
        cf.CFStringGetCString.restype = c.c_bool
        state = io.IOPSCopyPowerSourcesInfo()
        if not state:
            return False
        try:
            source = io.IOPSGetProvidingPowerSourceType(state)
            name = c.create_string_buffer(64)
            return bool(source and cf.CFStringGetCString(source, name, len(name), 0x08000100)
                        and name.value == b"AC Power")
        finally:
            cf.CFRelease(state)
    except (AttributeError, OSError):
        return False


class Agenda:
    """Called only on the UI owner thread. Persist outcomes before announcing them."""
    def __init__(self, db, scope):
        self.db, self.scope = db, scope
        self.mode = "reactive"
        self.quiet = (22, 7)
        self.interval = 900
        self.ac_only = True
        self.last = 0
        self.last_input = time.time()

    def rows(self):
        return [(r, json.loads(r["value"])) for r in self.db.records(self.scope, kind="goal")
                if r["source"] != "imported/inactive"]

    def get(self, number):
        row = self.db.get(self.scope, int(number))
        if row["kind"] != "goal" or row["source"] == "imported/inactive":
            raise ValueError("Expected a local task number.")
        return row, json.loads(row["value"])

    def save(self, row, data):
        return self.db.save(self.scope, "goal", row["topic"], json.dumps(data, ensure_ascii=False),
                            replaces=row.get("id"))

    def describe(self, number, data):
        parts = [f"#{number} {data['status']} · {data['title']}"]
        if data['steps']:
            parts.extend(f"{'✓' if i < data['step'] else '·'} {text}" for i, text in enumerate(data["steps"]))
        for field in ("due", "by"):
            if data.get(field) is not None:
                parts.append(field + " " + datetime.fromtimestamp(data[field]).strftime("%Y-%m-%d %H:%M"))
        if data.get("event"):
            parts.append("after a successful local operation")
        if data.get("after"):
            dep = next((r["id"] for r, _ in self.rows() if r["topic"] == data["after"]), None)
            parts.append(f"after #{dep}" if dep else "blocked by missing dependency")
        if data.get("skill"):
            parts.append(f"skill #{data['skill']} on {data['input']!r}")
        if data.get("result"):
            parts.append("result " + data["result"])
        return " · ".join(parts)

    def configure(self, arg):
        parts = arg.split()
        if arg in MODES:
            self.mode = arg
        elif parts == ["quiet", "off"]:
            self.quiet = None
        elif len(parts) == 3 and parts[0] == "quiet":
            start, end = map(int, parts[1:])
            if not (0 <= start < 24 and 0 <= end < 24 and start != end):
                raise ValueError("Choose two distinct hours between 0 and 23.")
            self.quiet = (start, end)
        elif len(parts) == 2 and parts[0] == "interval" and 1 <= int(parts[1]) <= 1440:
            self.interval = int(parts[1]) * 60
        elif arg in ("power ac", "power any"):
            self.ac_only = arg == "power ac"
        elif arg:
            raise ValueError("Check /tasks for available initiative settings.")
        return (f"Initiative {self.mode} · quiet hours {self.quiet or 'off'} · "
                f"{self.interval // 60} min interval · {'AC only' if self.ac_only else 'any power'} · "
                "5s idle minimum. Re-arm explicitly after restart.")

    def ready(self, data):
        if not data.get("after"):
            return True
        return any(r["topic"] == data["after"] and d["status"] == "done" for r, d in self.rows())

    def execute(self, data, now):
        if (data["status"] != "open" or not data.get("skill") or not self.ready(data)
                or data.get("event") or data.get("due", 0) > now or data.get("by", float("inf")) <= now):
            raise ValueError("Task not ready, expired or missing a bound skill.")
        data["result"] = skills.apply(self.db, self.scope, data["skill"], data["input"])
        data["status"] = "done"

    def reminder(self, title, minutes):
        if len(self.rows()) >= 100:
            raise ValueError("Limit 100 tasks.")
        data = dict(title=clean(title, 150), steps=[], step=0, status="open",
                    due=when(minutes + "m", time.time()))
        notice = self.describe(self.save({"topic": uuid4().hex}, data), data)
        if self.mode == "reactive":
            notice += "\nReminders are off. Try ‘Raven, enable reminders’ and review the draft."
        return notice

    def command(self, cmd, arg, now=None):
        now = time.time() if now is None else now
        if cmd == "/initiative":
            return self.configure(arg)
        if cmd == "/tasks":
            rows = self.rows()
            return HELP + "\n" + "\n".join(self.describe(r["id"], d) for r, d in rows)
        if cmd == "/goal":
            parts = [clean(p, 150) for p in arg.split("|")]
            if len(parts) > 9 or len(arg.encode()) > 450 or len(self.rows()) >= 100:
                raise ValueError("Limit 100 tasks, 8 steps and 450 bytes per plan.")
            row = {"topic": uuid4().hex}
            data = dict(title=parts[0], steps=parts[1:], step=0, status="open")
        else:
            number, _, rest = arg.partition(" ")
            row, data = self.get(number)
            op, _, value = rest.partition(" ")
            if data["status"] not in ("open", "paused"):
                raise ValueError("Task already closed.")
            if cmd == "/delegate":
                if data["steps"]:
                    raise ValueError("Only a single task without manual steps may be delegated.")
                skills._load(self.db, self.scope, int(op), "active")
                data.update(skill=int(op), input=clean(value, 200))
            elif op == "after":
                dep, _ = self.get(value)
                links = {r["topic"]: d.get("after") for r, d in self.rows()}
                key = dep["topic"]
                while key:
                    if key == row["topic"]:
                        raise ValueError("Circular dependency.")
                    key = links.get(key)
                data["after"] = dep["topic"]
            elif op in ("due", "by"):
                data[op] = when(value, now)
            elif value:
                raise ValueError("Use one task action at a time.")
            elif op == "event":
                data["event"] = True
            elif op in ("pause", "cancel", "resume"):
                data["status"] = {"pause": "paused", "cancel": "cancelled", "resume": "open"}[op]
            elif op == "run":
                self.execute(data, now)
            elif op in ("done", "next"):
                if (data["status"] != "open" or not self.ready(data) or data.get("skill")
                        or now >= data.get("by", float("inf"))):
                    raise ValueError("Task not ready for manual completion.")
                if data["step"] < len(data["steps"]):
                    if op != "next":
                        raise ValueError("Review each step with next first.")
                    data["step"] += 1
                if data["step"] >= len(data["steps"]):
                    data.update(status="done", result="owner confirmed")
            else:
                raise ValueError("Use /tasks for available actions.")
        data.pop("notified", None)
        return self.describe(self.save(row, data), data)

    def event(self, reply):
        if self.mode == "reactive" or reply.finish != "stop" or not reply.effects:
            return
        if not all(e.status == "ok" and e.tool_name in {"read_file", "query_csv", "calculate"}
                   for e in reply.effects):
            return
        for row, data in self.rows():
            if data["status"] == "open" and data.get("event"):
                data.update(event=False, due=max(time.time(), data.get("due", 0)))
                self.save(row, data)

    def pending(self, now):
        if self.mode == "reactive":
            return []
        queue = []
        rows = self.rows()
        done = {r["topic"] for r, d in rows if d["status"] == "done"}
        for r, d in rows:
            if d["status"] != "open":
                continue
            if "by" in d:
                queue.append((d["by"], r["id"], r, d))
            if d.get("event") or d.get("notified") or (d.get("after") and d["after"] not in done):
                continue
            if "due" in d or "after" in d or d.get("skill"):
                queue.append((d.get("due", 0), r["id"], r, d))
        return sorted(queue, key=lambda entry: entry[:2])

    def delay(self, now, *, entries=None):
        if entries is None:
            entries = self.pending(now)
        if not entries:
            return None
        earliest = max(entries[0][0], self.last_input + 5, self.last + self.interval, now)
        if self.quiet:
            local = datetime.fromtimestamp(earliest)
            start, end = self.quiet
            if (local.hour - start) % 24 < (end - start) % 24:
                wake = local.replace(hour=end, minute=0, second=0, microsecond=0)
                earliest = (wake + timedelta(days=int(wake <= local))).timestamp()
        return max(0, earliest - now)

    def tick(self, now, *, busy=False, powered=on_ac):
        if busy:
            return ""
        entries = self.pending(now)
        if self.delay(now, entries=entries) != 0:
            return ""
        if self.ac_only and not powered():
            self.last_input = now + 55
            return ""
        _, _, row, data = entries[0]
        if now >= data.get("by", float("inf")):
            data["status"] = "expired"
        elif self.mode == "delegated" and data.get("skill"):
            try:
                self.execute(data, now)
            except ValueError:
                data.update(status="paused", result="check skill version and input")
        else:
            data["notified"] = True
        number = self.save(row, data)
        self.last = now
        message = self.describe(number, data)
        if data["status"] == "open" and self.mode == "supervised" and data.get("skill"):
            message += f" · review and confirm with /task {number} run"
        return message
