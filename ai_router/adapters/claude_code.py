"""Adattatore per Claude Code CLI."""

from __future__ import annotations

from collections.abc import Sequence

from ai_router.adapters.base import ALLOWED_EFFORTS, CliAdapter
from ai_router.process import DEFAULT_TIMEOUT_SECONDS, Invocation


class ClaudeCodeAdapter(CliAdapter):
    """Adattatore per lanciare Claude Code in modalità non interattiva."""

    id = "claude-code"
    display_name = "Claude Code"
    login_args: tuple[str, ...] = ("auth", "login")
    install_url = "https://code.claude.com/docs/en/setup"

    def __init__(
        self,
        *,
        executable: str = "claude",
        supported_models: Sequence[str] = (
            "claude-haiku-5-5",
            "sonnet",
            "opus",
        ),
        effort_supported: bool = True,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        efforts = ALLOWED_EFFORTS if effort_supported else ()
        super().__init__(
            executable=executable,
            supported_models=supported_models,
            supported_efforts=efforts,
            timeout_seconds=timeout_seconds,
        )

    def build_command(
        self,
        prompt: str,
        model: str,
        effort: str,
        cwd: str,
        *,
        read_only: bool = False,
    ) -> Invocation:
        """Costruisce il comando Claude Code con prompt su stdin e permessi espliciti."""
        _ = cwd
        if not prompt.strip():
            raise ValueError("Il prompt non può essere vuoto.")
        if not model.strip():
            raise ValueError("Il modello non può essere vuoto.")

        argv = [self.executable, "-p", "--model", model]
        if effort in self.supported_efforts:
            argv.extend(["--effort", effort])
        permission_mode = "plan" if read_only else "acceptEdits"
        argv.extend(["--permission-mode", permission_mode])
        return Invocation(argv=argv, stdin=prompt)
