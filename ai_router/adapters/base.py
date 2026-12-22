"""Contratto base e utilità condivise per gli adattatori delle CLI AI."""

from __future__ import annotations

import subprocess
import sys
from abc import ABC, abstractmethod
from collections.abc import Sequence

from ai_router.process import (
    DEFAULT_TIMEOUT_SECONDS,
    WINDOWS_CREATE_NO_WINDOW,
    Invocation,
    resolve_executable,
)

ALLOWED_EFFORTS: tuple[str, ...] = ("low", "medium", "high", "xhigh", "max")


class CliAdapter(ABC):
    """Interfaccia astratta che ogni adattatore CLI deve implementare."""

    id: str
    display_name: str = ""
    login_args: tuple[str, ...] = ()
    install_url: str = ""
    supported_models: Sequence[str]
    supported_efforts: Sequence[str]

    def __init__(
        self,
        *,
        executable: str,
        supported_models: Sequence[str],
        supported_efforts: Sequence[str] = (),
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self.executable = executable
        self.supported_models = tuple(supported_models)
        self.supported_efforts = tuple(supported_efforts)
        self.timeout_seconds = timeout_seconds

    def is_available(self) -> bool:
        """Verifica se l'eseguibile della CLI è presente nel PATH."""
        return resolve_executable(self.executable) is not None

    def can_handle(self, prompt: str) -> str | None:
        """Restituisce None se l'adattatore può gestire il prompt, altrimenti il motivo."""
        _ = prompt
        return None

    def is_quota_exhausted(self, model: str | None = None) -> bool:
        """Indica se la CLI risulta esaurita per il modello indicato."""
        _ = model
        return False

    def normalize_effort(self, model: str, effort: str) -> str:
        """Restituisce l'effort effettivo supportato dal modello indicato."""
        _ = model
        return effort

    def get_quota_status(self) -> str:
        """Descrizione sintetica dello stato quota per il comando status."""
        if self.is_quota_exhausted():
            return "esaurita"
        return "non leggibile localmente"

    def build_env(self) -> dict[str, str]:
        """Restituisce eventuali variabili d'ambiente aggiuntive per il processo."""
        return {}

    def list_models(self) -> tuple[str, ...] | None:
        """Restituisce l'elenco dei modelli base disponibili o None se non leggibile."""
        return None

    def get_version(self) -> str | None:
        """Rileva la versione eseguendo `<resolved_executable> --version` in sicurezza."""
        resolved = resolve_executable(self.executable)
        if resolved is None:
            return None
        try:
            if sys.platform == "win32":
                completed = subprocess.run(
                    [resolved, "--version"],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=5,
                    check=False,
                    creationflags=WINDOWS_CREATE_NO_WINDOW,
                )
            else:
                completed = subprocess.run(
                    [resolved, "--version"],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=5,
                    check=False,
                )
        except (OSError, subprocess.TimeoutExpired):
            return None
        output = (completed.stdout or completed.stderr or "").strip()
        if not output:
            return None
        return output.splitlines()[0].strip()

    @abstractmethod
    def build_command(
        self,
        prompt: str,
        model: str,
        effort: str,
        cwd: str,
        *,
        read_only: bool = False,
    ) -> Invocation:
        """Costruisce in modo puro l'oggetto Invocation da passare al processo."""
