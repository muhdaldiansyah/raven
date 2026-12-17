"""Interpret bounded check observations and compare explicitly defined measurements."""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from pathlib import Path
import re

from .registry import ToolResult, strict_parse_arguments
from .verification_diagnostics import Diagnostic, declared_failure, describe_failure, python_failure, safe_detail

_ID = re.compile(r"[a-zA-Z0-9_.:/ -]{1,64}")
MAX_CHECKS = 24
MAX_FEEDBACK_BYTES = 2800


@dataclass(frozen=True)
class Measurement:
    direction: str
    tolerance: float = 0.0


@dataclass(frozen=True)
class CheckReport:
    status: str
    checks: dict[str, str] = field(default_factory=dict)
    measurements: dict[str, float] = field(default_factory=dict)
    detail: str = ""
    failure: Diagnostic | None = None

    @property
    def comparable(self) -> bool:
        return self.status in {"PASS", "FAIL"}


def interpret(result: ToolResult, report_format: str, rules: dict[str, Measurement], *,
              root: Path | None = None, target: str = "") -> CheckReport:
    if result.code == "TIMEOUT":
        return CheckReport("TIMEOUT", detail=result.error)
    if result.exit_code is None or result.exit_code < 0 or result.exit_code in (126, 127):
        detail = result.stderr or result.error or "Command could not run."
        return CheckReport("ERROR", detail=detail)
    if report_format == "exit":
        failure = python_failure(result.stderr, root, target) if not result.ok else None
        detail = "" if result.ok else "\n".join(part for part in (result.stderr, result.stdout) if part)
        return CheckReport("PASS" if result.ok else "FAIL", detail="" if failure else detail or result.error,
                           failure=failure)

    try:
        stdout_truncated = result.truncated if result.stdout_truncated is None else result.stdout_truncated
        if stdout_truncated:
            raise ValueError("Structured output exceeded the configured limit.")
        data = strict_parse_arguments(result.stdout)
        checks = data.get("checks")
        values = data.get("measurements", {})
        detail = data.get("diagnostic", "")
        if (set(data) - {"checks", "measurements", "diagnostic", "failure"} or not isinstance(detail, str)
                or not isinstance(checks, dict) or not 1 <= len(checks) <= MAX_CHECKS
                or not all(_ID.fullmatch(key) and value in ("PASS", "FAIL") for key, value in checks.items())
                or not isinstance(values, dict) or set(values) - rules.keys()
                or not all(type(value) in (float, int) and math.isfinite(value) for value in values.values())):
            raise ValueError("Invalid check identifiers, statuses, or measurements.")
        status = "FAIL" if "FAIL" in checks.values() else "PASS"
        if result.exit_code not in (0, 1) or (result.exit_code == 0) != (status == "PASS"):
            raise ValueError("Exit status disagrees with the structured report (expected 0 for PASS or 1 for FAIL).")
        failure = None
        if status == "FAIL":
            failure = (declared_failure(data["failure"], checks, target) if "failure" in data else
                       python_failure(result.stderr, root, target))
        elif "failure" in data:
            raise ValueError("A passing report cannot contain a failure.")
    except (ValueError, OverflowError, RecursionError) as exc:
        return CheckReport("ERROR", detail=f"Invalid verification report: {exc}")
    return CheckReport(status, checks, values, detail or (result.stderr if status == "FAIL" and not failure else ""),
                       failure)


def compare(previous: CheckReport, current: CheckReport, rules: dict[str, Measurement]) -> str:
    if not previous.comparable or not current.comparable:
        return "UNKNOWN"
    trends = []
    if previous.status != current.status:
        trends.append("IMPROVED" if current.status == "PASS" else "REGRESSED")
    for key, old in previous.checks.items():
        new = current.checks.get(key)
        if old != new and new is not None:
            trends.append("IMPROVED" if new == "PASS" else "REGRESSED")
    if any(value == "FAIL" for key, value in current.checks.items() if key not in previous.checks):
        trends.append("REGRESSED")
    for key, rule in rules.items():
        if key not in previous.measurements or key not in current.measurements:
            continue
        delta = current.measurements[key] - previous.measurements[key]
        if abs(delta) > rule.tolerance:
            improved = (delta > 0) == (rule.direction == "increase")
            trends.append("IMPROVED" if improved else "REGRESSED")
    if "REGRESSED" in trends:
        return "REGRESSED"
    if (previous.checks.keys() != current.checks.keys()
            or previous.measurements.keys() != current.measurements.keys()):
        return "UNKNOWN"
    return "IMPROVED" if trends else "UNCHANGED"


def describe(previous: CheckReport, current: CheckReport, progress: str, *, source: bytes | None = None,
             rejected: bool = False) -> str:
    lines = [f"Verification: {current.status}. Progress: {progress}."]
    if current.failure:
        lines.append(describe_failure(current.failure, source, rejected=rejected))
    keys = previous.checks.keys() | current.checks.keys()
    # Lead with failures and lost checks. Include passing controls if the budget permits.
    ordered = sorted(keys, key=lambda key: (not (previous.checks.get(key) == "PASS"
                                                 and current.checks.get(key) == "FAIL"),
                                           current.checks.get(key) == "PASS", key))
    for key in ordered[:8]:
        lines.append(f"{key}: {previous.checks.get(key, 'unmeasured')} -> {current.checks.get(key, 'unmeasured')}")
    if len(ordered) > 8:
        lines.append(f"{len(ordered) - 8} more checks omitted.")
    measured = sorted(previous.measurements.keys() | current.measurements.keys())
    for key in measured[:8]:
        old, new = previous.measurements.get(key), current.measurements.get(key)
        lines.append(f"{key}: {_format_measure(old)} -> {_format_measure(new)}")
    if len(measured) > 8:
        lines.append(f"{len(measured) - 8} more measurements omitted.")
    if current.detail:
        lines.append(safe_detail(current.detail, 360))
    if current.status == "FAIL" and progress == "UNCHANGED":
        lines.append("The edit did not resolve the remaining failure.")
    return "\n".join(lines)


def _format_measure(value: float | None) -> str:
    return "unmeasured" if value is None else f"{value:.8g}"
