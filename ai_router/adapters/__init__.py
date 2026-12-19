"""Adattatori per le CLI AI supportate."""

from ai_router.adapters.antigravity import AntigravityAdapter
from ai_router.adapters.base import ALLOWED_EFFORTS, CliAdapter
from ai_router.adapters.claude_code import ClaudeCodeAdapter
from ai_router.adapters.codex import CodexAdapter
from ai_router.process import WINDOWS_CREATE_NO_WINDOW

__all__ = [
    "ALLOWED_EFFORTS",
    "AntigravityAdapter",
    "ClaudeCodeAdapter",
    "CliAdapter",
    "CodexAdapter",
    "WINDOWS_CREATE_NO_WINDOW",
]
