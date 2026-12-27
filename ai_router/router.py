"""Motore di routing e ordinamento delle Route candidate con fallback sicuro."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ai_router.adapters.base import CliAdapter
from ai_router.classifier import (
    Classifier,
    ModelTier,
    RouteContext,
    RuleBasedClassifier,
    TaskKind,
    TaskRequirements,
)
from ai_router.config import AppConfig, CliConfig
from ai_router.registry import AdapterRegistry


class NoAvailableCliError(Exception):
    """Sollevata quando nessuna CLI attiva è disponibile per soddisfare la richiesta."""


@dataclass(frozen=True)
class Route:
    """Decisione di instradamento prodotta dal router."""

    cli: str
    model: str
    effort: str
    motivo: str
    read_only: bool = False
    fallback_used: bool = False


def _select_model(cli_cfg: CliConfig, adapter: CliAdapter, tier: ModelTier) -> str:
    tier_map: dict[ModelTier, str] = {
        ModelTier.CHEAP: cli_cfg.cheap_model,
        ModelTier.DEFAULT: cli_cfg.default_model,
        ModelTier.CAPABLE: cli_cfg.capable_model,
        ModelTier.REVIEW: cli_cfg.review_model,
    }
    desired = tier_map[tier]
    if not adapter.supported_models or desired in adapter.supported_models:
        return desired
    if cli_cfg.default_model in adapter.supported_models:
        return cli_cfg.default_model
    return adapter.supported_models[0]


def _select_fallback_model(cli_cfg: CliConfig, adapter: CliAdapter, tier: ModelTier) -> str:
    """Restituisce il modello di riserva usabile per la fascia richiesta o stringa vuota."""
    tier_map: dict[ModelTier, str] = {
        ModelTier.CHEAP: cli_cfg.cheap_fallback_model,
        ModelTier.DEFAULT: cli_cfg.default_fallback_model,
        ModelTier.CAPABLE: cli_cfg.capable_fallback_model,
        ModelTier.REVIEW: cli_cfg.review_fallback_model,
    }
    desired = tier_map[tier].strip()
    if not desired or (adapter.supported_models and desired not in adapter.supported_models):
        return ""
    return desired


def _threshold_percent(adapter: CliAdapter, model: str, effort: str) -> int | None:
    """Soglia di quota per `(model, effort)` in percentuale intera o None se non nota."""
    threshold = adapter.quota_threshold(model, effort)
    if threshold is None:
        return None
    return round(threshold * 100)


class Router:
    """Seleziona CLI, modello ed effort in base ai requisiti e alle CLI attive."""

    def __init__(
        self,
        config: AppConfig,
        registry: AdapterRegistry,
        classifier: Classifier | None = None,
    ) -> None:
        self._config = config
        self._registry = registry
        self._classifier: Classifier = (
            classifier if classifier is not None else RuleBasedClassifier(config.classifier)
        )

    def routes(self, context: RouteContext) -> list[Route]:
        """Classifica una sola volta e restituisce la lista ordinata delle Route candidate."""
        requirements = self._classifier.classify(context)
        return self.select_routes_for_requirements(requirements, prompt=context.prompt)

    def route(self, context: RouteContext) -> Route:
        """Restituisce la prima Route candidata."""
        return self.routes(context)[0]

    def select_for_requirements(
        self,
        requirements: TaskRequirements,
        *,
        prompt: str = "",
        candidates: Sequence[str] | None = None,
    ) -> Route:
        """Restituisce la prima Route compatibile per TaskRequirements già calcolati."""
        return self.select_routes_for_requirements(
            requirements,
            prompt=prompt,
            candidates=candidates,
        )[0]

    def select_routes_for_requirements(
        self,
        requirements: TaskRequirements,
        *,
        prompt: str = "",
        candidates: Sequence[str] | None = None,
    ) -> list[Route]:
        """Calcola tutte le Route utilizzabili in ordine di preferenza."""
        if candidates is not None:
            combined = [*candidates, *self._registry.ids(), *self._config.clis.keys()]
            ordered_candidates: tuple[str, ...] = tuple(dict.fromkeys(combined))
        else:
            ordered_candidates = self._candidate_order(requirements.task_kind)
        fallback_skips: list[str] = []
        disabled_skips: list[str] = []
        selected: list[Route] = []

        for cli_id in ordered_candidates:
            cli_cfg = self._config.clis.get(cli_id)
            if cli_cfg is None:
                continue
            if not cli_cfg.enabled:
                disabled_skips.append(cli_id)
                continue

            adapter = self._registry.get(cli_id)
            if adapter is None:
                fallback_skips.append(f"{cli_id} (non registrata)")
                continue
            if not adapter.is_available():
                fallback_skips.append(f"{cli_id} (non installata)")
                continue

            cannot_reason = adapter.can_handle(prompt) if prompt else None
            if cannot_reason is not None:
                fallback_skips.append(f"{cli_id} ({cannot_reason})")
                continue

            # Modello ed effort del compito non cambiano mai per quota: la quota decide
            # solo chi lo esegue (modello primario, riserva della stessa fascia o CLI successiva).
            requested_effort = requirements.effort.value
            model = _select_model(cli_cfg, adapter, requirements.model_tier)
            reserve_note: str | None = None
            used_reserve = False
            model_effort = adapter.normalize_effort(model, requested_effort)
            if adapter.is_quota_exhausted(model, effort=model_effort):
                model_percent = _threshold_percent(adapter, model, model_effort)
                reserve = _select_fallback_model(cli_cfg, adapter, requirements.model_tier)
                if not reserve or reserve == model:
                    if model_percent is None:
                        fallback_skips.append(f"{cli_id} (quota esaurita)")
                    else:
                        fallback_skips.append(
                            f"{cli_id} (quota sotto la soglia {model_percent}% "
                            f"per {model}/{model_effort})"
                        )
                    continue
                reserve_effort = adapter.normalize_effort(reserve, requested_effort)
                if adapter.is_quota_exhausted(reserve, effort=reserve_effort):
                    reserve_percent = _threshold_percent(adapter, reserve, reserve_effort)
                    if model_percent is None or reserve_percent is None:
                        fallback_skips.append(
                            f"{cli_id} (quota esaurita anche per la riserva {reserve})"
                        )
                    else:
                        fallback_skips.append(
                            f"{cli_id} (quota sotto la soglia {model_percent}% "
                            f"per {model}/{model_effort}, anche per la riserva {reserve} "
                            f"(soglia {reserve_percent}%))"
                        )
                    continue
                if model_percent is None:
                    reserve_note = f"riserva={reserve} (quota {model} esaurita)"
                else:
                    reserve_note = (
                        f"riserva={reserve} (quota {model} sotto la soglia "
                        f"{model_percent}% per effort {model_effort})"
                    )
                model = reserve
                used_reserve = True

            effort = adapter.normalize_effort(model, requested_effort)
            effort_note = (
                f"effort limitato: {requested_effort} -> {effort}"
                if effort != requested_effort
                else None
            )
            effort_via_flag = effort in adapter.supported_efforts
            is_fallback = (
                bool(selected) or bool(fallback_skips) or bool(disabled_skips) or used_reserve
            )
            motivo = self._build_motivo(
                requirements=requirements,
                fallback_skips=fallback_skips,
                disabled_skips=disabled_skips,
                effort_via_flag=effort_via_flag,
                reserve_note=reserve_note,
                effort_note=effort_note,
            )
            selected.append(
                Route(
                    cli=cli_id,
                    model=model,
                    effort=effort,
                    motivo=motivo,
                    read_only=requirements.read_only,
                    fallback_used=is_fallback,
                )
            )

        if selected:
            return selected

        if disabled_skips and not fallback_skips:
            raise NoAvailableCliError(
                "Nessuna CLI disponibile: tutte le CLI configurate sono disattivate "
                f"({', '.join(disabled_skips)})."
            )

        details = "; ".join(
            part
            for part in (
                f"disattivate: {', '.join(disabled_skips)}" if disabled_skips else "",
                f"non disponibili: {', '.join(fallback_skips)}" if fallback_skips else "",
            )
            if part
        )
        raise NoAvailableCliError(
            f"Nessuna CLI attiva disponibile per eseguire la richiesta ({details})."
        )

    def _candidate_order(self, task_kind: TaskKind) -> tuple[str, ...]:
        routing = self._config.routing
        preferred_map: dict[TaskKind, tuple[str, ...]] = {
            TaskKind.READ_ONLY: routing.read_only_clis,
            TaskKind.CODE_WRITE: routing.code_write_clis,
            TaskKind.CRITICAL: routing.critical_clis,
            TaskKind.REVIEW: (routing.review_mode, *routing.review_clis),
            TaskKind.COORDINATION: routing.coordination_clis,
        }
        preferred = preferred_map[task_kind]
        combined = [*preferred, *self._registry.ids(), *self._config.clis.keys()]
        return tuple(dict.fromkeys(combined))

    @staticmethod
    def _build_motivo(
        *,
        requirements: TaskRequirements,
        fallback_skips: list[str],
        disabled_skips: list[str],
        effort_via_flag: bool,
        reserve_note: str | None = None,
        effort_note: str | None = None,
    ) -> str:
        parts = [
            f"categoria={requirements.task_kind.value}",
            f"fascia={requirements.model_tier.value}",
        ]
        if requirements.matched_rules:
            parts.append(f"regole=[{'; '.join(requirements.matched_rules)}]")
        if reserve_note:
            parts.append(reserve_note)
        if effort_note:
            parts.append(effort_note)
        if not effort_via_flag:
            parts.append("effort via modello (flag CLI non supportato)")
        if disabled_skips:
            parts.append(f"disattivate=[{', '.join(disabled_skips)}]")
        if fallback_skips:
            parts.append(f"fallback da=[{', '.join(fallback_skips)}]")
        return " | ".join(parts)
