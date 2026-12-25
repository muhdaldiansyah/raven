"""Shared pieces of the end-of-conversation routing experiment. Raven is only imported and read."""
import json, re, subprocess, sys, time
from pathlib import Path
sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(ROOT))
from experiments.web_v3_1 import mechanisms as m
from raven.chat.turn import _system_prompt
from raven.engine.context import _context_post
HERE = Path(__file__).parent
DAY = "2026-12-24"
SYSTEM = re.sub(r"Current date: [\d-]+", "Current date: " + DAY, _system_prompt(conversation=True))
INSTRUCTION = "Do not answer the last user message yet. " + m.ISOLATED
THINK = {"enable_thinking": True, "reasoning_effort": "low"}      # what Raven sends for Ora with reasoning on
BIAS = [[i, 100] for i in m.IDS.values()]

def level(name="kern.memorystatus_vm_pressure_level"): return int(subprocess.check_output(["sysctl", "-n", name]))
def wait_memory():
    for _ in range(30):
        if level() == 1: return
        time.sleep(1)
    sys.exit("tekanan memori tidak turun, berhenti")
def post(port, path, body): return _context_post(port, path, body, deadline=time.monotonic() + 10, cancel_event=None, response_bytes=4_000_000)
def http(port, path, body):
    from http.client import HTTPConnection
    c = HTTPConnection("127.0.0.1", port, timeout=180)
    try:
        c.request("POST", path, json.dumps(body, ensure_ascii=False).encode(), {"Content-Type": "application/json"})
        r = c.getresponse(); raw = r.read()
        if r.status != 200: raise ValueError((r.status, raw[:300]))
        return json.loads(raw)
    finally: c.close()
def talk(history, question):
    out = [dict(role="system", content=SYSTEM)]
    for u, a in history: out += [dict(role="user", content=u), dict(role="assistant", content=a)]
    return out + [dict(role="user", content=question)]
def answer(port, alias, messages, n=1):
    """Start of Raven's normal reply: the same request shape as a chat turn."""
    t = time.monotonic()
    r = http(port, "/v1/chat/completions", dict(model=alias, messages=messages, max_tokens=n, temperature=0, seed=271828, n=1,
             cache_prompt=True, tool_choice="none", stream=False, chat_template_kwargs=THINK))
    return dict(seconds=round(time.monotonic() - t, 4), cache_n=r["timings"]["cache_n"], prompt_n=r["timings"]["prompt_n"])
def tokens(port, alias, messages, tail=""):
    text = post(port, "/apply-template", dict(model=alias, messages=messages, chat_template_kwargs=THINK))["prompt"] + tail
    return post(port, "/tokenize", dict(content=text, add_special=True, parse_special=True))["tokens"], text
def at_end(port, alias, messages, role):
    """Ask at the end of the conversation. The empty thinking block is closed here, so the beginning stays identical."""
    t = time.monotonic()
    ids, _ = tokens(port, alias, messages + [dict(role=role, content=INSTRUCTION)], "</think>")
    r = http(port, "/completion", dict(prompt=ids, n_predict=1, temperature=0, seed=271828, cache_prompt=True, logit_bias=BIAS, stream=False))
    s = time.monotonic() - t; assert r["content"] in m.IDS, r["content"]
    return dict(route=r["content"], seconds=round(s, 4), cache_n=r["timings"]["cache_n"], prompt_n=r["timings"]["prompt_n"])
def apart(port, alias, question):
    """The earlier separate request: only the last message, thinking off."""
    p = m.request(alias, question, "D")
    for k in ("logprobs", "top_logprobs", "post_sampling_probs"): p.pop(k)
    p.update(cache_prompt=True, logit_bias=BIAS, chat_template_kwargs={"enable_thinking": False})
    p["messages"][0]["content"] = f"Today is {DAY}. " + m.ISOLATED
    t = time.monotonic(); r = http(port, "/v1/chat/completions", p); s = time.monotonic() - t
    c = r["choices"][0]["message"]["content"]; assert c in m.IDS, c
    return dict(route=c, seconds=round(s, 4), cache_n=r["timings"]["cache_n"], prompt_n=r["timings"]["prompt_n"])
