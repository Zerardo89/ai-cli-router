"""Registro degli adattatori CLI disponibili."""

from __future__ import annotations

from collections.abc import Callable, Mapping

from ai_router.adapters.antigravity import AntigravityAdapter
from ai_router.adapters.base import CliAdapter
from ai_router.adapters.claude_code import ClaudeCodeAdapter
from ai_router.adapters.codex import CodexAdapter
from ai_router.config import AppConfig, CliConfig

AdapterFactory = Callable[[CliConfig], CliAdapter]


def _models_from_config(cfg: CliConfig) -> tuple[str, ...]:
    ordered = [
        cfg.cheap_model,
        cfg.default_model,
        cfg.capable_model,
        cfg.review_model,
        cfg.cheap_fallback_model,
        cfg.default_fallback_model,
        cfg.capable_fallback_model,
        cfg.review_fallback_model,
    ]
    return tuple(dict.fromkeys(model for model in ordered if model))


def _build_claude_code(cfg: CliConfig) -> CliAdapter:
    return ClaudeCodeAdapter(
        executable=cfg.executable,
        supported_models=_models_from_config(cfg),
        effort_supported=cfg.effort_supported,
        timeout_seconds=cfg.timeout_seconds,
    )


def _build_codex(cfg: CliConfig) -> CliAdapter:
    return CodexAdapter(
        executable=cfg.executable,
        supported_models=_models_from_config(cfg),
        effort_supported=cfg.effort_supported,
        timeout_seconds=cfg.timeout_seconds,
    )


def _build_antigravity(cfg: CliConfig) -> CliAdapter:
    return AntigravityAdapter(
        executable=cfg.executable,
        supported_models=_models_from_config(cfg),
        effort_supported=cfg.effort_supported,
        timeout_seconds=cfg.timeout_seconds,
        min_quota_fraction=cfg.min_quota_fraction,
        quota_thresholds=cfg.quota_thresholds,
    )


DEFAULT_ADAPTER_FACTORIES: dict[str, AdapterFactory] = {
    "claude-code": _build_claude_code,
    "codex": _build_codex,
    "antigravity": _build_antigravity,
}


class AdapterRegistry:
    """Contenitore estendibile di adattatori CLI indicizzati per id."""

    def __init__(self) -> None:
        self._adapters: dict[str, CliAdapter] = {}

    def register(self, adapter: CliAdapter) -> None:
        """Registra (o sostituisce) un adattatore nel registro."""
        self._adapters[adapter.id] = adapter

    def get(self, cli_id: str) -> CliAdapter | None:
        """Restituisce l'adattatore associato a cli_id o None."""
        return self._adapters.get(cli_id)

    def ids(self) -> tuple[str, ...]:
        """Restituisce gli id registrati in ordine di inserimento."""
        return tuple(self._adapters.keys())

    def all(self) -> tuple[CliAdapter, ...]:
        """Restituisce tutti gli adattatori registrati."""
        return tuple(self._adapters.values())


def create_default_registry(
    config: AppConfig,
    extra_factories: Mapping[str, AdapterFactory] | None = None,
) -> AdapterRegistry:
    """Costruisce il registro popolandolo con gli adattatori configurati."""
    factories: dict[str, AdapterFactory] = dict(DEFAULT_ADAPTER_FACTORIES)
    if extra_factories is not None:
        factories.update(extra_factories)

    registry = AdapterRegistry()
    for cli_id, cli_cfg in config.clis.items():
        factory = factories.get(cli_id)
        if factory is not None:
            registry.register(factory(cli_cfg))
    return registry
