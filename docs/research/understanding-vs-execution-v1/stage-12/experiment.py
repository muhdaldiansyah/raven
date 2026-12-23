"""Stage 12: free reasoning with thinking off (R) or on (T). Run from the Raven checkout.

  python3 -B docs/research/understanding-vs-execution-v1/stage-12/experiment.py freeze|check|run|score

freeze  extract the questions from the stage reports, verify the keys, write protocol.json and keys.json
check   start the server and compare rendered prompt lengths; no generation
run     exactly 32 generations, no retry; refuses to run twice
score   grade raw.jsonl and the historical Plan-to-Code outputs with one rule
"""
import gzip
import hashlib
import http.client
import json
import re
import socket
import statistics
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT))
CASES = [f"S{i}" for i in range(1, 9)] + [f"H{i}" for i in range(1, 9)]
INSTRUCTION = """Solve the following problem. Reason freely, using as much space as you need, before you answer.
If the problem asks for only the answer, that applies to the final line, not to your reasoning.
Finish with the final answer alone on the last line, in this form:
ANSWER: your final answer"""
SAMPLING = {"max_tokens": 4096, "stream": True, "stream_options": {"include_usage": True},
            "temperature": 0, "seed": 271828, "n": 1, "cache_prompt": False}
KEYS = dict(S1="140", S2="161", S3="530000", S4="520", S5="F,D,A", S6="270", S7="8", S8="12",
            H1="225", H2="260", H3="910000", H4="3300", H5="20", H6="20", H7="14", H8="11")
# Program outputs recorded in stage-7.md (S) and stage-8.md (H). Not rerun.
PLAN_TO_CODE = dict(S1="125", S2="161", S3="530000.0", S4="520", S5="F,D,A", S6="270", S7="8", S8="12",
                    H1="200", H2="310", H3="910000.0", H4="3300", H5="1.0", H6="20", H7="14", H8="11")


def dump(name, value):
    (HERE / name).write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n")


def sha(text):
    return hashlib.sha256(text.encode() if isinstance(text, str) else text).hexdigest()


def questions():
    found = {}
    for number, prefix in ((5, "S"), (6, "S"), (8, "H")):
        text = (HERE.parent / f"stage-{number}.md").read_text()
        for match in re.finditer(rf"(?ms)^### ({prefix}\d)\b.*?^~~~~text\n(.*?)\n~~~~$", text):
            if found.setdefault(match[1], match[2]) != match[2]:
                raise SystemExit(f"{match[1]} differs between reports")
    if sorted(found) != sorted(CASES):
        raise SystemExit("missing questions")
    return {case: found[case] for case in CASES}


def verified_keys():
    """Recompute each key from the problem statement."""
    rows = [("A", 12, 50, 1), ("B", 8, 40, 1), ("C", 20, 30, 0), ("D", 15, 45, 1), ("E", 10, 60, 1), ("F", 18, 35, 1)]
    andi, citra = 12 + 7, (12 + 5) * 2 - 7
    rina, dodi = 24 - 6, 18 + 6
    sari, rina = 36 + dodi // 2 - 5, rina + 5
    a = (150 - 30) // 4
    goods = (350000 + 250000) * 80 // 100 + 400000
    c = max(3, 0) + 6
    d = max(3, 5) + 4
    got = dict(S1=(150 + 30 - 15) - (40 - 15), S2=168 - 12 + 5, S3=600000 * 85 // 100 + 20000,
               S4=100 * 2 + 50 * 3 + 30 * 5 + 20,
               S5=",".join(r[0] for r in sorted(rows, key=lambda r: r[2]) if r[3] and r[1] >= 10 and r[2] <= 50),
               S6=120 + 150, S7=abs(citra - andi), S8=4 + max(6, 3) + 2,
               H1=(240 + 50 - 25) - (60 - 25 - 10) - (20 - 5), H2=(180 - 50 + 20 - 5) + (90 + 35 - 25) + 15,
               H3=goods + (30000 if goods < 900000 else 0), H4=2500 + min(800, (25000 - 10000) // 10 * 60 // 100),
               H5=abs(sari - rina), H6=(a + 30 + 10) - (2 * a - 10), H7=max(c, d) + 2 + 3, H8=max(4 + 5, 6 + 3) + 2)
    if {k: str(v) for k, v in got.items()} != KEYS:
        raise SystemExit("a key failed verification")
    return KEYS


def freeze():
    calls = []
    for index, (case, question) in enumerate(questions().items()):
        for arm in ("RT" if index % 2 == 0 else "TR"):
            calls.append({"case": case, "arm": arm, "thinking": arm == "T",
                          "prompt": f"{INSTRUCTION}\n\n{question}"})
    if len(calls) != 32:
        raise SystemExit("not 32 calls")
    dump("keys.json", {"keys": verified_keys(), "plan_to_code_outputs": PLAN_TO_CODE})
    dump("protocol.json", {"sampling": SAMPLING, "calls": calls})
    print({n: sha((HERE / n).read_bytes())[:16] for n in ("protocol.json", "keys.json", "experiment.py")})


class Server:
    def __enter__(self):
        from raven.engine import kapitsa
        from raven.models.registry import ModelSettings
        from raven.setup.assets import MODEL_FILE
        for name in ("kapitsa", "llama-server"):
            if subprocess.run(["pgrep", "-x", name], stdout=subprocess.DEVNULL).returncode != 1:
                raise SystemExit("Stop other inference first")
        if not kapitsa.model_verified():
            raise SystemExit(kapitsa.UNVERIFIED)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.alias = "qwen3.5-4b"
        self.command, env, *_ = kapitsa.server_command(self.port, self.alias, settings=ModelSettings(MODEL_FILE))
        self.log = (ROOT / "runs/stage-12-server.log").open("ab")
        self.child = subprocess.Popen(self.command, env=env, stdout=self.log, stderr=subprocess.STDOUT)
        try:
            for _ in range(240):
                if self.child.poll() is not None:
                    raise SystemExit("server exited")
                try:
                    self.models = self.json("GET", "/v1/models")
                    return self
                except OSError:
                    time.sleep(0.5)
            raise SystemExit("server did not start")
        except BaseException:
            self.__exit__()
            raise

    def __exit__(self, *_):
        self.child.terminate()
        try:
            self.child.wait(20)
        except subprocess.TimeoutExpired:
            self.child.kill()
            self.child.wait()
        self.log.close()

    def json(self, method, path, body=None):
        link = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        link.request(method, path, body and json.dumps(body), {"Content-Type": "application/json"})
        reply = link.getresponse()
        data = reply.read()
        link.close()
        if reply.status != 200:
            raise OSError(f"HTTP {reply.status}: {data[:200]!r}")
        return json.loads(data)

    def rendered_tokens(self, prompt, thinking):
        return self.json("POST", "/v1/messages/count_tokens", {
            "model": self.alias, "messages": [{"role": "user", "content": prompt}],
            "chat_template_kwargs": {"enable_thinking": thinking}})["input_tokens"]


def shell(*command):
    return subprocess.run(command, capture_output=True, text=True).stdout.strip()


def machine(pid):
    return {"server_rss_mib": int(shell("ps", "-o", "rss=", "-p", str(pid)) or 0) // 1024,
            "swap": shell("sysctl", "-n", "vm.swapusage"), "thermal": shell("pmset", "-g", "therm"),
            "battery": shell("pmset", "-g", "batt")}


def generate(server, body, archive):
    """One request. Everything the runtime sends is archived before it is interpreted."""
    row = {"reasoning": "", "content": "", "finish": None, "usage": None, "events": 0, "delta_keys": [], "other": []}
    link = http.client.HTTPConnection("127.0.0.1", server.port, timeout=180)
    start = time.perf_counter()
    try:
        link.request("POST", "/v1/chat/completions", json.dumps(body), {"Content-Type": "application/json"})
        reply = link.getresponse()
        row["http"] = reply.status
        if reply.status != 200:
            row["error"] = reply.read().decode(errors="replace")
        for line in reply:
            archive.write(line)
            if not line.startswith(b"data:") or line[5:].strip() == b"[DONE]":
                continue
            event = json.loads(line[5:])
            row["events"] += 1
            row["usage"] = event.get("usage") or row["usage"]
            extra = {k: v for k, v in event.items() if k not in ("id", "object", "created", "model", "choices", "usage")}
            if extra:
                row["other"].append(extra)
            for choice in event.get("choices", ()):
                row["finish"] = choice.get("finish_reason") or row["finish"]
                delta = choice.get("delta") or {}
                row["delta_keys"] = sorted(set(row["delta_keys"]) | set(delta))
                for key, name in (("reasoning_content", "reasoning"), ("content", "content")):
                    if delta.get(key):
                        row.setdefault(f"first_{name}_s", round(time.perf_counter() - start, 3))
                        row[name] += delta[key]
    except (OSError, ValueError, http.client.HTTPException) as error:
        row["error"] = repr(error)
    finally:
        link.close()
    row["seconds"] = round(time.perf_counter() - start, 3)
    return row


def run(generations=True):
    protocol = json.loads((HERE / "protocol.json").read_text())
    with Server() as server:
        meta = {"command": [part.replace(str(ROOT), ".") for part in server.command], "model": [{k: m[k] for k in ("id", "context_length", "slots")} for m in server.models["data"] if m["active"]],
                "python": sys.version.split()[0], "macos": shell("sw_vers", "-productVersion"),
                "chip": shell("sysctl", "-n", "machdep.cpu.brand_string"), "revision": shell("git", "rev-parse", "HEAD"),
                "sha256": {n: sha((HERE / n).read_bytes()) for n in ("protocol.json", "keys.json", "experiment.py")},
                "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "machine": machine(server.child.pid)}
        counts = [server.rendered_tokens(c["prompt"], c["thinking"]) for c in protocol["calls"]]
        if not generations:
            print(json.dumps(meta, indent=1))
            for call, count in zip(protocol["calls"], counts):
                print(call["case"], call["arm"], count)
            return
        with (HERE / "raw.jsonl").open("x") as out, gzip.open(ROOT / "runs/stage-12-sse.gz", "xb") as archive:
            def save(value):
                print(json.dumps(value, ensure_ascii=False), file=out, flush=True)

            save({"meta": meta})
            for number, (call, count) in enumerate(zip(protocol["calls"], counts), 1):
                if server.child.poll() is not None:
                    save({"aborted_before_call": number})
                    raise SystemExit("server exited")
                body = {"model": server.alias, **protocol["sampling"],
                        "messages": [{"role": "user", "content": call["prompt"]}],
                        "chat_template_kwargs": {"enable_thinking": call["thinking"]}}
                archive.write(f"### {number} {call['case']} {call['arm']}\n".encode())
                row = generate(server, body, archive)
                save({"call": number, "case": call["case"], "arm": call["arm"], "rendered_tokens": count,
                      "request": body, **row, "machine": machine(server.child.pid)})
                print(number, call["case"], call["arm"], row["finish"], row["seconds"], row.get("error", ""), flush=True)
            save({"finished": time.strftime("%Y-%m-%dT%H:%M:%S%z")})


def committed(text):
    """The answer on the last ANSWER line of the visible reply, without Markdown marks; None if absent."""
    lines = re.findall(r"(?im)^[\s*_#>`]*ANSWER[\s*_`]*:(.*)$", text)
    return re.sub(r"[*_`$]|\\boxed|\\text|[{}]", "", lines[-1]).strip() if lines else None


def correct(answer, key):
    """Same value. Currency, units, .0 and thousands separators are format, not semantics."""
    if not answer:
        return False
    if not key.isdigit():
        return re.sub(r"\s", "", answer).rstrip(".") == key
    numbers = re.findall(r"-?\d+(?:[.,]\d+)*", answer)
    if len(numbers) != 1:
        return False
    number = numbers[0]
    if re.fullmatch(r"-?\d{1,3}([.,]\d{3})+", number):
        number = re.sub(r"[.,]", "", number)
    return float(number.replace(",", ".")) == int(key)


def score():
    keys = json.loads((HERE / "keys.json").read_text())
    rows = [json.loads(line) for line in (HERE / "raw.jsonl").read_text().splitlines()]
    calls = [row for row in rows if "call" in row]
    grade = {case: {"P": {"answer": keys["plan_to_code_outputs"][case]}} for case in CASES}
    for row in calls:
        answer = committed(row["content"])
        usage = row["usage"] or {}
        details = usage.get("completion_tokens_details") or {}
        last = (row["content"].strip().splitlines() or [""])[-1].strip()
        grade[row["case"]][row["arm"]] = {
            "answer": answer, "last_line_ok": bool(re.match(r"ANSWER: \S", last)), "finish": row["finish"],
            "truncated": row["finish"] == "length", "input": usage.get("prompt_tokens"),
            "output": usage.get("completion_tokens"), "reasoning": details.get("reasoning_tokens"),
            "seconds": row["seconds"], "error": row.get("error")}
    for case, arms in grade.items():
        for item in arms.values():
            item["correct"] = correct(item["answer"], keys["keys"][case])
            item["exact"] = item["answer"] == keys["keys"][case]
    sets = {arm: {c for c in CASES if grade[c].get(arm, {}).get("correct")} for arm in "PRT"}
    patterns = {}
    for case in CASES:
        patterns.setdefault("".join(a for a in "PRT" if case in sets[a]) or "none", []).append(case)
    summary = {"calls": len(calls), "correct": {a: len(s) for a, s in sets.items()},
               "exact": {a: sum(grade[c].get(a, {}).get("exact", False) for c in CASES) for a in "PRT"},
               "solved_by": patterns, "oracle": {"RT": len(sets["R"] | sets["T"]), "PR": len(sets["P"] | sets["R"]),
                                                  "PT": len(sets["P"] | sets["T"]), "PRT": len(set().union(*sets.values()))}}
    for arm in "RT":
        items = [grade[c][arm] for c in CASES if arm in grade[c]]
        summary[arm] = {"truncated": sum(i["truncated"] for i in items), "errors": sum(bool(i["error"]) for i in items),
                        **{f"{k}_{n}": round(f([i[k] for i in items if i[k] is not None] or [0]), 1)
                           for k in ("input", "output", "reasoning", "seconds")
                           for n, f in (("median", statistics.median), ("sum", sum), ("max", max))}}
    dump("scores.json", {"summary": summary, "cases": grade})
    print(json.dumps(summary, indent=1, ensure_ascii=False))
    for case in CASES:
        print(case, keys["keys"][case], *(f"| {a} {grade[case].get(a, {}).get('answer')!r} "
              f"{'ok' if case in sets[a] else 'X'} {grade[case].get(a, {}).get('output', '')}" for a in "PRT"))


if __name__ == "__main__":
    {"freeze": freeze, "check": lambda: run(False), "run": run, "score": score}[sys.argv[1]]()
