"""Render rows with matched metric boundaries and explicit evidence level."""

from pathlib import Path
import json

s = json.loads(Path("reports/sessions.json").read_text())
r = json.loads(Path("reports/metrics.json").read_text())
quality = {"20/base": "9/12", "20/m1": "9/12", "16/m1": "8/12"}
if "qd" in s:
    q = Path("reports/quality.txt").read_text().splitlines()
    quality["20/combo"] = str(sum(v.startswith("qd ") and " True " in v for v in q)) + "/12"
header = "Configuration|Runtime|Model|Quantization|Context|CPU/Metal|MTP|Expert Cache|PLE Cache|Cold TTFT|Warm TTFT|Prefill tok/s|Decode tok/s|Sustained tok/s|Peak RSS|Physical Footprint|Wired Delta|Swap Delta|Quality|Thermal|Verdict"
print("|" + header + "|")
print("|" + "---|" * len(header.split("|")))
for k, lp in [
    ("cpu", None),
    ("b", None),
    ("a1", "la+lf"),
    ("a2", "la+lf"),
    ("mt1", "lb+le"),
    ("mt2", None),
    ("mt3", None),
    ("mt4", None),
    ("s16", None),
    ("s16m", "lc+ld"),
    ("kv", None),
    ("comb", "lg+lh"),
    ("adapt", None),
    ("cache", None),
    ("latest", None),
    ("nm", None),
    ("df", None),
    ("u1", None),
    ("u2", None),
    ("u3", None),
    ("u4", None),
]:
    if k not in s:
        continue
    x = s[k]
    _, cpu, mode, *rest = x["spec"].split(":")
    runtime = "b13710" if mode in ("latest", "newmtp", "df") else "b13368"
    placement = cpu + "/" + str(40 - int(cpu))
    if k == "cpu":
        placement = "CPU only"
    mtp = {"newmtp": "1", "combo": "1", "adapt": "≤3", "df": "DFlash2"}.get(
        mode, mode[1:] if mode.startswith("m") else "0"
    )
    pp = next(z["prompt_per_second"] for z in r if z["id"] == k and z["case"] == "01")
    q = quality.get(cpu + "/" + mode, "—")
    burst = x["warm"]["client"]
    sustained = s[lp]["client"] if lp in s else None
    verdict = "KEEP" if k in ("a1", "a2") else "EXCLUDE" if x["mismatch"] else "TEST"
    vals = [
        k,
        runtime,
        "Ora",
        "2.6" + (" KV8" if mode in ("kv", "combo") else ""),
        "4096",
        placement,
        mtp,
        "512 MiB" if mode == "cache" else "off",
        "lazy",
        x["first_ttft"],
        x["second_ttft"],
        pp,
        burst,
        sustained,
        x["rss"],
        x["phys"],
        x["wired"],
        x["swap_peak_delta_MiB"],
        q,
        x["thermal"][1],
        verdict,
    ]
    assert len(vals) == len(header.split("|"))
    print(
        "|"
        + "|".join("—" if i is None else f"{i:.2f}" if isinstance(i, float) else str(i) for i in vals)
        + "|"
    )
