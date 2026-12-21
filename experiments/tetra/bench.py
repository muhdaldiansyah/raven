import gzip
import json
from pathlib import Path

from judge import judge
from s0 import LAYERS, require, sha

PREFIX = "Complete the following Python function. Only output the function body, no explanation. No markdown.\n\n"


def jobs(stage):
    if stage in ("B", "expand"):
        path = Path("artifacts/he.gz")
        require(
            sha(path)
            == "b796127e635a67f93fb35c04f4cb03cf06f38c8072ee7cee8833d7bee06979ef",
            "dataset",
        )
        data = {
            int(d["task_id"].split("/")[1]): d for d in map(json.loads, gzip.open(path))
        }
        require(sorted(data) == list(range(164)), "IDs")
        for i in range(80 if stage == "B" else 83, 164, 7):
            yield str(i), "HumanEval", PREFIX + data[i]["prompt"], data[i], 512
    else:
        from cases import cases

        yield from cases(stage)


def variants(stage, index):
    modes = ["native", "trained", "random"]
    if stage != "D":
        for j in range(3):
            mode = modes[(index + j) % 3]
            yield mode, mode, 0.07, LAYERS
    else:
        for a in (0.0, 0.035, 0.07, 0.14):
            yield str(a), "trained", a, LAYERS
        for name, sel in [
            ("early", LAYERS[:8]),
            ("middle", LAYERS[8:16]),
            ("late", LAYERS[16:]),
            *[(str(i), [i]) for i in (14, 18, 24)],
        ]:
            yield name, "trained", 0.07, sel


def evaluate(lab, stage):
    with (lab.out / "results.jsonl").open("x") as f:
        for ix, (tid, category, prompt, answer, limit) in enumerate(jobs(stage)):
            hashes = set()
            for tag, mode, alpha, layers in variants(stage, ix):
                r = lab.infer(prompt, mode, limit, alpha, layers)
                hashes.add(r["input_sha"])
                require(len(hashes) == 1, "prompt mismatch")
                if isinstance(answer, dict):
                    status, repaired = judge(answer, r["completion"])
                else:
                    from cases import score

                    status = repaired = score(r["completion"], answer)
                r.update(
                    id=tid, category=category, tag=tag, status=status, repaired=repaired
                )
                print(json.dumps(r), file=f, flush=True)
                print(
                    tid,
                    tag,
                    status,
                    repaired,
                    r["tokens"],
                    round(r["total_s"], 2),
                    r["thermal"],
                    flush=True,
                )
