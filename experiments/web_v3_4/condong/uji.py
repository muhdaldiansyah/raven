"""How strongly does Ora lean, with Raven's current wording and with a corrected one? Raven is only read.
Frozen before any of these decisions. One try each. Lean = log(P(SEARCH)/P(LOCAL)); decision = lean > cut-off.
Wordings: lama = Raven's system text today; baru = the two sentences that say Ora is offline now say a web search is available.
Tests per wording: awal (120 old questions, first message), lanjut (same 120 after two unrelated exchanges), ikut (24 follow-ups).
Before each decision the conversation is prepared in the slot, as Raven does while idle.
Cut-off: chosen on one half of the 120 (even or odd position), most correct over awal+lanjut, then fewest missed, then closest to 0;
applied to the other half; both directions, so every question is judged with a cut-off it did not help to choose.
MAIN RESULT: baru with that cut-off. Pass: awal >=115/120 and <=3 missed, lanjut >=115/120 and <=3 missed, ikut >=22/24 (cut-off chosen on all 120).
Reported next to it, not used to pass: baru at 0, lama with cut-off, lama at 0."""
from dasar import *
import os
from raven.engine.server import _managed_server_locked
from raven.models.registry import ADVANCED_MODEL, ModelSettings
from raven.paths import workspace_lock
OUT, STAT = HERE2 / "hasil.jsonl", HERE2 / "status.json"
CASES = json.loads((ROOT / "experiments/web_v3_3/cases.json").read_text()); FOLLOW = json.loads((HERE / "lanjutan.json").read_text())
KEY = {f"V3{n}-{int(k):03d}": v for n, d in ((1, "web_v3"), (2, "web_v3_2")) for k, v in json.loads((ROOT / f"experiments/{d}/oracle.json").read_text()).items()}
H = [("Halo, bantu saya bikin daftar belanja sarapan untuk empat orang.", "Boleh. Untuk empat orang: 8 butir telur, 1 roti tawar, 400 gram buah, 1 liter susu, dan mentega secukupnya."),
     ("Kalau tamunya tambah dua orang?", "Naikkan sekitar setengahnya: 12 butir telur, 2 roti tawar kecil, 600 gram buah, dan 1,5 liter susu.")]
PLAN = []
for w in ("baru", "lama"):
    for arm, hist in (("awal", []), ("lanjut", H)): PLAN += [(w, f"{w}-{arm}", i, c["id"], hist, c["question"], KEY[c["id"]]) for i, c in enumerate(CASES, 1)]
    PLAN += [(w, f"{w}-ikut", i, f["id"], f["history"], f["question"], f["expected"]) for i, f in enumerate(FOLLOW, 1)]
def status(state, **more):
    tmp = STAT.with_suffix(".tmp"); tmp.write_text(json.dumps(dict(state=state, **more), ensure_ascii=False)); os.replace(tmp, STAT)
if __name__ == "__main__":
    assert len(PLAN) == 528
    done = {(r["arm"], r["id"]) for r in map(json.loads, open(OUT))} if OUT.exists() else set()
    status("loading")
    with workspace_lock() as lock, _managed_server_locked(lock, settings=ModelSettings(ADVANCED_MODEL, reasoning="on"), quiet=True) as srv:
        port, alias, child, _ = srv.connection; print("siap", flush=True)
        for w, arm, i, cid, hist, q, exp in PLAN:
            if (arm, cid) in done: continue
            for n in range(31):
                if level() == 1: break
                status("waiting", arm=arm)
                if n == 30: status("stopped", arm=arm); sys.exit("tekanan memori tidak turun, berhenti")
                time.sleep(1)
            use(w); answer(port, alias, talk(hist, "")); status("running", arm=arm, i=i, q=q)
            row = dict(arm=arm, id=cid, q=q, expected=exp, **lean(port, alias, talk(hist, q)))
            with OUT.open("a") as f: f.write(json.dumps(row, ensure_ascii=False) + "\n")
    status("done"); print("selesai", flush=True)
