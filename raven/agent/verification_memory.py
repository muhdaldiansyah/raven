"""Turn-local rejection evidence and conservative reuse for declared verifier inputs."""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, replace
import hashlib
from pathlib import Path

from .registry import ToolResult
from .verification_diagnostics import next_action
from .verification_result import CheckReport
from .workspace import FileChange, Fingerprint, Workspace

MAX_REJECTIONS = 8
STOP_ATTEMPT = 4
STABLE_FAILURES = frozenset({"TypeError", "NameError", "UnboundLocalError", "IndexError", "ImportError",
                             "ModuleNotFoundError", "SyntaxError", "AssertionError", "ZeroDivisionError",
                             "shape_mismatch"})


@dataclass(frozen=True)
class CandidateKey:
    workspace: tuple[int, int]
    path: str
    source: Fingerprint | None
    candidate: str
    config: Fingerprint | None

    @classmethod
    def make(cls, workspace: Workspace, change: FileChange, config: Fingerprint | None) -> CandidateKey:
        return cls(workspace.identity, Path(change.path).as_posix(), change.expected,
                   hashlib.sha256(change.source).hexdigest(), config)


@dataclass
class Rejection:
    baseline: CheckReport
    evidence: ToolResult
    kind: str
    inputs: str | None
    reusable: bool
    attempts: int = 1

    def feedback(self, *, cached: bool = False) -> ToolResult:
        output = self.evidence.output
        code = self.evidence.code
        error = self.evidence.error
        if self.attempts > 1:
            code = "REPEATED_REJECTED_CANDIDATE"
            source = "Prior evidence reused." if cached else "Fresh verification confirmed the same rejection."
            error = f"{code}: {source}"
            output = (f"{code}. Source unchanged.\n"
                      f"History: same candidate rejected {self.attempts} times under the observed conditions. {source}\n"
                      f"{output}")
        return replace(self.evidence, code=code, error=error, output=output, rejection_attempts=self.attempts,
                       guidance=next_action(self.kind, "REGRESSED", self.attempts))


class RejectionMemory:
    def __init__(self) -> None:
        self.entries: OrderedDict[CandidateKey, Rejection] = OrderedDict()

    def find(self, key: CandidateKey, inputs: str | None) -> Rejection | None:
        prior = self.entries.get(key)
        if prior and prior.reusable and inputs is not None and prior.inputs == inputs:
            self.entries.move_to_end(key)
            prior.attempts += 1
            return prior
        return None

    def remember(self, key: CandidateKey, rejection: Rejection) -> ToolResult:
        prior = self.entries.get(key)
        if (prior and prior.inputs == rejection.inputs and prior.baseline == rejection.baseline
                and prior.evidence.output == rejection.evidence.output):
            rejection.attempts = prior.attempts + 1
        self.entries[key] = rejection
        self.entries.move_to_end(key)
        if len(self.entries) > MAX_REJECTIONS:
            self.entries.popitem(last=False)
        return rejection.feedback()

    def clear(self) -> None:
        self.entries.clear()

    def contains(self, key: CandidateKey) -> bool:
        return key in self.entries
