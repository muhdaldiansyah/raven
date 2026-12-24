"""Offline checks of the finished archive, independent of inference."""
import hashlib
import json
import math
import unittest
from collections import Counter
from .analyze import (ARMS, HERE, OLD, OUT, arms, cases, dev, ids, oracle,
                      lines, members, meta, pair, pairs, prob, read, rows, sessions)
from experiments.web_v3_1 import mechanisms as m


class HoldoutTests(unittest.TestCase):
    def test_freeze(self):
        for folder in [HERE,OLD]:
            for line in (folder/"freeze.sha256").read_text().splitlines():
                h,path=line.split()
                self.assertEqual(hashlib.sha256((folder/path).read_bytes()).hexdigest(),h)
        self.assertEqual(sessions[0]["freeze"],hashlib.sha256((HERE/"freeze.sha256").read_bytes()).hexdigest())
        self.assertEqual(len(sessions),5)

    def test_panel(self):
        from benchmarks.web20_live import QUESTIONS
        self.assertEqual(len(set(cases.values())),80)
        self.assertFalse(set(cases.values()) & (set(QUESTIONS)|{r["question"] for r in read(OLD.parent/"web_v3/cases.json")}))
        self.assertEqual(ids,set(range(1,81)))
        self.assertEqual(ids,set(oracle))
        self.assertEqual(ids,set(meta))
        self.assertEqual(ids,{int(k) for k in read(HERE/"rationale.json")})
        self.assertEqual(Counter(oracle.values()),{"LOCAL":40,"SEARCH":40})
        self.assertEqual(set(read(HERE/"review.json")["search"]),{i for i in ids if oracle[i]=="SEARCH"})
        self.assertEqual(len(pairs),25)
        for g in pairs.values():
            self.assertEqual(len(g),2)
            self.assertEqual({oracle[i] for i in g},{"LOCAL","SEARCH"})
            self.assertGreaterEqual(max(g)-min(g),7)
        for k,n in zip(["Terkini","Resmi","Stabil","Nalar","Input","Ambigu","Informal","Campuran"],[10,10,0,0,0,8,6,6]):
            group=[i for i in ids if meta[i]["category"]==k]
            self.assertEqual(len(group),10)
            self.assertEqual(sum(oracle[i]=="SEARCH" for i in group),n)

    def test_schedule(self):
        self.assertEqual([(r["id"],r["arm"]) for r in lines(OUT/"started.jsonl")],
                         [(i,a) for i in sorted(ids) for a in ("CD" if i%2 else "DC")])
        self.assertEqual(len(lines(OUT/"preflight.jsonl")),4)
        for a in ARMS:
            self.assertEqual(len(rows[a]),80)
            self.assertFalse(arms[a]["errors"])
            self.assertEqual(dev[a]["correct"],read(OLD/"metrics.json")["arms"][a]["correct"])

    def test_requests(self):
        cfg=read(HERE/"config.json")
        for a in ARMS:
            self.assertEqual(cfg["payloads"][a],read(OLD/"config.json")["payloads"][a])
        for i in ids:
            c,d=rows["C"][i],rows["D"][i]
            self.assertEqual(c["input"],d["input"])
            msgs=cfg["payloads"]["C"]["messages"]
            msgs[-1]["content"]=cases[i]
            digest=hashlib.sha256(json.dumps(msgs,sort_keys=True).encode()).hexdigest()
            for r in (c,d):
                self.assertEqual(digest,r['messages_sha256'])
                self.assertEqual(r["timings"]["cache_n"],0)
            self.assertEqual(c["route"],m.classify("C",c["text"],c["finish"]))
            self.assertEqual("".join(c["chunks"]),c["text"])
            self.assertEqual(d["output"],1)
            self.assertEqual(d["returned"],248320)
            self.assertGreater(d["body_bytes"],0)
            self.assertGreater(d["json_s"],0)

    def test_score(self):
        for r in rows["D"].values():
            self.assertEqual(max(r["reported_logp"],key=r["reported_logp"].get),r["route"])
            self.assertEqual(min(r["rank"],key=r["rank"].get),r["route"])
            self.assertAlmostEqual(r["margin"],math.log(r["p"]["SEARCH"]/r["p"]["LOCAL"]))
            self.assertAlmostEqual(r["candidate_mass"],sum(r["p"].values()))
            self.assertAlmostEqual(r["relative"]["SEARCH"],r["p"]["SEARCH"]/r["candidate_mass"])
            self.assertAlmostEqual(sum(r["relative"].values()),1)
        for g in ("relative","mass","by_rank"):
            self.assertEqual(sum(t['n'] for t in prob[g]),80)
            self.assertEqual(sum(t['correct'] for t in prob[g]),arms["D"]["correct"])

    def test_aggregation(self):
        for a in ARMS:
            r=rows[a]
            for k in ("LOCAL","SEARCH"):
                pred={i for i in ids if r[i]["route"]==k}
                expected={i for i in ids if oracle[i]==k}
                tp=len(pred&expected)
                self.assertAlmostEqual(arms[a]["classes"][k]["precision"],tp/len(pred))
                self.assertAlmostEqual(arms[a]["classes"][k]["recall"],tp/len(expected))
            self.assertEqual(sum(t["correct"] for t in arms[a]["categories"].values()),arms[a]["correct"])
            self.assertEqual(sum(len(arms[a]["contrast"][k]) for k in ("both","partial","neither")),25)
        self.assertEqual(sorted(i for k in ("both_correct","both_failed","C_only","D_only") for i in pair[k]),sorted(ids))
