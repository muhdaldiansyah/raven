"""Iteration 002 candidate. Pure search planning and bounded logical invocations.

Provider callback must enforce its own hard deadline in an isolated worker.
No automatic production adoption. Date hints are not eligibility proofs.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import time
from typing import Callable
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

FILTERS = {"any": None, "today": "d", "day": "d", "week": "w", "month": "m", "year": "y"}

@dataclass(frozen=True)
class Request:
    query: str
    mode: str = "web"
    freshness: str = "any"
    region: str = "us-en"

    def __post_init__(self):
        if not isinstance(self.query, str) or not self.query.strip() or len(self.query) > 300:
            raise ValueError("invalid query")
        if any(ord(c) < 32 or ord(c) == 127 for c in self.query):
            raise ValueError("control character")
        if self.mode not in ("web", "news") or self.freshness not in FILTERS:
            raise ValueError("invalid mode/freshness")
        if not isinstance(self.region, str) or not self.region:
            raise ValueError("invalid region")

@dataclass(frozen=True)
class Attempt:
    request: Request
    backend: str
    mode: str
    timelimit: str | None

@dataclass(frozen=True)
class Hit:
    url: str
    title: str
    snippet: str
    provider_date: str | None = None

@dataclass(frozen=True)
class Result:
    status: str
    hits: tuple[Hit, ...] = ()

@dataclass
class Budget:
    remaining: int = 4

def window(freshness: str, now: datetime, tz: str):
    if now.tzinfo is None or freshness not in FILTERS:
        raise ValueError("invalid clock/window")
    end = now.astimezone(timezone.utc)
    if freshness == "any":
        return None, end
    if freshness == "today":
        start = now.astimezone(ZoneInfo(tz)).replace(hour=0, minute=0, second=0, microsecond=0)
        return start.astimezone(timezone.utc), end
    days = {"day": 1, "week": 7, "month": 30, "year": 365}
    return end - timedelta(days=days[freshness]), end

def normalize(rows) -> tuple[Hit, ...]:
    hits, seen = [], set()
    for row in rows[:10]:
        if not isinstance(row, dict):
            continue
        url = row.get("href") or row.get("url")
        if not isinstance(url, str) or len(url) > 2048 or any(ord(c) <= 32 for c in url):
            continue
        try:
            parsed = urlsplit(url)
            if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
                continue
            key = parsed._replace(fragment="").geturl()
        except ValueError:
            continue
        title, snippet = row.get("title"), row.get("body") or row.get("snippet")
        if key in seen or not isinstance(title, str) or not isinstance(snippet, str) or not snippet.strip():
            continue
        seen.add(key)
        date = row.get("date")
        hits.append(Hit(key, title[:160], snippet[:500], date[:100] if isinstance(date, str) else None))
        if len(hits) == 5:
            break
    return tuple(hits)

def execute(request: Request, provider: Callable, budget: Budget, *,
            authorize: Callable[[str], bool], deadline: float,
            primary="auto", fallback: str | None = None,
            fallback_mode: str | None = None, use_filter=True):
    """Return result and actual attempted plans. No rewrite of the user query."""
    if fallback_mode not in (None, "web", "news"):
        raise ValueError("invalid fallback mode")
    if not authorize(request.query):
        return Result("privacy_blocked"), ()
    hint = FILTERS[request.freshness] if use_filter else None
    plans = [Attempt(request, primary, request.mode, hint)]
    if fallback is not None or fallback_mode is not None:
        second = Attempt(request, fallback or primary, fallback_mode or request.mode, hint)
        if second != plans[0]:
            plans.append(second)
    attempted = []
    result = Result("budget_exhausted")
    for plan in plans:
        if budget.remaining <= 0 or time.monotonic() >= deadline:
            break
        if not authorize(plan.request.query):
            return Result("privacy_blocked"), tuple(attempted)
        budget.remaining -= 1
        attempted.append(plan)
        result = provider(plan, deadline)
        if result.hits or result.status not in ("no_results", "unknown_failure", "timeout", "provider_error"):
            break
    return result, tuple(attempted)

def ddgs_provider(plan: Attempt, deadline: float) -> Result:
    """Worker-side adapter. Direct invocation does NOT guarantee hard cancellation."""
    import ddgs
    from ddgs import DDGS
    from ddgs.exceptions import DDGSException, RatelimitException, TimeoutException
    if getattr(ddgs, "__version__", None) != "9.16.1":
        return Result("provider_error")
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return Result("timeout")
    try:
        with DDGS(timeout=min(5, remaining), verify=True) as client:
            fn = client.news if plan.mode == "news" else client.text
            kwargs = dict(region=plan.request.region, safesearch="moderate",
                          max_results=5, backend=plan.backend)
            if plan.timelimit is not None:
                kwargs["timelimit"] = plan.timelimit
            rows = list(fn(plan.request.query, **kwargs))
    except RatelimitException:
        return Result("rate_limited")
    except TimeoutException:
        return Result("timeout")
    except DDGSException:
        return Result("unknown_failure")
    except Exception:
        return Result("provider_error")
    hits = normalize(rows)
    return Result("ok" if hits else "no_results", hits)
