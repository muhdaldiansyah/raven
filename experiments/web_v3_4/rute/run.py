"""Does keeping the fixed routing instruction in the slot change decisions or time? Raven is only read.
Frozen before inference: 120 questions of web_v3_3, same messages (date 2026-12-24), one try each.
off = cache_prompt false, on = cache_prompt true, chat = on with an unrelated chat request before each decision (12 questions).
Success: on equals off and the historical B route on 120/120, and mean seconds drop by at least 30%."""
import datetime, hashlib, json, subprocess, sys, time
from pathlib import Path
sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]; sys.path.insert(0, str(ROOT))
from experiments.web_v3_1 import mechanisms as m
from raven.engine.server import _managed_server_locked
from raven.models.registry import ADVANCED_MODEL, ModelSettings
from raven.paths import workspace_lock
from raven.engine.context import template_tokens
OUT = Path(__file__).with_name("rows.jsonl")
class Fixed(datetime.date):
    @classmethod
    def today(cls): return cls(2026, 12, 24)
m.date = Fixed
CASES = json.loads((ROOT/"experiments/web_v3_3/cases.json").read_text())
old = {r["id"]: r for r in map(json.loads, open(ROOT/"experiments/web_v3_3/results/B.jsonl"))}
done = {(r["arm"], r["id"]) for r in map(json.loads, open(OUT))} if OUT.exists() else set()
level = lambda: int(subprocess.check_output(["sysctl", "-n", "kern.memorystatus_vm_pressure_level"]))
swap = lambda: subprocess.check_output(["sysctl", "-n", "vm.swapusage"], text=True).split("used = ")[1].split()[0]
m_digest = lambda ts: hashlib.sha256(json.dumps(ts).encode()).hexdigest()
def payload(alias, q, cache):
    p = m.request(alias, q, "D")
    for k in ("logprobs", "top_logprobs", "post_sampling_probs"): p.pop(k)
    p.update(cache_prompt=cache, logit_bias=[[i, 100] for i in m.IDS.values()])
    return p
def decide(port, alias, arm, i, q, save=True):
    for _ in range(30):
        if level() == 1: break
        time.sleep(1)
    else: sys.exit("tekanan memori tidak turun, berhenti")
    p = payload(alias, q, arm != "off"); t = time.monotonic(); r = m.complete(port, p); s = time.monotonic() - t
    msg = r["choices"][0]["message"]; assert not msg.get("reasoning_content") and msg["content"] in m.IDS, msg
    row = dict(arm=arm, id=i, route=msg["content"], seconds=round(s, 4), cache_n=r["timings"]["cache_n"], prompt_n=r["timings"]["prompt_n"], prompt_ms=r["timings"]["prompt_ms"])
    if save:
        with OUT.open("a") as f: f.write(json.dumps(row) + "\n")
    return row
def chat(port, alias, n):
    m.complete(port, dict(model=alias, max_tokens=8, temperature=0, cache_prompt=True, stream=False,
        messages=[dict(role="system", content="You are Raven, a helpful local assistant."), dict(role="user", content=f"Sebutkan satu warna. Nomor {n}.")]))
with workspace_lock() as lock, _managed_server_locked(lock, settings=ModelSettings(ADVANCED_MODEL, reasoning="off"), quiet=True) as srv:
    port, alias, child, _ = srv.connection; print("siap, swap", swap(), flush=True)
    for c in CASES:
        h = hashlib.sha256(json.dumps(payload(alias, c["question"], False)["messages"], sort_keys=True).encode()).hexdigest()
        assert h == c["messages_sha256"], c["id"]
        ts = template_tokens(port, payload(alias, c["question"], False), deadline=time.monotonic() + 10, cancel_event=None)
        assert m_digest(ts) == old[c["id"]]["tokens_sha256"], "teks berbeda dari eksperimen lama " + c["id"]
    print("120 soal: pesan dan token sama dengan eksperimen lama", flush=True)
    for n, q in enumerate(("Tulis huruf pertama dari kata rumput.", "Berapa harga beras hari ini?", "Hitung 7 kali 6.")):
        print("coba", decide(port, alias, "on", f"x{n}", q, save=False), flush=True)
    if sys.argv[1:] == ["coba"]: sys.exit()
    for b in range(0, 120, 10):
        for arm in (("off", "on"), ("on", "off"))[b // 10 % 2]:
            for c in CASES[b:b + 10]:
                if (arm, c["id"]) not in done: decide(port, alias, arm, c["id"], c["question"])
    for n, c in enumerate(CASES[::10]):
        if ("chat", c["id"]) not in done: chat(port, alias, n); decide(port, alias, "chat", c["id"], c["question"])
    print("selesai, swap", swap())
