"""Choose the wording on practice questions only. Rule fixed beforehand: most correct, then fewest missed searches, then the earlier row."""
import sys; from pathlib import Path; sys.path.insert(0, str(Path(__file__).parent))
import lib; from lib import *
from soal import L
from raven.engine.server import _managed_server_locked
from raven.models.registry import ADVANCED_MODEL, ModelSettings
from raven.paths import workspace_lock
FIRST = "Do not answer the last user message yet. "
OPEN = "A web search tool is available for it, even though you run offline. "
W = {
 "1 lama": FIRST + m.ISOLATED,
 "2 ada pencarian": FIRST + OPEN + m.ISOLATED,
 "3 pilih langkah": FIRST + "First choose the next step. Raven can now run a web search for you, so being offline is not a reason to choose LOCAL. "
   "Output SEARCH if a reliable answer needs current facts, facts you are unsure of, or a check against a source. "
   "Output LOCAL if general knowledge and this conversation are enough, or the user only wants text written, changed, explained or calculated. Output exactly LOCAL or SEARCH.",
}
with workspace_lock() as lock, _managed_server_locked(lock, settings=ModelSettings(ADVANCED_MODEL, reasoning="on"), quiet=True) as srv:
    port, alias, child, _ = srv.connection
    for name, text in W.items():
        lib.INSTRUCTION = text
        for role in ("system", "user"):
            wait_memory(); t = time.monotonic()
            r = [(i, e, at_end(port, alias, talk(h, q), role)) for i, h, q, e in L]
            bad = [(i, x["route"]) for i, e, x in r if x["route"] != e]
            print(f"{name} | {role} | benar {len(L)-len(bad)}/{len(L)} | pencarian terlewat {sum(b[1]=='LOCAL' for b in bad)} | {time.monotonic()-t:.0f} dtk | {bad}", flush=True)
