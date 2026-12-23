"""Compile Python without executing source and check names using optional Pyflakes."""
from __future__ import annotations

import ast
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
import sys

from raven.paths import _PYFLAKES_DIR, local_path


@dataclass(frozen=True)
class Finding:
    kind: str
    line: int
    message: str

    def format(self, path: str) -> str:
        return f"{path}:{self.line}: {self.message}"


@dataclass(frozen=True)
class PythonChecks:
    syntax: str = "NOT_RUN"
    names: str = "NOT_RUN"
    imports: str = "NOT_RUN"
    findings: tuple[Finding, ...] = ()

    def new_errors(self, previous: PythonChecks | None) -> bool:
        # Ignore line shifts while retaining counts of repeated errors.
        known = {"syntax", "name", "import"}
        if previous is not None:
            known = {kind for kind, status in (("syntax", previous.syntax), ("name", previous.names),
                                              ("import", previous.imports)) if status in {"PASS", "FAIL"}}
        current = Counter((f.kind, f.message) for f in self.findings if f.kind in known)
        before = Counter((f.kind, f.message) for f in previous.findings) if previous else Counter()
        return bool(current - before)


def check_python(path: str, source: bytes | None, allowed_imports: frozenset[str] | None = None,
                 *, no_imports=False) -> PythonChecks:
    if source is None or not path.lower().endswith(".py"):
        return PythonChecks()
    try:
        tree = ast.parse(source, filename=path)
        compile(tree, path, "exec", dont_inherit=True)
    except SyntaxError as exc:
        message = exc.msg
        if isinstance(exc, IndentationError):
            message = f"{type(exc).__name__}: {message}"
        elif exc.text and exc.text.lstrip().startswith("```"):
            message = "Markdown fence in Python source. Remove the fences and keep only Python code."
        return PythonChecks("FAIL", findings=(Finding("syntax", exc.lineno or 1, message),))
    except (ValueError, RecursionError) as exc:
        return PythonChecks("ERROR", findings=(Finding("analysis", 1, str(exc)),))

    if no_imports:
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)) or (
                    isinstance(node, ast.Name) and node.id == "__import__"):
                return PythonChecks("PASS", imports="FAIL")
            if isinstance(node, ast.Name) and node.id in {"exec", "eval"}:
                return PythonChecks("PASS", imports="ERROR")  # Dynamic code cannot be certified here.
    findings: list[Finding] = []
    local = str(local_path(_PYFLAKES_DIR))  # the pinned copy setup installs, ahead of any global one
    if local not in sys.path and Path(local).is_dir():
        sys.path.insert(0, local)
    try:
        from pyflakes import checker, messages
    except ImportError:
        names = "NOT_RUN"
    else:
        try:
            for warning in checker.Checker(tree, filename=path).messages:
                if isinstance(warning, (messages.UndefinedName, messages.UndefinedLocal)):
                    findings.append(Finding("name", warning.lineno, warning.message % warning.message_args))
            names = "FAIL" if findings else "PASS"
        except (RecursionError, ValueError, NotImplementedError):
            names = "ERROR"

    imports = "PASS" if no_imports else "NOT_RUN"
    if allowed_imports is not None:
        allowed = sys.stdlib_module_names | allowed_imports
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level:
                modules = [node.module or ""]
            else:
                continue
            for module in modules:
                if module.split(".")[0] not in allowed:
                    findings.append(Finding("import", node.lineno, f"Dependency not allowed: {module}"))
        imports = "FAIL" if any(f.kind == "import" for f in findings) else "PASS"

    return PythonChecks("PASS", names, imports, tuple(sorted(findings, key=lambda finding: finding.line)))


def standalone_issue(arguments: dict) -> str:
    """Preflight a requested import-free Python file without executing any source."""
    path, content = arguments.get("path"), arguments.get("content")
    if not isinstance(path, str) or not path.lower().endswith(".py"):
        return "Supply a Python .py path and content together."
    if not isinstance(content, str) or not content.strip():
        return "Supply complete Python source."
    try:
        checks = check_python(path, content.encode("utf-8"), no_imports=True)
    except UnicodeError:
        return "Supply valid UTF-8 Python source."
    if checks.syntax != "PASS":
        return "Correct the Python syntax."
    if checks.imports == "FAIL":
        return "Remove all imports, including standard modules. Use built-in arithmetic and fixed values."
    if checks.imports != "PASS":
        return "Use direct Python expressions. Cannot verify dynamic code as import-free."
    if checks.names == "FAIL":
        return "Undefined names detected. Define every variable and function locally without using modules."
    return ""
