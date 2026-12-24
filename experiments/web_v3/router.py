"""Experimental model-only decision. No network permission is granted here."""
from datetime import date

from raven.chat.context_projection import normal_payload

BASE = ("Answer the user's question accurately and concisely in Indonesian. "
        "Follow the requested format. Give just the result unless explanation is requested. "
        "If you don't know, say so.")
ROUTE = ("Decide whether you need external evidence before answering. "
         "Use SEARCH if your own knowledge and the given information are insufficient, "
         "if freshness matters or the user requires verification against a source. "
         "Use LOCAL when you can reliably answer without outside information. "
         "Do not search private data. Output exactly SEARCH alone, or LOCAL on the first "
         "line followed by your answer on the next line. ")


def prompt(alias, question, autonomous):
    system = f"Today is {date.today().isoformat()}. " + (ROUTE if autonomous else "") + BASE
    return normal_payload(alias, system, question, 132 if autonomous else 128, cache_prompt=False)


def parse(text):
    if text.strip() == "SEARCH":
        return "SEARCH", ""
    label, sep, answer = text.strip().partition("\n")
    if label.strip() == "LOCAL" and sep and answer.strip():
        return "LOCAL", answer.strip()
    return "INVALID", ""
