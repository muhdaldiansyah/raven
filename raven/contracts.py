"""Shared input validation and classified errors."""

import json
import math
from typing import Any


class RavenError(Exception):
    """A classified error suitable for a terminal outcome."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code


def invalid(detail: str) -> RavenError:
    return RavenError("invalid", detail)


def _unique(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("Duplicate JSON key")
        value[key] = item
    return value


def _finite(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Non-finite JSON number")
    return number


def decode(value: str | bytes) -> Any:
    try:
        return json.loads(value, object_pairs_hook=_unique, parse_float=_finite, parse_constant=_finite)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise invalid("Expected strict JSON with unique keys and finite numbers") from error


def encode(value: Any) -> str:
    try:
        result = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True)
        result.encode("utf-8")
        return result
    except (ValueError, TypeError, UnicodeError, RecursionError) as error:
        raise invalid("Expected encodable UTF-8 JSON") from error


def fields(value, required: set[str], optional: set[str] | frozenset[str] = frozenset()) -> dict:
    if not isinstance(value, dict) or not required <= value.keys() <= required | optional:
        raise invalid("Expected an object with these required fields: " + ", ".join(sorted(required)))
    return value


def text(value, label: str, limit: int, *, empty: bool = False) -> str:
    if not isinstance(value, str) or (not value and not empty) or "\0" in value:
        raise invalid(f"{label} must be UTF-8 text")
    try:
        if len(value.encode("utf-8")) <= limit:
            return value
    except UnicodeError:
        raise invalid(f"{label} must be UTF-8 text") from None
    raise invalid(f"{label} exceeds {limit} bytes")


def integer(value, label, minimum: int, maximum: int) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise invalid(f"{label} must be an integer from {minimum} to {maximum}")
    return value
