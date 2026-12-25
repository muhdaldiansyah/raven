import json, statistics as st, math
from pathlib import Path


def rows():
    items = {}
    for j in map(json.loads, open("EXPERIMENTS.jsonl")):
        name = j["id"]
        if "start" in j:
            vm = [s for s in map(json.loads, open("raw/" + name + ".vm")) if "rss" in s]
            if not vm:
                continue
            start = j["start"]

            def peak(k):
                return max(s[k] for s in vm)

            items[name] = dict(
                id=name,
                verify=j["verification"],
                rss=peak("rss") / 1e9,
                phys=peak("footprint") / 1e9,
                wired=(max(s["pages"]["Pages wired down"] for s in vm) - start["pages"]["Pages wired down"])
                * 16384
                / 1e9,
                swap=peak("swap") - start["swap"],
                pageins=peak("pageins"),
                io=peak("disk_read") / 1e9,
                thermal=peak("thermal"),
            )
        if "load" in j:
            items[name].update(load=j["load"])
        if "events" not in j:
            continue
        t = j["timing"]
        ev = j["events"]
        times = [x[0] for x in ev]
        gaps = sorted(1000 * (b - a) for a, b in zip(times, times[1:])) or [0]
        yield dict(
            **items[name],
            case=j["case"],
            ttft=times[0],
            end=j["elapsed"],
            p50=st.median(gaps),
            p95=gaps[math.ceil(len(gaps) * 0.95) - 1],
            **t,
        )


if __name__ == "__main__":
    r = list(rows())
    Path("reports/metrics.json").write_text(json.dumps(r, indent=1))
    for j in r:
        print(
            j["id"],
            j["case"],
            *(
                round(j[k], 3)
                for k in ("ttft", "predicted_per_second", "rss", "phys", "wired", "swap", "io", "thermal")
            ),
            j.get("draft_n"),
            j.get("draft_n_accepted"),
        )
