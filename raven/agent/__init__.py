"""Minimal local-first coding agent built on Raven's existing runtime and Context V2."""
from .registry import (
    ActionClass,
    AuthorizationDecision,
    AuthorizationRequest,
    EffectLedger,
    EffectRecord,
    ToolContext,
    ToolRegistry,
    ToolResult,
    ToolSpec,
)
from .shell import classify_command
from .tools import (AgentSession, build_agent_session, conversation_agent,
                    register_file_tools, register_shell_tools)
from .workspace import Workspace
from .loop import AgentEvent, format_committed_reply, run_agent_turn

__all__ = [
    "ActionClass",
    "AgentEvent",
    "AgentSession",
    "AuthorizationDecision",
    "AuthorizationRequest",
    "EffectLedger",
    "EffectRecord",
    "ToolContext",
    "ToolRegistry",
    "ToolResult",
    "ToolSpec",
    "Workspace",
    "build_agent_session",
    "conversation_agent",
    "classify_command",
    "format_committed_reply",
    "register_file_tools",
    "register_shell_tools",
    "run_agent_turn",
]
