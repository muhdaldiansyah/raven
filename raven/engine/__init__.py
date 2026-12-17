"""Local inference protocol shared by request fitting and transport."""
import json

CONTEXT_SIZE = 8192
DEFAULT_CONTEXT_SIZE = 32768


def encode_request(payload: dict) -> bytes:
    """Use identical bytes for transport limits, compaction digests and transmission."""
    return json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
