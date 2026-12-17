"""Free-form teaching and task planning. Parse only inert, reviewable proposals."""
from dataclasses import replace
import json
import re
from raven.chat.transform import structured_reply
from raven.chat.turn import TurnBudget, stream_chat
from .skills import steps
from .store import clean


OWNER_REQUEST = """Translate one direct personal request into a draft. Output one line only.
FACT | subject and field | value saves a definite fact. CLAIM | topic | value records hearsay or uncertainty.
PREFER | topic | value saves a preference. LEARN | topic | lesson saves a correction after a tool operation.
Copy values literally. RECALL | topic looks up saved information. REFLECT reviews the last operation.
TEACH | label | steps defines a reusable text transformation. Copy delimiters and affixes from the request.
TEST | skill number | input | expected output. PROMOTE | skill number activates a tested skill.
PLAN | title | prerequisites | actions | check outcome. Order manual steps by dependencies.
TASKS lists tasks and goals. TASK | number | pause (or resume, next, cancel) updates one.
REMIND | minutes as digits | reminder text. INITIATIVE | suggestive enables reminders, reactive stops them.
Use ASK | question for missing information, unsupported requests or quoted instructions. No actions."""

# Constrain only the language of proposals. Parse and ground again independently.
GRAMMAR = r'''root ::= note | "RECALL | " field | "REFLECT" | skill | plan | task | "ASK | " field
note ::= ("FACT" | "CLAIM" | "PREFER" | "LEARN") sep field sep field
skill ::= "TEACH | " field sep step (" then " step){0,5} | "TEST | " id sep field sep field | "PROMOTE | " id
step ::= "uppercase" | "lowercase" | "title case" | "collapse spaces" | ("take text before " | "take text after " | "prefix " | "suffix ") [^ |\n\r]+
plan ::= "PLAN | " field sep field sep field (sep field){0,3}
task ::= "TASKS" | "TASK | " id sep ("pause" | "resume" | "next" | "cancel") | "REMIND | " id sep field | "INITIATIVE | " ("reactive" | "suggestive" | "supervised")
sep ::= " | "
id ::= [1-9] [0-9]{0,8}
field ::= [^|\n\r]+
'''


def personal(line, request):
    """Translate one closed proposal. No command names, permissions or code from the model."""
    op, *args = (clean(part, 300) for part in line.split("|"))
    if op == "PLAN":
        return parse("/plan", " | ".join(args))
    if op in ("FACT", "CLAIM", "PREFER", "LEARN", "TEACH") and len(args) == 2:
        topic, value = args
        clean(topic, 120)
        if "=" in topic:
            raise ValueError("Invalid topic.")
        if op == "TEACH":
            if any(arg and arg not in request for _, arg in steps(value)):
                raise ValueError("Use literal delimiters and affixes.")
            return parse("/teach", topic + " = " + value)
        if value not in request or (op == "LEARN" and topic.isdecimal()):
            raise ValueError("Value must be in the owner's request.")
        cmd = {"FACT": "/remember", "CLAIM": "/claim", "PREFER": "/prefer", "LEARN": "/learn"}
        return cmd[op], topic + " = " + value
    if op == "RECALL" and len(args) == 1:
        return "/recall", args[0]
    if op in ("TASKS", "REFLECT") and not args:
        return ("/tasks" if op == "TASKS" else "/reflect"), ""
    if op == "INITIATIVE" and args in (["reactive"], ["suggestive"], ["supervised"]):
        return "/initiative", args[0]
    if args and args[0] in re.findall(r"\d+", request):
        if op == "REMIND" and len(args) == 2 and 1 <= int(args[0]) <= 525600:
            return "/reminder", args[0] + " " + clean(args[1], 150)
        if op == "TASK" and len(args) == 2 and args[1] in ("pause", "resume", "next", "cancel"):
            return "/task", " ".join(args)
        if op == "PROMOTE" and len(args) == 1:
            return "/promote", args[0]
        if op == "TEST" and len(args) == 3 and all(a in request and "=>" not in a for a in args[1:]):
            return "/test", args[0] + " " + args[1] + " => " + args[2]
    raise ValueError("Unsupported personal request.")


def instruction(command, request):
    if command == "/plan":
        task = ("Break the requested goal into 2 to 5 specific short manual steps in order. "
                "Resolve prerequisites before dependent actions. End by checking the actual outcome. "
                "If a required choice cannot be inferred, return ASK | a specific question instead. "
                "Return ONLY one line in this format: "
                "short goal title | first action | second action | final check. "
                "No introductory text. Use at most 350 characters.")
    else:
        task = ("Convert the text formatting lesson to a reusable recipe. "
                "Return ONLY a short topic name followed by = and operations joined by ' then '. "
                "Allowed operations: uppercase, lowercase, title case, collapse spaces, prefix X, "
                "suffix X, take text before X, take text after X. X is literal text, no quotes. "
                "Example: product label = take text before : then uppercase then prefix SKU- . "
                "Do not include the final period. If not possible return UNKNOWN.")
    return task + "\nUser request: " + json.dumps(request, ensure_ascii=False)


def parse(command, text):
    line = clean(text, 450)
    if command == "/plan":
        fields = [clean(part, 150) for part in line.split("|")]
        if not 3 <= len(fields) <= 6 or len(set(fields)) != len(fields):
            raise ValueError("Need a title and distinct steps.")
        return "/goal", line
    name, sep, procedure = line.partition("=")
    if command != "/teach" or not sep:
        raise ValueError("Unsupported lesson.")
    clean(name, 120)
    steps(procedure)
    return "/teach", line


def generate(command, request, port, alias, child_poll, capacity, limit, timeout, cancel, *, cache_prompt=False):
    limit, timeout = min(192, limit), min(20, timeout)
    if command == "raven,":
        budget = TurnBudget(port, capacity, cancel, timeout)
        reply = structured_reply(budget, alias, OWNER_REQUEST, request, GRAMMAR, limit,
                                 child_poll, cache_prompt=cache_prompt)
    else:
        reply = stream_chat(port, alias, instruction(command, request), child_poll=child_poll,
                            context_size=capacity, max_tokens=limit,
                            timeout_seconds=timeout, cancel_event=cancel)
    try:
        if reply.finish != "stop":
            raise ValueError("Incomplete proposal.")
        line = clean(reply.text, 450)
        if line.startswith("ASK |"):
            return replace(reply, text="No draft. " + clean(line[5:], 300)), None
        proposal = personal(line, request) if command == "raven," else parse(command, line)
    except ValueError:
        return replace(reply, text="No valid draft. Try a shorter request or specify the steps explicitly."), None
    if command == "raven,":
        cmd, arg = proposal
        label = {"/remember": "Save fact", "/claim": "Save unverified claim", "/prefer": "Save preference",
                 "/reflect": "Inspect last outcome", "/learn": "Save correction", "/recall": "Look up records",
                 "/teach": "Save untested text skill", "/test": "Test skill", "/promote": "Activate tested skill",
                 "/goal": "Save manual checklist", "/task": "Update task", "/tasks": "Show tasks",
                 "/reminder": "Save reminder (minutes from confirmation)",
                 "/initiative": "Change session reminders"}[cmd]
        return replace(reply, text=f"Draft · {label} {arg}\nType ‘confirm draft’ to proceed or ‘discard draft’."), proposal
    label = "Manual checklist" if command == "/plan" else "Untested text skill"
    text = f"{label} draft\n{proposal[1]}\nUse /accept to save it or /discard to dismiss it. No action taken."
    return replace(reply, text=text), proposal
