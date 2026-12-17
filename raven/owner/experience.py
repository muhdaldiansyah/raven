"""Optional bounded conversation journal and owner-reviewed lessons."""
from datetime import date
import json
from uuid import uuid4

from .store import clean
from raven.chat.session import ArchiveCapacityError


def journal(db, scope, turn):
    value = json.dumps([turn.user, turn.assistant], ensure_ascii=False)
    return db.save(scope, "exchange", uuid4().hex, value, source="conversation")


def history_command(owner, history, arg):
    db, scope = owner.store, owner.scope
    if arg in ("on", "off"):
        owner.recording = arg == "on"
        return ("History on for this session. Future completed turns including file results are stored locally."
                if owner.recording else "History recording off. Existing copies kept.")
    rows = db.records(scope, kind="exchange")
    verb, _, rest = arg.partition(" ")
    if verb == "list":
        return "\n".join(f"#{r['id']} {r['created'][:19]} UTC · {json.loads(r['value'])[0][:90]}"
                         for r in rows[:20]) or "No saved conversations here."
    if verb == "resume":
        n = int(rest or 1)
        if not 1 <= n <= min(len(rows), 50):
            raise ValueError("Choose 1–50 available exchanges to resume.")
        selected = []
        for row in reversed(rows[:n]):
            pair = json.loads(row["value"])
            if (not isinstance(pair, list) or len(pair) != 2 or any(not isinstance(x, str)
                    or not x.strip() or "\0" in x for x in pair)):
                raise ValueError("Invalid saved exchange.")
            selected.append(pair)
        try:
            history.resume(selected)
        except ArchiveCapacityError as error:
            raise ValueError(str(error)) from error
        owner.used = True
        return f"Resumed {n} historical exchanges. Recording remains {'on' if owner.recording else 'off'}."
    return ("History " + ("on" if owner.recording else "off") + f" · {len(rows)} saved. "
            "Use /history on, off, list or resume COUNT. /forget NUMBER removes a saved exchange.")


def outcome(reply):
    """Propose a lesson only from trusted effect metadata, never generated prose."""
    events = [(e.tool_name, e.status) for e in reply.effects]
    if not events:
        return None
    failed = {name for name, status in events if status != "ok"}
    summary = ", ".join(f"{name} {status}" for name, status in events)
    if reply.check_outcome == "passed":
        summary = "project checks passed, " + summary
        lesson = "Keep the edit focused and run the approved project checks again on each new version."
    elif reply.check_outcome == "incomplete" and any(name in {"edit_file", "write_file"} for name, _ in events):
        summary = "verification incomplete, " + summary
        lesson = "Check current file contents and resolve verification failures before reporting the change complete."
    elif "query_csv" in failed or ("calculate" in failed and any(name == "query_csv" for name, _ in events)):
        lesson = "Check CSV columns first and use query_csv aggregate views for file calculations."
    elif "edit_file" in failed:
        lesson = "Read the current file and select a unique exact match before editing."
    elif ("edit_file", "ok") in events and ("read_file", "ok") in events:
        lesson = "A read followed by an exact edit worked. Verify the change against current requirements."
    elif ("query_csv", "ok") in events:
        lesson = "A validated CSV view ran. Verify the filters and rows before relying on the result."
    else:
        lesson = ""
    return summary, lesson


def reflect(owner, arg):
    if not owner.last:
        return "No completed tool observations in this memory session."
    summary, lesson = owner.last
    if not arg:
        return (summary + ("\nSuggested lesson: " + lesson if lesson else "") +
                "\nUse /learn TOPIC = your correction for future requests or /learn TOPIC for inspection only.")
    topic, sep, correction = arg.partition("=")
    if not sep and not lesson:
        raise ValueError("Supply your correction after =.")
    # A successful call does not validate a suggested strategy on future tasks.
    source = ("reviewed " if sep else "observation ") + summary[:155]
    return owner.store.save(owner.scope, "experience", topic,
                            correction if sep else lesson, source=source)


def knowledge(db, scope, arg, *, replaces=None):
    topic, _, detail = arg.partition("=")
    if detail.count("|") != 2:
        raise ValueError("Expected fact | source | YYYY-MM-DD.")
    value, source, until = (x.strip() for x in detail.split("|"))
    end = date.fromisoformat(until)
    if end < date.today():
        raise ValueError("Knowledge needs a current review date.")
    return db.save(scope, "knowledge", topic, value, source=f"{end.isoformat()} | {clean(source, 220)}", replaces=replaces)
