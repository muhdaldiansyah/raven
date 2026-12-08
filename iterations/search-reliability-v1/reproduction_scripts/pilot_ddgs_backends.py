"""Model-free DDGS backend pilot (Phase B feasibility)."""
import sys
sys.path.insert(0, ".raven/search-9.16.1")
import time, json
from ddgs import DDGS

def run(query, backend, mode="text", region="us-en", timelimit=None):
    t0=time.time()
    try:
        with DDGS(timeout=5, verify=True) as c:
            fn=c.news if mode=="news" else c.text
            kw=dict(region=region, safesearch="moderate", max_results=5, backend=backend)
            if timelimit: kw["timelimit"]=timelimit
            rows=fn(query, **kw)
            print(json.dumps({"query":query,"backend":backend,"mode":mode,"rows":len(rows),"latency":round(time.time()-t0,2),"ok":True}))
            return True
    except Exception as e:
        print(json.dumps({"query":query,"backend":backend,"mode":mode,"error":f"{type(e).__name__}: {e}","latency":round(time.time()-t0,2),"ok":False}))
        return False

if __name__ == "__main__":
    queries = ["llama.cpp official releases", "harga emas Antam hari ini", "Indonesia latest news"]
    for q in queries:
        for b in ["auto","yahoo","brave","duckduckgo","wikipedia","mojeek","startpage"]:
            run(q, backend=b, mode="text" if "news" not in q else "news")
    # timelimit ablation
    for tl in ["d","w","m",None]:
        run("llama.cpp releases", backend="auto", mode="text", timelimit=tl)
