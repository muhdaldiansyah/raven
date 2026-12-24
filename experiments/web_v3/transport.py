"""One isolated Raven MCP request with HTTP metadata for backoff."""
import http.client
import json
from pathlib import Path
import runpy
import sys

if __name__ == "__main__":
    source = Path(__file__).resolve().parents[2] / "raven/chat/web_sources.py"
    client = runpy.run_path(str(source))
    meta = {}

    class ObservedHTTPS(http.client.HTTPSConnection):
        def request(self, method, url, *args, **kwargs):
            if (self.host, self.port, method, url) != ("mcp.parallel.ai", 443, "POST", "/mcp"):
                raise ValueError("unexpected destination")
            return super().request(method, url, *args, **kwargs)

        def getresponse(self):
            response = super().getresponse()
            meta.update(status=response.status, retry_after=response.getheader("Retry-After"))
            return response

    from types import SimpleNamespace
    client["_get"].__globals__["http"] = SimpleNamespace(client=SimpleNamespace(HTTPSConnection=ObservedHTTPS))
    try:
        result = client["_get"](json.loads(sys.stdin.buffer.read(8192)))
    except (OSError, http.client.HTTPException, ValueError, TypeError, LookupError, AttributeError, RecursionError) as exc:
        result = {"error": type(exc).__name__}
    print(json.dumps(dict(meta=meta, result=result)))
