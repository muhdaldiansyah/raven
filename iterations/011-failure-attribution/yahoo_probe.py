"""Capture Yahoo response variants (parsed vs zero-parsed) to identify the empty-result page. Bounded: <= 8 requests.

    python3 iterations/011-failure-attribution/yahoo_probe.py
"""
from pathlib import Path
import json, re, sys, time
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / ".raven" / "search-9.16.1"))
from ddgs.engines import ENGINES

engine = ENGINES["text"]["yahoo"](proxy=None, timeout=5, verify=True)
out, rows = HERE / "yahoo-samples", []
out.mkdir(exist_ok=True)
for i, query in enumerate(["Python json module documentation", "bilakah Wikipedia dilancarkan"] * 4):
    payload = engine.build_payload(query=query, region="us-en", safesearch="moderate", timelimit=None, page=1)
    resp = engine.http_client.request(engine.search_method, engine.search_url, params=payload)
    text = resp.text or ""
    parsed = len(engine.post_extract_results(engine.extract_results(text))) if resp.status_code == 200 else 0
    markers = {m: (m in text) for m in ("algo-sr", "compTitle", "No results", "We did not find", "consent", "captcha")}
    title = (re.search(r"<title>(.*?)</title>", text, re.S) or [None, ""])[1][:80]
    rows.append({"i": i, "query": query, "http": resp.status_code, "bytes": len(text), "parsed": parsed,
                 "title": title, "markers": markers})
    (out / f"{i}-{'ok' if parsed else 'empty'}.html").write_text(text, encoding="utf-8")
    print(rows[-1])
    time.sleep(1.5)
(HERE / "yahoo-probe.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
