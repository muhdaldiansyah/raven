"""Four isolated routing treatments. Only the loopback chat server is used."""
import json
import math
from datetime import date
from http.client import HTTPConnection
from time import monotonic
from experiments.web_v3 import router
from raven.chat.context_projection import normal_payload
from raven.engine.stream import _stream_completion
from raven.engine.context import _context_post

LABELS = ("LOCAL", "SEARCH")
GRAMMAR = 'root ::= "LOCAL" | "SEARCH"'
ISOLATED = (router.ROUTE.split("Output exactly")[0] +
            "Output exactly LOCAL or SEARCH. Do not answer the question.")
TOP = 248320


def request(alias, q, arm):
    if arm == "A":
        return router.prompt(alias, q, True)
    p = normal_payload(alias, f"Today is {date.today().isoformat()}. " + ISOLATED, q, 8,
                       cache_prompt=False)
    if arm == "C":
        p["grammar"] = GRAMMAR
    elif arm == "D":
        p.pop("stream_options")
        p.update(max_tokens=1, stream=False, logprobs=True, top_logprobs=TOP,
                 post_sampling_probs=False)
    return p


def post(port, path, body):
    return _context_post(port, path, body, deadline=monotonic()+10, cancel_event=None,
                         response_bytes=4_000_000)


def complete(port, payload):
    conn = HTTPConnection("127.0.0.1", port, timeout=180)
    try:
        conn.request("POST","/v1/chat/completions",json.dumps(payload,ensure_ascii=False).encode(),
                     {"Content-Type":"application/json"})
        with conn.getresponse() as response:
            raw = response.read(60_000_001)
            if response.status != 200 or len(raw)>60_000_000:
                raise ValueError((response.status,raw[:240]))
            return json.loads(raw)
    finally:
        conn.close()


def token_check(port, alias, q):
    payloads = [request(alias, q, a) for a in "BCD"]
    assert all(p["messages"]==payloads[0]["messages"] for p in payloads)
    renders = [post(port,"/apply-template",p)["prompt"] for p in payloads]
    assert len(set(renders))==1
    prompt = renders[0]
    def tokens(text,special):
        return post(port,"/tokenize",dict(content=text,add_special=special,parse_special=special))["tokens"]
    base = tokens(prompt,True)
    check = {}
    for prefix in (""," ","\n"):
        for label in LABELS:
            t = prefix + label
            combined = tokens(prompt+t,True)
            check[t] = dict(alone=tokens(t,False),boundary=combined[:len(base)]==base,
                            suffix=combined[len(base):],last=combined[-4:])
    return dict(template=prompt,prompt_tokens=len(base),tail=base[-6:],variants=check)


IDS = {"LOCAL":37787, "SEARCH":42106}


def classify(arm, text, finish):
    if finish != "stop":
        return "INVALID"
    if arm == "A":
        return router.parse(text)[0]
    return text.strip() if text.strip() in LABELS else "INVALID"


def score(raw):
    item = raw["choices"][0]["logprobs"]["content"][0]
    dist = item["top_logprobs"]
    if len(dist)!=TOP or len({t["id"] for t in dist})!=TOP:
        raise ValueError("incomplete vocabulary")
    z = math.fsum(math.exp(t["logprob"]) for t in dist)
    if abs(z-1)>0.005:
        raise ValueError("invalid reported distribution")
    lp = {}
    ranks = {}
    for rank, t in enumerate(dist,1):
        label = t["token"]
        if t["id"] in IDS.values():
            if IDS.get(label)!=t["id"] or not math.isfinite(t["logprob"]) or label in lp:
                raise ValueError("invalid candidate score")
            lp[label] = t["logprob"]
            ranks[label] = rank
    if set(lp) != set(LABELS):
        raise ValueError(f"missing candidate in {len(dist)} entries: {lp}")
    reported = lp
    lp = {k:v-math.log(z) for k,v in reported.items()}
    margin = lp["SEARCH"]-lp["LOCAL"]
    norm = max(lp.values())
    weights = {k:math.exp(v-norm) for k,v in lp.items()}
    return dict(reported_logp=reported,mass=z,logp=lp,rank=ranks,margin=margin,relative={k:w/sum(weights.values()) for k,w in weights.items()},
                route="SEARCH" if margin>0 else "LOCAL" if margin<0 else "INVALID",
                top_id=dist[0]["id"],returned=len(dist),p={k:math.exp(v) for k,v in lp.items()})


def measure(row, port, alias, child, payload):
    start = monotonic()
    buf = []
    def receive(chunk):
        elapsed = monotonic()-start
        row.setdefault("ttft",elapsed)
        buf.append(chunk)
        if "".join(buf).strip().partition("\n")[0].strip() in LABELS:
            row.setdefault("prefix",elapsed)
    if row["arm"] == "D":
        raw = complete(port,payload)
        usage = raw["usage"]
        row.update(input=usage["prompt_tokens"],output=usage["completion_tokens"],
                   cached=usage.get("prompt_tokens_details",{}).get("cached_tokens"))
        row.update(score(raw))
    else:
        r = _stream_completion(port,alias,payload,child_poll=child.poll,on_text=receive,timeout_seconds=600)
        row.update(text=r.text,finish=r.finish,input=r.input_tokens,output=r.output_tokens,
                   decode_tps=r.decode_tps,predicted_ms=r.predicted_ms,
                   route=classify(row["arm"],r.text,r.finish))
    row["seconds"] = monotonic()-start
