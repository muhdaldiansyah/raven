"""Compare verification around native writes and publish accepted candidates."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
import hashlib
from pathlib import Path
import tempfile
import threading
import time

from raven.telemetry import emit, now, tag
from .python_checks import PythonChecks, check_python
from .registry import (
    ActionClass, AuthorizationDecision, AuthorizationRequest, EffectLedger, EffectRecord,
    ToolResult, authorize_action, bound_tool_output,
)
from .shell import classify_command, command_identity, run_shell_command
from .verification_config import CONFIG_FILE, VerificationConfig, load_config
from .verification_diagnostics import next_action
from .verification_memory import STABLE_FAILURES, CandidateKey, Rejection, RejectionMemory
from .verification_result import MAX_FEEDBACK_BYTES, CheckReport, compare, describe, interpret
from .workspace import FileChange, Fingerprint, Workspace, WorkspaceError


class VerificationTurn:
    """Retain accepted observations outside compactable model tool messages."""

    def __init__(self, workspace: Workspace, ledger: EffectLedger, deadline: float,
                 authorizer: Callable[[AuthorizationRequest], AuthorizationDecision] | None,
                 cancel: threading.Event | None, *, no_imports: bool = False) -> None:
        self.no_imports = no_imports
        self.workspace = workspace
        self.ledger = ledger
        self.deadline = deadline
        self.authorizer = authorizer
        self.cancel = cancel
        self.config: VerificationConfig | None = None
        self.config_version: Fingerprint | None = None
        self.config_error = ""
        self.files: dict[str, tuple[PythonChecks, Fingerprint | None]] = {}
        self.project = CheckReport("NOT_RUN")
        self.rejected = False
        self.stopped_on_repetition = False
        self.command_effect = False
        self.rejections = RejectionMemory()

    def _check_cancel(self) -> None:
        if self.cancel is not None and self.cancel.is_set():
            raise KeyboardInterrupt

    def _authorize(self, config: VerificationConfig, path: str, staged: bool) -> bool:
        kind, _ = classify_command(config.command, self.workspace)
        if kind == ActionClass.READ_ONLY:
            kind = ActionClass.PROCESS_EXEC
        location = "temporary workspace containing only the target file" if staged else str(self.workspace.root)
        summary = f"Verify {path} with project command"
        request = AuthorizationRequest("verify_change", kind, {"command": config.command, "path": path},
                                       summary, str(self.workspace.root),
                                       f"$ {config.command}\n"
                                       f"{CONFIG_FILE}; baseline and candidate; cwd: {location}\n"
                                       f"Timeout per run: {config.timeout_seconds}s")
        decision = authorize_action(request, self.authorizer)
        self._check_cancel()
        if not decision.approved:
            detail, _ = bound_tool_output(decision.reason or "Authorization denied.", max_bytes=256)
            self.ledger.record(EffectRecord("verify_change", kind, summary, "denied", detail, path))
        return decision.approved

    def _run(self, config: VerificationConfig, workspace: Workspace, path: str) -> CheckReport:
        self._check_cancel()
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            return CheckReport("NOT_RUN", detail="Verification budget exhausted.")
        kind, _ = classify_command(config.command, workspace)
        if kind == ActionClass.READ_ONLY:
            kind = ActionClass.PROCESS_EXEC
        summary = f"Verify project for {path}"
        try:
            result = run_shell_command(workspace, config.command, cancel_event=self.cancel,
                                       timeout_seconds=min(config.timeout_seconds, remaining),
                                       output_bytes=config.output_bytes, diagnostic_tail=True)
        except KeyboardInterrupt:
            self.ledger.record(EffectRecord("verify_change", kind, summary, "uncertain",
                                            "Verification cancelled during process execution.", path))
            raise
        report = interpret(result, config.report, config.measurements, root=workspace.root,
                           target=Path(path).as_posix())
        status = "uncertain" if report.status == "TIMEOUT" else result.effect_status
        self.ledger.record(EffectRecord("verify_change", kind, summary, status, report.status,
                                        path, result.exit_code))
        return report

    def _observe(self, config: VerificationConfig, workspace: Workspace, path: str) -> CheckReport:
        try:
            before = workspace.fingerprint(path)
            result = self._run(config, workspace, path)
            if before != workspace.fingerprint(path):
                return CheckReport("ERROR", detail="The target changed while verification ran. Evidence is stale.")
            return result
        except (OSError, WorkspaceError) as exc:
            return CheckReport("ERROR", detail=f"Could not verify target freshness: {exc}")

    def _staged(self, config: VerificationConfig, path: str, source: bytes | None) -> CheckReport:
        try:
            with tempfile.TemporaryDirectory(prefix="raven-verify-") as root:
                target = Path(root) / path
                if source is not None:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(source)
                return self._observe(config, Workspace(root), path)
        except OSError as exc:
            return CheckReport("ERROR", detail=f"Could not stage verification: {exc}")

    def _reload_config(self) -> VerificationConfig:
        error = ""
        try:
            config, version = load_config(self.workspace)
        except (OSError, ValueError, OverflowError, RecursionError) as exc:
            config, version = VerificationConfig(), None
            error = f"{CONFIG_FILE}: {exc}"
        if self.config is not None and (self.config_version != version or self.config_error != error):
            self.rejections.clear()
            self.project = CheckReport("NOT_RUN", detail="The verification declaration changed.")
            if self.config.allowed_imports != config.allowed_imports or error:
                self.files = {path: (replace(checks, imports="NOT_RUN"), stamp)
                              for path, (checks, stamp) in self.files.items()}
        self.config, self.config_version, self.config_error = config, version, error
        return config

    def _rejection_inputs(self, config: VerificationConfig, key: CandidateKey) -> str | None:
        if config.cache_inputs is None or classify_command(config.command, self.workspace)[0] == ActionClass.DESTRUCTIVE:
            return None
        identity = command_identity(config.command)
        if identity is None:
            return None
        try:
            if self.workspace.fingerprint(CONFIG_FILE) != key.config:
                return None
            if self.workspace.fingerprint(key.path) != key.source:
                return None
            inputs = tuple((path, self.workspace.fingerprint(path)) for path in config.cache_inputs)
        except (OSError, WorkspaceError):
            return None
        if any(version is None for _, version in inputs):
            return None
        return hashlib.sha256(repr((identity, inputs)).encode()).hexdigest()

    def apply(self, change: FileChange, publish: Callable[[], ToolResult]) -> ToolResult:
        self._check_cancel()
        began = now()
        path = change.path
        emit("verification_started", "verifier", target=tag(path), existing=change.previous is not None,
             size=len(change.source), previous=tag(change.expected), private={"path": path})
        # An outside file approval never includes discovery or execution of sibling project settings.
        config = VerificationConfig() if Path(path).is_absolute() else self._reload_config()
        static = check_python(path, change.source, config.allowed_imports, no_imports=self.no_imports)
        emit("static_check", "verifier", syntax=static.syntax, names=static.names, imports=static.imports)
        if self.no_imports and static.imports != "PASS":
            self.rejected = True
            return ToolResult(False, "Source unchanged.", "Provide valid Python without imports.",
                              ActionClass.WORKSPACE_WRITE, effect_status="rejected", target_path=path,
                              code="IMPORT_RESTRICTION")
        reject = config.acceptance == "reject_regressions"
        old_static = None
        if reject and change.previous is not None:
            old_static = check_python(path, change.previous, config.allowed_imports)
        static_regression = reject and static.new_errors(old_static)
        matches = config.matches(path)
        approved = matches and not static_regression and self._authorize(config, path, reject)
        key = CandidateKey.make(self.workspace, change, self.config_version) if reject else None
        if (key is not None and matches and not approved and not static_regression
                and self.rejections.contains(key)):
            return ToolResult(False, "Source unchanged. Current verification requires approval for this candidate.",
                              "Verification authorization denied.", ActionClass.WORKSPACE_WRITE,
                              effect_status="denied", target_path=path, code="VERIFICATION_DENIED")
        inputs = self._rejection_inputs(config, key) if approved and key is not None else None
        if inputs is not None:
            prior = self.rejections.find(key, inputs)
            if prior is not None:
                self._check_cancel()
                self.rejected = True
                self.project = prior.baseline
                return prior.feedback(cached=True)
        baseline = CheckReport("NOT_RUN")
        current = CheckReport("ERROR", detail=self.config_error) if self.config_error else CheckReport(
            "NOT_RUN", detail="Project verification was not authorized." if matches and not approved
            and not static_regression else "",
        )
        if approved:
            if reject:
                baseline = self._staged(config, path, change.previous)
                if static.syntax != "FAIL":
                    current = self._staged(config, path, change.source)
            else:
                baseline = self._observe(config, self.workspace, path)
            if static.syntax == "FAIL":
                current = CheckReport("NOT_RUN", detail="Project verification skipped because of syntax errors.")

        progress = compare(baseline, current, config.measurements)
        rejected = static_regression or (reject and progress == "REGRESSED")
        self._check_cancel()
        if rejected:
            self.rejected = True
            try:
                fresh = change.expected == self.workspace.fingerprint(path)
            except (OSError, WorkspaceError):
                fresh = False
            if not fresh:
                self.project = CheckReport("NOT_RUN", detail="The live target changed during candidate verification.")
            elif matches and baseline.status != "NOT_RUN":
                self.project = baseline
            reason = ("Regression rejected. No file was modified." if fresh else
                      "Regression rejected. The live target changed externally. Raven made no changes.")
            result = ToolResult(False, "", reason,
                                ActionClass.WORKSPACE_WRITE, effect_status="rejected",
                                target_path=path, code="REGRESSION_REJECTED")
        elif time.monotonic() >= self.deadline:
            return ToolResult(False, "", "Time budget exhausted before publication. No file was modified.",
                              ActionClass.WORKSPACE_WRITE, effect_status="unchanged", code="TIMEOUT")
        else:
            result = publish()
            if not result.source_changed:
                return result
            self.rejections.clear()
            fingerprint = self.workspace.last_fingerprint(path)
            self.files[path] = static, fingerprint
            if approved and not reject and static.syntax != "FAIL":
                current = self._observe(config, self.workspace, path)
                progress = compare(baseline, current, config.measurements)
            if matches or self.config_error:
                self.project = current
            elif self.project.status != "NOT_RUN":
                # A non-matching file can still be an input to a project check.
                self.project = CheckReport("NOT_RUN", detail="Workspace changed after verification.")

        emit("verification_completed", "verifier", since=began, status=result.effect_status,
             project=current.status, changed=result.source_changed, fingerprint=tag(self.files.get(path, (None, None))[1]))
        outcome = f"Edit {'rejected' if rejected else 'applied'}: {path}. Source changed: {'no' if rejected else 'yes'}."
        status = f"Syntax: {static.syntax}. Static analysis: {static.names}. Dependency restrictions: {static.imports}."
        report = describe(baseline, current, "REGRESSED" if static_regression else progress,
                          source=change.source, rejected=rejected)
        location = f"candidate {path}" if rejected else path
        findings = [bound_tool_output(finding.format(location), max_bytes=160)[0] for finding in static.findings[:3]]
        output, clipped = bound_tool_output("\n".join([outcome, status, *findings, report]),
                                            max_bytes=MAX_FEEDBACK_BYTES - 240)
        kind = current.failure.kind if current.failure else ""
        if static.syntax == "FAIL":
            kind = "SyntaxError"
        elif static.names == "FAIL":
            kind = "NameError"
        elif static.imports == "FAIL":
            kind = "ImportError"
        result = replace(result, output=output, truncated=clipped, guidance=next_action(kind, progress))
        if rejected and fresh:
            stable_failure = current.failure is None or current.failure.kind in STABLE_FAILURES
            if not stable_failure:
                return replace(result, rejection_attempts=1, guidance=next_action(kind, "REGRESSED", 1))
            stable = inputs is not None and inputs == self._rejection_inputs(config, key)
            return self.rejections.remember(key, Rejection(
                baseline, result, kind, inputs, stable and baseline.comparable and current.comparable,
            ))
        return result

    def after_delete(self, path: str) -> None:
        self.files.pop(path, None)
        self.rejections.clear()
        self.project = CheckReport("NOT_RUN", detail="A file was deleted after verification.")

    def invalidate_after_command(self) -> None:
        self.rejections.clear()
        self.files = {path: (PythonChecks(), fingerprint) for path, (_, fingerprint) in self.files.items()}
        self.project = CheckReport("NOT_RUN", detail="A subsequent command may have changed the workspace.")
        self.command_effect = True

    def final_status(self) -> tuple[str, bool, bool]:
        if not (self.files or self.rejected or self.command_effect):
            return "", False, False
        checks = []
        stale = False
        if self.config is not None:
            try:
                stale = self.workspace.fingerprint(CONFIG_FILE) != self.config_version
            except (WorkspaceError, OSError):
                stale = True
        for path, (checks_for_file, expected) in self.files.items():
            try:
                fresh = expected is not None and expected == self.workspace.for_operation(path).fingerprint(path)
            except (WorkspaceError, OSError):
                fresh = False
            stale |= not fresh
            checks.append(checks_for_file if fresh else PythonChecks())

        def aggregate(field: str) -> str:
            statuses = {getattr(check, field) for check in checks}
            if "FAIL" in statuses:
                return "FAIL"
            if "ERROR" in statuses:
                return "ERROR"
            return "PASS" if "PASS" in statuses else "NOT_RUN"

        names = ", ".join(list(self.files)[:6]) or "none through Raven's file tools"
        if len(self.files) > 6:
            names += f" (+{len(self.files) - 6} more)"
        if self.command_effect:
            names += "; command effects unverified"
        syntax, static, imports = map(aggregate, ("syntax", "names", "imports"))
        project = "NOT_RUN" if stale else self.project.status
        needs_repair = (syntax == "FAIL" or static == "FAIL" or imports == "FAIL"
                        or project == "FAIL" or (self.rejected and not self.files) or self.stopped_on_repetition)
        affected = self.config and any(self.config.matches(path) for path in self.files if not Path(path).is_absolute())
        incomplete = (needs_repair or (affected and project != "PASS") or stale or self.config_error
                      or "ERROR" in {syntax, static, imports})
        failures = [key for key, value in self.project.checks.items() if value == "FAIL"][:3] if project == "FAIL" else []
        status = (f"Workspace verification — Files modified: {names}. Syntax: {syntax}. "
                  f"Static analysis: {static}. Dependency restrictions: {imports}. Configured checks: {project}.")
        if failures:
            status += f" Failed checks: {', '.join(failures)}."
        if self.stopped_on_repetition:
            status += " Repair stopped after repeated rejections."
        if incomplete:
            status += " Task incomplete."
        if project == "NOT_RUN":
            status += " No current project-configured verification result."
        return bound_tool_output(status, max_bytes=750)[0], needs_repair, bool(incomplete)
