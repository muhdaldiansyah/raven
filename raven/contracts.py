"""Validate public contracts and execute their deterministic parts."""

from itertools import combinations
import json
import math
import operator
import re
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


_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
_SCALARS = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "null": type(None)}


def identifier(value, label: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise invalid(f"{label} must be a short ASCII identifier")
    return value


def ordered_ids(value: list[str], label: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not 1 <= len(value) <= 48:
        raise invalid(f"{label} must contain 1 to 48 ordered identifiers")
    ids = tuple(identifier(item, label) for item in value)
    if len(set(ids)) != len(ids):
        raise invalid(f"{label} contains a duplicate")
    return ids


def schema_contract(value: dict) -> dict:
    """Accept a bounded, closed-object subset of JSON Schema."""
    frozen = decode(text(encode(value), "JSON Schema", 4096))
    if not isinstance(frozen, dict) or frozen.get("type") != "object":
        raise invalid("The root JSON Schema type must be object")

    def check(node, depth):
        if depth > 5 or not isinstance(node, dict) or not isinstance(node.get("type"), str):
            raise invalid("Unsupported JSON Schema depth or type")
        kind = node["type"]
        if kind == "object":
            fields(node, {"type", "properties", "required", "additionalProperties"})
            props, required = node["properties"], node["required"]
            if (node["additionalProperties"] is not False or not isinstance(props, dict)
                    or not isinstance(required, list) or any(not isinstance(key, str) for key in required)
                    or len(set(required)) != len(required) or not set(required) <= props.keys()):
                raise invalid("Object schemas need closed properties and unique declared required keys")
            for name, sub in props.items():
                text(name, "Property name", 128)
                check(sub, depth + 1)
        elif kind == "array":
            fields(node, {"type", "items"})
            check(node["items"], depth + 1)
        elif kind in _SCALARS:
            fields(node, {"type"})
        else:
            raise invalid("Unsupported JSON Schema type")

    check(frozen, 0)
    return frozen


def matches_schema(value, schema: dict) -> bool:
    kind = schema["type"]
    if kind == "object":
        props = schema["properties"]
        return (isinstance(value, dict) and set(schema["required"]) <= value.keys() <= props.keys()
                and all(matches_schema(item, props[key]) for key, item in value.items()))
    if kind == "array":
        return isinstance(value, list) and all(matches_schema(item, schema["items"]) for item in value)
    if kind == "number":
        return type(value) in (int, float)
    return type(value) is _SCALARS[kind]


def record_lines(content: str, remaining: tuple[str, ...], *, truncated: bool) -> list[dict]:
    """Admit only complete, correctly ordered records from one provider reply."""
    lines = content.split("\n")
    tail = lines.pop()
    accepted = [decode(line) for line in lines]
    if tail:
        try:
            accepted.append(decode(tail))
        except RavenError:
            if not truncated or len(accepted) >= len(remaining):
                raise
    check_records(accepted, remaining)
    return accepted


def check_records(records, order: tuple[str, ...], *, complete: bool = False) -> None:
    if (not isinstance(records, list) or len(records) > len(order)
            or (complete and len(records) != len(order))):
        raise invalid("The reply has an invalid record count")
    for expected, record in zip(order, records):
        fields(record, {"id", "text"})
        if record["id"] != expected:
            raise invalid("A record was duplicated, missing, or out of order")
        text(record["text"], "Record text", 2048)


def select_record(records: list[dict], sources: list[str], ordering: str) -> dict:
    """Select a current record under a caller-declared source and version policy."""
    priority = {name: index for index, name in enumerate(ordered_ids(sources, "Source priority"))}
    if ordering not in ("highest", "lowest"):
        raise invalid("Version ordering must be highest or lowest")
    if not isinstance(records, list) or not 1 <= len(records) <= 128:
        raise invalid("Supply 1 to 128 records")
    seen = set()
    eligible = []
    for record in records:
        fields(record, {"id", "source", "version", "superseded", "value"})
        key = identifier(record["id"], "Record ID")
        source = identifier(record["source"], "Source")
        version = integer(record["version"], "Record version", 0, 2**63 - 1)
        if key in seen or type(record["superseded"]) is not bool:
            raise invalid("Records need unique IDs and a Boolean superseded mark")
        seen.add(key)
        text(encode(record["value"]), "Record value", 4096)
        if not record["superseded"] and source in priority:
            eligible.append(((priority[source], -version if ordering == "highest" else version), record))
    if not eligible:
        raise RavenError("uncertain", "No current record satisfies the source policy")
    best = min(rank for rank, _ in eligible)
    winners = [record for rank, record in eligible if rank == best]
    if len(winners) != 1:
        raise RavenError("uncertain", "The declared policy leaves multiple authoritative records")
    return winners[0]


_OPERATORS = {"ge": operator.ge, "gt": operator.gt, "le": operator.le,
              "lt": operator.lt, "eq": operator.eq, "ne": operator.ne}


def _amounts(values, label):
    if not isinstance(values, list) or len(values) > 64:
        raise invalid(f"{label} must be a list of at most 64 integers")
    return [integer(value, label, 0, 10**18) for value in values]


def calculate(plan: dict) -> dict:
    """Compute a balance test or a bounded capacity-constrained selection."""
    fields(plan, {"kind"}, {"credits", "debits", "threshold", "operator", "items", "capacity", "limit", "tie"})
    if plan["kind"] == "balance":
        fields(plan, {"kind", "credits", "debits", "threshold", "operator"})
        net = sum(_amounts(plan["credits"], "Credits")) - sum(_amounts(plan["debits"], "Debits"))
        threshold = integer(plan["threshold"], "Threshold", -(10**20), 10**20)
        relation = plan["operator"]
        if not isinstance(relation, str) or relation not in _OPERATORS:
            raise invalid("Supply an explicit comparison operator")
        return {"net": net, "matches": _OPERATORS[relation](net, threshold)}
    if plan["kind"] != "subset":
        raise invalid("Calculation kind must be balance or subset")
    fields(plan, {"kind", "items", "capacity", "limit", "tie"})
    items = plan["items"]
    if not isinstance(items, list) or len(items) > 14 or plan["tie"] not in ("fewer", "more"):
        raise invalid("Subset requires at most 14 items and an explicit cardinality tie-break")
    entries = []
    for item in items:
        fields(item, {"id", "weight", "score"})
        entries.append((identifier(item["id"], "Item ID"), integer(item["weight"], "Weight", 1, 10**18),
                        integer(item["score"], "Score", 0, 10**18)))
    if len({item[0] for item in entries}) != len(entries):
        raise invalid("Item IDs must be unique")
    capacity = integer(plan["capacity"], "Capacity", 0, 10**18)
    limit = integer(plan["limit"], "Item limit", 0, len(entries))
    candidates = (
        (-sum(item[2] for item in group), count if plan["tie"] == "fewer" else -count,
         tuple(sorted(item[0] for item in group)))
        for count in range(limit + 1)
        for group in combinations(entries, count)
        if sum(item[1] for item in group) <= capacity
    )
    score, _, chosen = min(candidates)
    return {"ids": list(chosen), "score": -score}
