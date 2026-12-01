"""Plain chat on the command line and explicit JSON requests for contracts."""

import argparse
from contextlib import nullcontext
from pathlib import Path
import sys

from .contracts import RavenError, calculate, decode, encode, fields, invalid, select_record
from .files import Artifact, Scope
from .model import DEFAULT_ENDPOINT, DEFAULT_MODEL, LocalModel
from .runtime import Limits, outcome, recall, run
from .state import Journal

_INPUT_BYTES = 65_536


def _scope(value) -> Scope:
    value = fields(value, {"root"}, {"read", "write"})
    paths = value.get("read", [])
    if not isinstance(paths, list):
        raise invalid("Read grants must be a list of explicit paths")
    write = Artifact(**fields(value["write"], {"path", "exact"})) if "write" in value else None
    return Scope(value["root"], tuple(paths), write)


def _ask(request, endpoint: str, name: str, cache: bool) -> dict:
    request = fields(request, {"op", "prompt"}, {"schema", "record_ids", "exact", "files", "session", "limits"})
    options = {key: request[key] for key in ("schema", "record_ids", "exact") if key in request}
    if any(value is None for value in options.values()):
        raise invalid("Supply a concrete response contract")
    if "files" in request:
        options["scope"] = _scope(request["files"])
    if "limits" in request:
        options["limits"] = Limits(**fields(request["limits"], set(), set(Limits.__dataclass_fields__)))
    session = fields(request["session"], {"directory", "request_id"}) if "session" in request else None
    if session is not None and "files" in request:
        raise RavenError("unsupported", "Checkpointed requests are tool-free")
    model = LocalModel(endpoint, name)
    with Journal(session["directory"]) if session else nullcontext() as journal:
        return run(model, request["prompt"], cache=cache, journal=journal,
                   request_id=session["request_id"] if session else None, **options)


def execute(request, endpoint: str, name: str, cache: bool) -> dict:
    if not isinstance(request, dict):
        raise invalid("Expected a JSON request object")
    op = request.get("op")
    if op == "ask":
        return _ask(request, endpoint, name, cache)
    if op == "calculate":
        fields(request, {"op", "plan"})
        return outcome("verified", calculate(request["plan"]), checks=("caller_bound_operands",))
    if op == "select":
        fields(request, {"op", "records", "sources", "ordering"})
        record = select_record(request["records"], request["sources"], request["ordering"])
        return outcome("verified", record, checks=("caller_source_policy",))
    if op == "correct":
        fields(request, {"op", "directory", "key", "value", "previous"})
        with Journal(request["directory"]) as journal:
            record = journal.correct(request["key"], request["value"], request["previous"])
        return outcome("verified", record, checks=("fact_revision",))
    if op == "recall":
        fields(request, {"op", "directory", "request_id", "keys"})
        with Journal(request["directory"]) as journal:
            return recall(journal, request["request_id"], request["keys"])
    if op == "ack":
        fields(request, {"op", "directory", "request_id", "delivery"})
        with Journal(request["directory"]) as journal:
            journal.ack(request["request_id"], request["delivery"])
        return outcome("verified", True, checks=("delivery_acknowledgement",))
    raise invalid("Unknown op. Use ask, calculate, select, correct, recall or ack.")


def _input(filename: str):
    try:
        if filename == "-":
            raw = sys.stdin.buffer.read(_INPUT_BYTES + 1)
        else:
            with Path(filename).open("rb") as stream:
                raw = stream.read(_INPUT_BYTES + 1)
    except OSError as error:
        raise RavenError("io", "The specified request could not be read") from error
    if len(raw) > _INPUT_BYTES:
        raise invalid("The JSON request exceeds 65,536 bytes")
    return decode(raw)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="raven", description="A bounded local AI harness")
    parser.add_argument("prompt", nargs="?")
    parser.add_argument("--request", metavar="FILE", help="explicit JSON request, or - for stdin")
    parser.add_argument("--endpoint", default=DEFAULT_ENDPOINT)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--cache", action="store_true", help="reuse a compatible prefix within this request")
    args = parser.parse_args(argv)
    if (args.prompt is None) == (args.request is None):
        parser.error("supply either a prompt or --request")
    try:
        if args.request is None:
            result = run(LocalModel(args.endpoint, args.model), args.prompt, cache=args.cache)
        else:
            result = execute(_input(args.request), args.endpoint, args.model, args.cache)
    except RavenError as error:
        result = outcome(error.code, detail=str(error))
    except KeyboardInterrupt:
        result = outcome("cancelled", detail="Execution was interrupted")
    success = result["status"] in ("answered", "structured", "verified", "duplicate")
    if args.request is not None:
        print(encode(result))
    elif success:
        sys.stdout.write(result["output"])
        if not result["output"].endswith("\n"):
            sys.stdout.write("\n")
    else:
        print(f"{result['status']} - {result.get('detail', 'request failed')}", file=sys.stderr)
    return 0 if success else 130 if result["status"] == "cancelled" else 1


if __name__ == "__main__":
    raise SystemExit(main())
