"""Conversation budgets shared by admission, compaction and history."""

DEFAULT_MAX_TOKENS = 2048
MAX_OUTPUT = 4096
SUMMARY_LIMIT = 2048
CONTEXT_MARGIN = 256
PREPARE_RESERVE = 256  # Room for the next message during background prefill.


def output_limit(port, requested):
    from raven.engine.reasoning import ACTIVE
    if requested is not None:
        return requested
    return MAX_OUTPUT if port in ACTIVE else DEFAULT_MAX_TOKENS
