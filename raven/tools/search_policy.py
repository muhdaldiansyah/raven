"""Which DDGS endpoints a query uses and how their outcomes combine (no I/O of its own)."""
import re

# A request for news coverage, not merely a time-sensitive fact ("harga emas hari ini" is not news).
_NEWS_RE = re.compile(
    r"(?i)\b(berita|news|headlines?|breaking|warta|liputan|kabar\s+(?:terbaru|terkini|hari\s+ini|dunia))\b"
)
_MONTHS = (
    "jan(?:uari|uary)?|feb(?:ruari|ruary)?|mar(?:et|ch)?|apr(?:il)?|mei|may|jun[ei]?|jul[iy]?|"
    "ag(?:u)?st(?:us)?|aug(?:ust)?|sep(?:tember)?|okt(?:ober)?|oct(?:ober)?|nov(?:ember)?|des(?:ember)?|dec(?:ember)?"
)
# Full calendar dates the model tends to append; they make news queries miss.
_DATE_RE = re.compile(
    rf"(?i)\b(?:\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}\s+(?:{_MONTHS})\s+\d{{4}}|(?:{_MONTHS})\s+\d{{1,2}},?\s+\d{{4}})\b"
)
NEWS_TIMELIMIT = "w"  # ddgs news: last week, newest first after sorting
# How a failed attempt is reported when no endpoint returned results: the most actionable first.
_FAILURE_ORDER = ("rate_limited", "timeout", "provider_error", "no_results")


def is_news_query(query: str) -> bool:
    return bool(_NEWS_RE.search(query))


def news_query(query: str) -> str:
    """The query without full calendar dates; the news endpoint is already limited to recent items."""
    cleaned = " ".join(_DATE_RE.sub(" ", query).split())
    return cleaned or query


def classify(error: BaseException, ratelimit: type, timeout: type) -> str:
    if isinstance(error, ratelimit):
        return "rate_limited"
    if isinstance(error, timeout):
        return "timeout"
    msg = str(error).lower()
    if "no results found" in msg:
        return "no_results"
    if "timed out" in msg or "timeout" in msg:
        return "timeout"
    if "ratelimit" in msg or "429" in msg:
        return "rate_limited"
    return "provider_error"


def _attempt(call, ratelimit: type, timeout: type) -> tuple[str, list]:
    try:
        rows = [r for r in (call() or []) if isinstance(r, dict)]
    except Exception as error:  # the provider's own failures, classified; never fatal
        return classify(error, ratelimit, timeout), []
    return ("ok", rows) if rows else ("no_results", [])


def _iso_day(value: object) -> str:
    day = str(value or "")[:10]
    return day if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) else ""


def _news_rows(rows: list) -> list[dict]:
    rows = sorted(rows, key=lambda r: _iso_day(r.get("date")), reverse=True)  # newest first; undated last
    return [{"title": r.get("title", ""), "href": r.get("url") or r.get("href") or "",
             "body": r.get("body") or "", "date": _iso_day(r.get("date")),
             "publisher": r.get("source") or ""} for r in rows]


_RETRYABLE = ("no_results", "provider_error")  # DDGS's auto backend often answers an identical query differently


def search(client, query: str, *, region: str, safesearch: str, max_results: int, backend: str,
           ratelimit: type, timeout: type, time_left=lambda: float("inf"), http_timeout: float = 0.0) -> dict[str, object]:
    """One attempt, repeated once while time remains when the provider returned nothing usable."""
    doc = _search_once(client, query, region=region, safesearch=safesearch, max_results=max_results,
                       backend=backend, ratelimit=ratelimit, timeout=timeout, time_left=time_left,
                       http_timeout=http_timeout)
    if doc["status"] in _RETRYABLE and time_left() >= http_timeout + 0.5:
        again = _search_once(client, query, region=region, safesearch=safesearch, max_results=max_results,
                             backend=backend, ratelimit=ratelimit, timeout=timeout, time_left=time_left,
                             http_timeout=http_timeout)
        if again["status"] == "ok":
            return {**again, "retried": True}
    return doc


def _search_once(client, query: str, *, region: str, safesearch: str, max_results: int, backend: str,
                 ratelimit: type, timeout: type, time_left, http_timeout: float) -> dict[str, object]:
    """Web search first; for a news request whose web search found nothing usable, the news endpoint."""
    status, rows = _attempt(lambda: client.text(query, region=region, safesearch=safesearch,
                                                max_results=max_results, backend=backend), ratelimit, timeout)
    if status == "ok":
        slim = [{"title": r.get("title", ""), "href": r.get("href") or r.get("url") or "",
                 "body": r.get("body") or r.get("snippet") or ""} for r in rows[: max_results * 2]]
        return {"status": "ok", "results": slim, "endpoint": "text"}
    if status == "timeout" or not is_news_query(query) or time_left() < http_timeout + 0.5:
        return {"status": status, "results": [], "endpoint": "text"}
    news_status, news = _attempt(lambda: client.news(news_query(query), region=region, safesearch=safesearch,
                                                     timelimit=NEWS_TIMELIMIT, max_results=max_results),
                                 ratelimit, timeout)
    if news_status == "ok":
        return {"status": "ok", "results": _news_rows(news)[: max_results * 2], "endpoint": "news",
                "primary_status": status}
    worst = min((status, news_status), key=_FAILURE_ORDER.index)
    return {"status": worst, "results": [], "endpoint": "news", "primary_status": status}
