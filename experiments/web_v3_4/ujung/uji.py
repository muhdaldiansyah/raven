"""Routing question at the end of the live conversation, against a separate request. Raven is only read.
Frozen before any held-out question was run. Wording: practice winner "2 ada pencarian", role system. One try each.
awal     120 old questions as the first message            pass: >=115 correct, <=3 missed searches
lanjut   the same 120 after two unrelated exchanges        pass: >=115 correct, <=3 missed searches
ikut     24 follow-ups with their history (end)            pass: >=22 correct and more than pisah
pisah    the same 24, separate request, last message only
waktu    8 growing turns x 3 ways: tanpa, ujung, pisah. Extra = decision + start of reply - start of reply in tanpa
         pass: mean extra of ujung <=2.0 s and below pisah, start of reply within 0.3 s of tanpa
isi      first 48 reply tokens after ujung equal tanpa in turns 2, 5, 8    pass: 3/3"""
import sys; from pathlib import Path; sys.path.insert(0, str(Path(__file__).parent))
import lib; from lib import *
from percakapan import TURNS
from raven.engine.server import _managed_server_locked
from raven.models.registry import ADVANCED_MODEL, ModelSettings
from raven.paths import workspace_lock
lib.INSTRUCTION = "Do not answer the last user message yet. A web search tool is available for it, even though you run offline. " + m.ISOLATED
OUT = HERE / "hasil.jsonl"
CASES = json.loads((ROOT / "experiments/web_v3_3/cases.json").read_text()); FOLLOW = json.loads((HERE / "lanjutan.json").read_text())
KEY = {f"V3{n}-{int(k):03d}": v for n, d in ((1, "web_v3"), (2, "web_v3_2")) for k, v in json.loads((ROOT / f"experiments/{d}/oracle.json").read_text()).items()}
H = [("Halo, bantu saya bikin daftar belanja sarapan untuk empat orang.", "Boleh. Untuk empat orang: 8 butir telur, 1 roti tawar, 400 gram buah, 1 liter susu, dan mentega secukupnya."),
     ("Kalau tamunya tambah dua orang?", "Naikkan sekitar setengahnya: 12 butir telur, 2 roti tawar kecil, 600 gram buah, dan 1,5 liter susu.")]
done = {(r["arm"], r["id"]) for r in map(json.loads, open(OUT))} if OUT.exists() else set()
def save(arm, i, **row):
    with OUT.open("a") as f: f.write(json.dumps(dict(arm=arm, id=i, **row), ensure_ascii=False) + "\n")
assert all(c["id"] in KEY for c in CASES) and len(CASES) == 120
if __name__ == "__main__":
    with workspace_lock() as lock, _managed_server_locked(lock, settings=ModelSettings(ADVANCED_MODEL, reasoning="on"), quiet=True) as srv:
        port, alias, child, _ = srv.connection; print("siap", flush=True)
        answer(port, alias, talk([], ""))
        for t in range(8):
            hist, q = TURNS[:t], TURNS[t][0]; ways = ["tanpa", "ujung", "pisah"]; ways = ways[t % 3:] + ways[:t % 3]
            for way in ways:
                if (way, f"t{t}") in done: continue
                wait_memory(); answer(port, alias, talk(hist, "")); d = None      # Raven prepares this while idle
                if way == "ujung": d = at_end(port, alias, talk(hist, q), "system")
                if way == "pisah": d = apart(port, alias, q)
                save(way, f"t{t}", decision=d, reply=answer(port, alias, talk(hist, q)))
        print("waktu selesai", flush=True)
        for t in (1, 4, 7):
            if ("isi", f"t{t}") in done: continue
            texts = []
            for way in ("tanpa", "ujung"):
                wait_memory(); msgs = talk(TURNS[:t], TURNS[t][0]); answer(port, alias, talk(TURNS[:t], ""))
                if way == "ujung": at_end(port, alias, msgs, "system")
                r = http(port, "/v1/chat/completions", dict(model=alias, messages=msgs, max_tokens=48, temperature=0, seed=271828, cache_prompt=True, stream=False, chat_template_kwargs=THINK))["choices"][0]["message"]
                texts.append((r.get("reasoning_content") or "") + "|" + (r.get("content") or ""))
            save("isi", f"t{t}", same=texts[0] == texts[1], texts=texts)
        for f in FOLLOW:
            for arm in ("ikut", "pisah24"):
                if (arm, f["id"]) in done: continue
                wait_memory(); r = at_end(port, alias, talk(f["history"], f["question"]), "system") if arm == "ikut" else apart(port, alias, f["question"])
                save(arm, f["id"], expected=f["expected"], **r)
        print("lanjutan selesai", flush=True)
        for arm, hist in (("awal", []), ("lanjut", H)):
            for c in CASES:
                if (arm, c["id"]) in done: continue
                wait_memory(); save(arm, c["id"], expected=KEY[c["id"]], **at_end(port, alias, talk(hist, c["question"]), "system"))
            print(arm, "selesai", flush=True)
