"""Pieces for the lean test. Builds on the frozen helpers of ../ujung. Raven is only imported and read."""
import math, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent / "ujung"))
import lib; from lib import *
lib.INSTRUCTION = "Do not answer the last user message yet. A web search tool is available for it, even though you run offline. " + m.ISOLATED
HERE2 = Path(__file__).parent
OLD = lib.SYSTEM
SWAP = [("You run offline and cannot access or verify live external information. ", "You run on the user's computer. A web search is available when a request needs outside or current information. "),
        ("When a request requires current external facts, explain that you cannot verify them. ", "When a request requires current external facts, use the web search instead of your memory. ")]
NEW = OLD
for a, b in SWAP:
    assert NEW.count(a) == 1, a
    NEW = NEW.replace(a, b)
NEW_INSTRUCTION = lib.INSTRUCTION.replace(", even though you run offline", "")
WORDING = {"lama": (OLD, lib.INSTRUCTION), "baru": (NEW, NEW_INSTRUCTION)}
def use(name): lib.SYSTEM, lib.INSTRUCTION = WORDING[name]
def lean(port, alias, messages):
    """log(P(SEARCH) / P(LOCAL)) at the end of the conversation. Above 0 means it leans to searching."""
    t = time.monotonic()
    ids, _ = tokens(port, alias, messages + [dict(role="system", content=lib.INSTRUCTION)], "</think>")
    r = http(port, "/completion", dict(prompt=ids, n_predict=1, temperature=1.0, samplers=["temperature"], seed=271828, cache_prompt=True,
             logit_bias=BIAS, n_probs=2, post_sampling_probs=True, stream=False))
    s = time.monotonic() - t
    top = r["completion_probabilities"][0]["top_probs"]; p = {x["id"]: x["prob"] for x in top}
    assert set(p) == set(m.IDS.values()), top
    return dict(lean=round(math.log(max(p[m.IDS["SEARCH"]], 1e-30) / max(p[m.IDS["LOCAL"]], 1e-30)), 4), seconds=round(s, 4), cache_n=r["timings"]["cache_n"], prompt_n=r["timings"]["prompt_n"])
