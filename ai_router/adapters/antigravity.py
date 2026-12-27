"""Adattatore per Antigravity CLI (`agy`)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Mapping, Sequence

from ai_router.adapters.base import ALLOWED_EFFORTS, CliAdapter, resolve_quota_threshold
from ai_router.model_ids import parse_model_catalog
from ai_router.process import (
    DEFAULT_TIMEOUT_SECONDS,
    WINDOWS_CREATE_NO_WINDOW,
    Invocation,
    resolve_executable,
)

AGY_MAX_PROMPT_CHARS = 30000
AGY_USAGE_TIMEOUT_SECONDS = 20
AGY_MODELS_TIMEOUT_SECONDS = 20


class AntigravityAdapter(CliAdapter):
    """Adattatore per lanciare Antigravity CLI (`agy`)."""

    id = "antigravity"
    display_name = "Antigravity"
    login_args: tuple[str, ...] = ("login",)
    install_url = "https://antigravity.google/download"

    def __init__(
        self,
        *,
        executable: str = "agy",
        supported_models: Sequence[str] = (
            "gemini-helium",
            "gemini-4-neon",
        ),
        effort_supported: bool = True,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        min_quota_fraction: float = 0.05,
        quota_thresholds: Mapping[str, float] | None = None,
        max_prompt_chars: int = AGY_MAX_PROMPT_CHARS,
    ) -> None:
        efforts = ALLOWED_EFFORTS if effort_supported else ()
        self.min_quota_fraction = min_quota_fraction
        self.quota_thresholds: dict[str, float] = (
            dict(quota_thresholds) if quota_thresholds is not None else {}
        )
        self.max_prompt_chars = max_prompt_chars
        self._quota_loaded = False
        self._quota_buckets: dict[str, float] | None = None
        super().__init__(
            executable=executable,
            supported_models=supported_models,
            supported_efforts=efforts,
            timeout_seconds=timeout_seconds,
        )

    def build_env(self) -> dict[str, str]:
        """Disabilita l'auto-update di agy quando lanciato dal router."""
        return {"AGY_CLI_DISABLE_AUTO_UPDATE": "true"}

    def list_models(self) -> tuple[str, ...] | None:
        """Legge il catalogo modelli tramite `agy models` (timeout 20 s)."""
        resolved = resolve_executable(self.executable)
        if resolved is None:
            return None

        env = dict(os.environ)
        env.update(self.build_env())
        try:
            if sys.platform == "win32":
                completed = subprocess.run(
                    [resolved, "models"],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=env,
                    timeout=AGY_MODELS_TIMEOUT_SECONDS,
                    check=False,
                    creationflags=WINDOWS_CREATE_NO_WINDOW,
                )
            else:
                completed = subprocess.run(
                    [resolved, "models"],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=env,
                    timeout=AGY_MODELS_TIMEOUT_SECONDS,
                    check=False,
                )
        except (OSError, subprocess.TimeoutExpired):
            return None

        if completed.returncode != 0 or not completed.stdout.strip():
            return None

        models = parse_model_catalog(completed.stdout)
        return models if models else None

    def can_handle(self, prompt: str) -> str | None:
        """Verifica i limiti di agy sul prompt e sull'eseguibile."""
        if len(prompt) > self.max_prompt_chars:
            return (
                f"prompt oltre il limite di antigravity "
                f"({len(prompt)} > {self.max_prompt_chars} caratteri)"
            )
        resolved = resolve_executable(self.executable)
        if resolved is not None and resolved.lower().endswith((".cmd", ".bat")):
            return "eseguibile .cmd/.bat non può ricevere il prompt negli argomenti"
        return None

    def _load_quota_buckets(self) -> dict[str, float] | None:
        """Legge la quota tramite `agy usage --output-format json` al massimo una volta."""
        if self._quota_loaded:
            return self._quota_buckets
        self._quota_loaded = True

        resolved = resolve_executable(self.executable)
        if resolved is None:
            self._quota_buckets = None
            return None

        env = dict(os.environ)
        env.update(self.build_env())
        try:
            if sys.platform == "win32":
                completed = subprocess.run(
                    [resolved, "usage", "--output-format", "json"],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=env,
                    timeout=AGY_USAGE_TIMEOUT_SECONDS,
                    check=False,
                    creationflags=WINDOWS_CREATE_NO_WINDOW,
                )
            else:
                completed = subprocess.run(
                    [resolved, "usage", "--output-format", "json"],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=env,
                    timeout=AGY_USAGE_TIMEOUT_SECONDS,
                    check=False,
                )
        except (OSError, subprocess.TimeoutExpired):
            self._quota_buckets = None
            return None

        if completed.returncode != 0 or not completed.stdout.strip():
            self._quota_buckets = None
            return None

        try:
            payload = json.loads(completed.stdout)
        except json.JSONDecodeError:
            self._quota_buckets = None
            return None

        self._quota_buckets = _extract_quota_buckets(payload)
        return self._quota_buckets

    def quota_threshold(self, model: str, effort: str | None = None) -> float:
        """Restituisce la soglia di quota effettiva per la coppia `(model, effort)`."""
        return resolve_quota_threshold(
            model,
            effort,
            self.quota_thresholds,
            self.min_quota_fraction,
        )

    def is_quota_exhausted(
        self,
        model: str | None = None,
        effort: str | None = None,
    ) -> bool:
        """Restituisce True se almeno un bucket rilevante per modello ed effort è esaurito."""
        buckets = self._load_quota_buckets()
        if not buckets:
            return False

        if model is None:
            return any(fraction <= self.min_quota_fraction for fraction in buckets.values())

        prefix = "gemini-" if model.strip().lower().startswith("gemini") else "3p-"
        relevant = [frac for bucket_id, frac in buckets.items() if bucket_id.startswith(prefix)]
        if not relevant:
            return False
        threshold = self.quota_threshold(model, effort)
        return any(fraction <= threshold for fraction in relevant)

    def get_quota_status(self) -> str:
        """Formatta lo stato dei bucket letti da agy usage."""
        if not self.is_available():
            return "non leggibile (non installata)"
        buckets = self._load_quota_buckets()
        if buckets is None:
            return "sconosciuta (lettura fallita)"
        if not buckets:
            return "sconosciuta (nessun bucket)"
        parts = [f"{bucket_id}={round(fraction * 100)}%" for bucket_id, fraction in buckets.items()]
        return ", ".join(parts)

    def normalize_effort(self, model: str, effort: str) -> str:
        """Limita `xhigh` e `max` a `high` per i modelli `claude-*` di Antigravity."""
        if model.strip().lower().startswith("claude-") and effort in ("xhigh", "max"):
            return "high"
        return effort

    def build_command(
        self,
        prompt: str,
        model: str,
        effort: str,
        cwd: str,
        *,
        read_only: bool = False,
    ) -> Invocation:
        """Costruisce il comando Antigravity usando `--print=<prompt>` e `--mode`."""
        _ = cwd
        if not prompt.strip():
            raise ValueError("Il prompt non può essere vuoto.")
        if not model.strip():
            raise ValueError("Il modello non può essere vuoto.")

        effort = self.normalize_effort(model, effort)
        argv = [self.executable, f"--print={prompt}", "--model", model]
        if effort in self.supported_efforts:
            argv.extend(["--effort", effort])
        mode = "plan" if read_only else "accept-edits"
        argv.extend(["--mode", mode])
        return Invocation(argv=argv, stdin=None)


def _extract_quota_buckets(payload: object) -> dict[str, float] | None:
    """Estrae mappa {bucket_id: remaining_fraction} dalla risposta JSON di agy usage."""
    if not isinstance(payload, dict):
        return None
    command = payload.get("command")
    if not isinstance(command, dict):
        return None
    data = command.get("data")
    if not isinstance(data, dict):
        return None
    groups = data.get("groups")
    if not isinstance(groups, list):
        return None

    buckets: dict[str, float] = {}
    for group in groups:
        if not isinstance(group, dict):
            continue
        raw_buckets = group.get("buckets")
        if not isinstance(raw_buckets, list):
            continue
        for bucket in raw_buckets:
            if not isinstance(bucket, dict):
                continue
            bucket_id = bucket.get("id")
            fraction = bucket.get("remaining_fraction")
            if (
                isinstance(bucket_id, str)
                and isinstance(fraction, (int, float))
                and not isinstance(fraction, bool)
            ):
                buckets[bucket_id] = float(fraction)
    return buckets if buckets else None
