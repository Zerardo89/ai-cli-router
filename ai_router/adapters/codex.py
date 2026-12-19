"""Adattatore per OpenAI Codex CLI."""

from __future__ import annotations

from collections.abc import Sequence

from ai_router.adapters.base import ALLOWED_EFFORTS, CliAdapter
from ai_router.process import DEFAULT_TIMEOUT_SECONDS, Invocation


class CodexAdapter(CliAdapter):
    """Adattatore per lanciare Codex CLI in modalità non interattiva."""

    id = "codex"
    display_name = "Codex"
    login_args: tuple[str, ...] = ("login",)
    install_url = "https://github.com/openai/codex"

    def __init__(
        self,
        *,
        executable: str = "codex",
        supported_models: Sequence[str] = ("gpt-6-luna",),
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
        """Costruisce il comando Codex con prompt su stdin (sicuro anche con codex.CMD)."""
        _ = cwd
        if not prompt.strip():
            raise ValueError("Il prompt non può essere vuoto.")
        if not model.strip():
            raise ValueError("Il modello non può essere vuoto.")

        sandbox_mode = "read-only" if read_only else "workspace-write"
        argv = [
            self.executable,
            "exec",
            "--skip-git-repo-check",
            "-s",
            sandbox_mode,
            "--model",
            model,
        ]
        if effort in self.supported_efforts:
            argv.extend(["-c", f"model_reasoning_effort={effort}"])
        argv.append("-")
        return Invocation(argv=argv, stdin=prompt)
