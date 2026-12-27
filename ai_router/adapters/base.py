"""Contratto base e utilità condivise per gli adattatori delle CLI AI."""

from __future__ import annotations

import subprocess
import sys
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence

from ai_router.model_ids import parse_model_id, strip_effort_suffix
from ai_router.process import (
    DEFAULT_TIMEOUT_SECONDS,
    WINDOWS_CREATE_NO_WINDOW,
    Invocation,
    resolve_executable,
)

ALLOWED_EFFORTS: tuple[str, ...] = ("low", "medium", "high", "xhigh", "max")


def resolve_quota_threshold(
    model: str,
    effort: str | None,
    thresholds: Mapping[str, float],
    min_fraction: float,
) -> float:
    """Risolve la soglia di quota effettiva per la coppia `(model, effort)`.

    Precedenza: `famiglia+effort` > `famiglia` > `*+effort` > `min_fraction`.
    La soglia restituita non scende mai sotto `min_fraction`.
    """
    family = parse_model_id(strip_effort_suffix(model.lower()))[0]
    if not family:
        return min_fraction

    normalized_effort = effort.strip().lower() if effort is not None else ""
    candidates: list[str] = []
    if normalized_effort:
        candidates.append(f"{family}+{normalized_effort}")
    candidates.append(family)
    if normalized_effort:
        candidates.append(f"*+{normalized_effort}")

    for key in candidates:
        if key in thresholds:
            return max(thresholds[key], min_fraction)
    return min_fraction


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

    def is_quota_exhausted(
        self,
        model: str | None = None,
        effort: str | None = None,
    ) -> bool:
        """Indica se la CLI risulta esaurita per il modello e l'effort indicati."""
        _ = (model, effort)
        return False

    def quota_threshold(self, model: str, effort: str | None = None) -> float | None:
        """Restituisce la soglia di quota usata per `(model, effort)` o None se non nota."""
        _ = (model, effort)
        return None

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
