from dasar import *
from raven.engine.server import _managed_server_locked
from raven.models.registry import ADVANCED_MODEL, ModelSettings
from raven.paths import workspace_lock
sys.path.insert(0, str(Path(__file__).parent.parent / "ujung")); from soal import L
with workspace_lock() as lock, _managed_server_locked(lock, settings=ModelSettings(ADVANCED_MODEL, reasoning="on"), quiet=True) as srv:
    port, alias, child, _ = srv.connection
    for w in ("lama", "baru"):
        use(w); same = ok = 0
        for i, h, q, e in L[:16]:
            wait_memory(); answer(port, alias, talk(h, "")); x = lean(port, alias, talk(h, q))
            if w == "lama":
                answer(port, alias, talk(h, "")); same += at_end(port, alias, talk(h, q), "system")["route"] == ("SEARCH" if x["lean"] > 0 else "LOCAL")
            ok += (x["lean"] > 0) == (e == "SEARCH"); print(w, i, e, x, flush=True)
        if w == "lama" and same < 15: sys.exit(f"skala tidak cocok dengan cara lama: {same}/16")
        print(w, "benar", ok, "/ 16", f"| sama dengan cara lama {same}/16" if w == "lama" else "", flush=True)
