"""Approval contract shared by local operations and explicit web lookups."""
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum


class ActionClass(str, Enum):
    READ_ONLY = "read_only"
    WORKSPACE_WRITE = "workspace_write"
    PROCESS_EXEC = "process_exec"
    DESTRUCTIVE = "destructive"


@dataclass(frozen=True)
class AuthorizationRequest:
    tool_name: str
    action_class: ActionClass
    arguments: dict[str, object]
    summary: str
    workspace_root: str
    preview: str = ""


@dataclass(frozen=True)
class AuthorizationDecision:
    approved: bool
    reason: str = ""


def authorize_action(request: AuthorizationRequest, authorizer: Callable | None) -> AuthorizationDecision:
    if authorizer is None:
        return AuthorizationDecision(False, "Authorization required; no interactive authorizer available.")
    return authorizer(request)
