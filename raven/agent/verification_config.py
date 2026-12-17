"""Load one optional, untrusted workspace verification declaration."""
from __future__ import annotations

from dataclasses import dataclass, field
from fnmatch import fnmatchcase
import math
from pathlib import Path

from .registry import strict_parse_arguments
from .shell import MAX_SHELL_TIMEOUT
from .verification_result import MAX_CHECKS, Measurement
from .workspace import Fingerprint, Workspace

CONFIG_FILE = ".raven-verify.json"


@dataclass(frozen=True)
class VerificationConfig:
    command: str = ""
    paths: tuple[str, ...] = ()
    timeout_seconds: int = 15
    output_bytes: int = 4096
    report: str = "exit"
    acceptance: str = "observe"
    measurements: dict[str, Measurement] = field(default_factory=dict)
    allowed_imports: frozenset[str] | None = None
    cache_inputs: tuple[str, ...] | None = None

    def matches(self, path: str) -> bool:
        relative = Path(path).as_posix()
        return bool(self.command and any(fnmatchcase(relative, pattern) for pattern in self.paths))


def load_config(workspace: Workspace) -> tuple[VerificationConfig, Fingerprint | None]:
    path = workspace.resolve_path(CONFIG_FILE, allow_missing=True, for_write=True)
    if not path.exists():
        return VerificationConfig(), None
    raw, metadata = workspace._read_bytes_safe(path, 8192)
    data = strict_parse_arguments(raw.decode("utf-8"))
    if set(data) - {"command", "paths", "timeout_seconds", "output_bytes", "report", "acceptance",
                    "measurements", "allowed_imports", "cache_inputs"}:
        raise ValueError("Unknown verification setting.")
    command = data.get("command", "")
    paths = data.get("paths", [])
    timeout = data.get("timeout_seconds", 15)
    output_bytes = data.get("output_bytes", 4096)
    report = data.get("report", "exit")
    acceptance = data.get("acceptance", "observe")
    allowed = data.get("allowed_imports")
    if (not isinstance(command, str) or len(command) > 1024 or any(ord(char) < 32 for char in command)
            or ("command" in data and not command.strip())):
        raise ValueError("Expected a nonempty single-line verification command of at most 1024 characters.")
    if (not isinstance(paths, list) or len(paths) > 32 or bool(command) != bool(paths)
            or not all(isinstance(item, str) and 0 < len(item) <= 128
                       and all(ord(char) >= 32 for char in item)
                       and not item.startswith("/") and ".." not in Path(item).parts for item in paths)):
        raise ValueError("Provide 1–32 relative path globs for a verification command.")
    if type(timeout) is not int or not 1 <= timeout <= MAX_SHELL_TIMEOUT:
        raise ValueError(f"Verification timeout must be between 1 and {MAX_SHELL_TIMEOUT} seconds.")
    if type(output_bytes) is not int or not 1024 <= output_bytes <= 16384:
        raise ValueError("Verification output limit must be between 1024 and 16384 bytes.")
    if report not in ("exit", "json") or acceptance not in ("observe", "reject_regressions"):
        raise ValueError("Unknown verification report format or acceptance policy.")
    inputs = data.get("cache_inputs")
    if "cache_inputs" in data and (
        acceptance != "reject_regressions" or report != "json" or not command
        or not isinstance(inputs, list) or len(inputs) > 16
        or not all(isinstance(item, str) and 0 < len(item) <= 256 and item.isprintable()
                   and not Path(item).is_absolute() and ".." not in Path(item).parts for item in inputs)
    ):
        raise ValueError("cache_inputs requires staged JSON verification and up to 16 relative file paths.")
    if (allowed is not None and (not isinstance(allowed, list) or len(allowed) > 128
                                 or not all(isinstance(item, str) and item.isidentifier() for item in allowed))):
        raise ValueError("allowed_imports must contain top-level Python package names.")
    measurements = data.get("measurements", {})
    if (not isinstance(measurements, dict) or len(measurements) > MAX_CHECKS
            or (measurements and (not command or report != "json"))):
        raise ValueError("Measurements require a verification command with a JSON report.")
    rules = {}
    for key, spec in measurements.items():
        if (not 1 <= len(key) <= 64 or not key.isascii() or not key.isprintable()
                or not isinstance(spec, dict) or set(spec) - {"direction", "tolerance"}
                or spec.get("direction") not in ("increase", "decrease")):
            raise ValueError("Each measurement requires a name and an increase or decrease direction.")
        tolerance = spec.get("tolerance", 0.0)
        if type(tolerance) not in (float, int) or not math.isfinite(tolerance) or tolerance < 0:
            raise ValueError("Measurement tolerance must be finite and nonnegative.")
        rules[key] = Measurement(spec["direction"], tolerance)
    config = VerificationConfig(command, tuple(paths), timeout, output_bytes, report, acceptance, rules,
                                frozenset(allowed) if allowed is not None else None,
                                tuple(inputs) if inputs is not None else None)
    return config, workspace._make_fingerprint(raw, metadata)
