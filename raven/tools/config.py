"""Pinned search dependency and bounded search policy."""
from pathlib import Path

_SEARCH_VERSION = "9.16.1"
_SEARCH_DIR = Path(".raven") / f"search-{_SEARCH_VERSION}"
_SEARCH_BACKEND = "auto"
# ddgs 9.16.1 splits region into (country, lang) for wikipedia/startpage/mojeek;
# "wt-wt" causes wt.wikipedia.org DNS failures, whereas ddgs's default "us-en" resolves cleanly.
_SEARCH_REGION = "us-en"
_SEARCH_SAFESEARCH = "moderate"
_SEARCH_MAX_QUERY_CHARS = 300
_SEARCH_MAX_RESULTS = 5
_SEARCH_MAX_TITLE_CHARS = 160
_SEARCH_MAX_DOMAIN_CHARS = 120
_SEARCH_MAX_SNIPPET_CHARS = 500
_SEARCH_MAX_URL_CHARS = 2048
_SEARCH_MAX_EVIDENCE_BYTES = 6_144  # Conservative <= 2,048 tokens budget
_SEARCH_HTTP_TIMEOUT = 5
_SEARCH_DEADLINE_SECONDS = 10.0
_SEARCH_NEWS_DEADLINE_SECONDS = 16.0  # room for the news fallback after an empty web search
_SEARCH_OUTPUT_BYTES = 131_072
