"""Test per Router: routes(), classificazione singola, quota, limiti e fallback."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

import pytest

from ai_router.adapters.base import resolve_quota_threshold
from ai_router.classifier import (
    EffortLevel,
    ModelTier,
    RouteContext,
    TaskKind,
    TaskRequirements,
)
from ai_router.config import AppConfig, CliConfig, load_config, set_cli_enabled
from ai_router.router import NoAvailableCliError, Router
from tests.conftest import FakeAdapter, make_fake_registry


class CountingClassifier:
    """Classificatore fittizio che conta le invocazioni di classify."""

    def __init__(self, requirements: TaskRequirements) -> None:
        self._requirements = requirements
        self.calls = 0

    def classify(self, context: RouteContext) -> TaskRequirements:
        _ = context
        self.calls += 1
        return self._requirements


def test_routes_classifies_once_and_returns_ordered_candidates(app_config: AppConfig) -> None:
    reqs = TaskRequirements(
        task_kind=TaskKind.CODE_WRITE,
        model_tier=ModelTier.DEFAULT,
        effort=EffortLevel.MEDIUM,
        read_only=False,
        matched_rules=("test",),
    )
    counter = CountingClassifier(reqs)
    router = Router(app_config, make_fake_registry(), classifier=counter)

    candidates = router.routes(RouteContext(prompt="Implementa una classe"))
    assert counter.calls == 1
    assert [route.cli for route in candidates] == ["antigravity", "codex", "claude-code"]
    assert candidates[0].fallback_used is False
    assert candidates[1].fallback_used is True
    assert candidates[2].fallback_used is True

    first = router.route(RouteContext(prompt="Implementa una classe"))
    assert first == candidates[0]


def test_disabled_preferred_cli_marks_fallback_used_true(temp_config_path: Path) -> None:
    set_cli_enabled(temp_config_path, "antigravity", enabled=False)
    cfg = load_config(temp_config_path)
    router = Router(cfg, make_fake_registry())

    route = router.route(RouteContext(prompt="Implementa un comando"))
    assert route.cli == "codex"
    assert route.model == "gpt-6-luna"
    assert route.fallback_used is True
    assert "antigravity" in route.motivo


def test_antigravity_skips_prompts_over_30000_chars(app_config: AppConfig) -> None:
    router = Router(app_config, make_fake_registry(antigravity_max_prompt=30000))
    long_prompt = "Implementa questa funzione " + ("x" * 30050)
    routes = router.routes(RouteContext(prompt=long_prompt))
    assert routes[0].cli == "codex"
    assert routes[0].fallback_used is True
    assert "30000" in routes[0].motivo


def test_quota_exhausted_receives_selected_model(app_config: AppConfig) -> None:
    seen_models: list[str | None] = []

    class ModelAwareAdapter(FakeAdapter):
        def is_quota_exhausted(self, model: str | None = None, effort: str | None = None) -> bool:
            _ = effort
            seen_models.append(model)
            return model == "gemini-helium"

    registry = make_fake_registry()
    registry.register(
        ModelAwareAdapter(
            "antigravity",
            supported_models=("gemini-helium", "gemini-4-neon"),
        )
    )
    router = Router(app_config, registry)

    route = router.route(RouteContext(prompt="Implementa salvataggio"))
    assert seen_models == ["gemini-helium"]
    assert route.cli == "codex"
    assert route.fallback_used is True
    assert "quota esaurita" in route.motivo


def test_all_clis_disabled_raises_clear_error(temp_config_path: Path) -> None:
    for cli_id in ("claude-code", "codex", "antigravity"):
        set_cli_enabled(temp_config_path, cli_id, enabled=False)
    cfg = load_config(temp_config_path)
    router = Router(cfg, make_fake_registry())

    with pytest.raises(NoAvailableCliError, match="disattivate"):
        router.route(RouteContext(prompt="Spiega questo modulo"))


def test_custom_adapter_in_registry_works_without_modifying_router(
    temp_config_path: Path,
) -> None:
    for cli_id in ("claude-code", "codex", "antigravity"):
        set_cli_enabled(temp_config_path, cli_id, enabled=False)
    base_cfg = load_config(temp_config_path)
    clis_with_dummy = dict(base_cfg.clis)
    clis_with_dummy["gemini-cli"] = CliConfig(
        id="gemini-cli",
        enabled=True,
        executable="gemini",
        default_model="gemini-2.5-pro",
        cheap_model="gemini-2.5-flash",
        capable_model="gemini-2.5-pro",
        review_model="gemini-2.5-pro",
    )
    cfg = replace(base_cfg, clis=clis_with_dummy)

    registry = make_fake_registry()
    registry.register(
        FakeAdapter(
            "gemini-cli",
            supported_models=("gemini-2.5-flash", "gemini-2.5-pro"),
        )
    )
    router = Router(cfg, registry)

    route = router.route(RouteContext(prompt="Implementa una funzione"))
    assert route.cli == "gemini-cli"
    assert route.model == "gemini-2.5-pro"


class _AntigravityEffortFakeAdapter(FakeAdapter):
    """Sottoclasse di FakeAdapter che limita xhigh/max a high per i modelli claude-*."""

    def normalize_effort(self, model: str, effort: str) -> str:
        if model.strip().lower().startswith("claude-") and effort in ("xhigh", "max"):
            return "high"
        return effort


_ANTIGRAVITY_MODELS_WITH_RESERVE: tuple[str, ...] = (
    "gemini-helium",
    "gemini-4-neon",
    "claude-sonnet-5-5",
    "claude-opus-5-5",
)


@pytest.mark.parametrize("tier", [ModelTier.CHEAP, ModelTier.DEFAULT])
def test_reserve_model_used_when_primary_quota_exhausted(
    app_config: AppConfig,
    tier: ModelTier,
) -> None:
    registry = make_fake_registry()
    registry.register(
        FakeAdapter(
            "antigravity",
            exhausted_models=("gemini-helium",),
            supported_models=_ANTIGRAVITY_MODELS_WITH_RESERVE,
        )
    )
    router = Router(app_config, registry)
    reqs = TaskRequirements(
        task_kind=TaskKind.CODE_WRITE,
        model_tier=tier,
        effort=EffortLevel.MEDIUM,
        read_only=False,
        matched_rules=("scrittura",),
    )

    route = router.select_for_requirements(reqs)
    assert route.cli == "antigravity"
    assert route.model == "claude-sonnet-5-5"
    assert route.effort == "medium"
    assert route.fallback_used is True
    assert "riserva=claude-sonnet-5-5 (quota gemini-helium esaurita)" in route.motivo
    assert route.motivo.index("regole=[scrittura]") < route.motivo.index(
        "riserva=claude-sonnet-5-5"
    )


def test_reserve_capable_limits_xhigh_effort_to_high(app_config: AppConfig) -> None:
    registry = make_fake_registry()
    registry.register(
        _AntigravityEffortFakeAdapter(
            "antigravity",
            exhausted_models=("gemini-4-neon",),
            supported_models=_ANTIGRAVITY_MODELS_WITH_RESERVE,
        )
    )
    router = Router(app_config, registry)
    reqs = TaskRequirements(
        task_kind=TaskKind.CRITICAL,
        model_tier=ModelTier.CAPABLE,
        effort=EffortLevel.XHIGH,
        read_only=False,
        matched_rules=("critico",),
    )

    route = router.select_for_requirements(reqs)
    assert route.cli == "antigravity"
    assert route.model == "claude-opus-5-5"
    assert route.effort == "high"
    assert route.fallback_used is True
    assert "riserva=claude-opus-5-5 (quota gemini-4-neon esaurita)" in route.motivo
    assert "effort limitato: xhigh -> high" in route.motivo
    assert route.motivo.index("regole=[critico]") < route.motivo.index("riserva=claude-opus-5-5")


def test_reserve_note_is_placed_before_fallback_skips(temp_config_path: Path) -> None:
    set_cli_enabled(temp_config_path, "codex", enabled=False)
    cfg = load_config(temp_config_path)
    registry = make_fake_registry(available={"claude-code": False})
    registry.register(
        FakeAdapter(
            "antigravity",
            exhausted_models=("gemini-helium",),
            supported_models=_ANTIGRAVITY_MODELS_WITH_RESERVE,
        )
    )
    router = Router(cfg, registry)
    reqs = TaskRequirements(
        task_kind=TaskKind.READ_ONLY,
        model_tier=ModelTier.CHEAP,
        effort=EffortLevel.LOW,
        read_only=True,
        matched_rules=("lettura",),
    )

    route = router.select_for_requirements(reqs)
    assert route.cli == "antigravity"
    assert route.model == "claude-sonnet-5-5"
    assert route.fallback_used is True
    rules_pos = route.motivo.index("regole=[lettura]")
    reserve_pos = route.motivo.index("riserva=claude-sonnet-5-5 (quota gemini-helium esaurita)")
    fallback_pos = route.motivo.index("fallback da=[claude-code (non installata)]")
    assert rules_pos < reserve_pos < fallback_pos


def test_both_primary_and_reserve_exhausted_skips_to_claude_code(app_config: AppConfig) -> None:
    registry = make_fake_registry()
    registry.register(
        FakeAdapter(
            "antigravity",
            exhausted_models=("gemini-4-neon", "claude-opus-5-5"),
            supported_models=_ANTIGRAVITY_MODELS_WITH_RESERVE,
        )
    )
    router = Router(app_config, registry)
    reqs = TaskRequirements(
        task_kind=TaskKind.CRITICAL,
        model_tier=ModelTier.CAPABLE,
        effort=EffortLevel.HIGH,
        read_only=False,
        matched_rules=("critico",),
    )

    routes = router.select_routes_for_requirements(reqs)
    assert routes[0].cli == "claude-code"
    assert routes[0].model == "opus"
    assert routes[0].fallback_used is True
    assert "antigravity (quota esaurita anche per la riserva claude-opus-5-5)" in routes[0].motivo
    assert "riserva=claude-opus-5-5" not in routes[0].motivo


def test_empty_reserve_keeps_legacy_quota_exhausted_behavior(app_config: AppConfig) -> None:
    clis = dict(app_config.clis)
    clis["antigravity"] = replace(
        clis["antigravity"],
        cheap_fallback_model="",
        default_fallback_model="",
        capable_fallback_model="",
        review_fallback_model="",
    )
    cfg = replace(app_config, clis=clis)

    registry = make_fake_registry()
    registry.register(
        FakeAdapter(
            "antigravity",
            exhausted_models=("gemini-helium",),
            supported_models=_ANTIGRAVITY_MODELS_WITH_RESERVE,
        )
    )
    router = Router(cfg, registry)

    route = router.route(RouteContext(prompt="Implementa salvataggio"))
    assert route.cli == "codex"
    assert route.fallback_used is True
    assert "antigravity (quota esaurita)" in route.motivo
    assert "quota esaurita anche per la riserva" not in route.motivo
    assert "riserva=" not in route.motivo


def test_available_primary_quota_keeps_identical_route(app_config: AppConfig) -> None:
    registry = make_fake_registry()
    registry.register(
        _AntigravityEffortFakeAdapter(
            "antigravity",
            exhausted_models=(),
            supported_models=_ANTIGRAVITY_MODELS_WITH_RESERVE,
        )
    )
    router = Router(app_config, registry)

    write_reqs = TaskRequirements(
        task_kind=TaskKind.CODE_WRITE,
        model_tier=ModelTier.DEFAULT,
        effort=EffortLevel.MEDIUM,
        read_only=False,
        matched_rules=("test",),
    )
    write_route = router.select_for_requirements(write_reqs)
    assert write_route.cli == "antigravity"
    assert write_route.model == "gemini-helium"
    assert write_route.effort == "medium"
    assert write_route.fallback_used is False
    assert write_route.motivo == "categoria=code_write | fascia=default | regole=[test]"

    critical_reqs = TaskRequirements(
        task_kind=TaskKind.CRITICAL,
        model_tier=ModelTier.CAPABLE,
        effort=EffortLevel.XHIGH,
        read_only=False,
        matched_rules=("critico",),
    )
    critical_route = router.select_for_requirements(critical_reqs)
    assert critical_route.cli == "antigravity"
    assert critical_route.model == "gemini-4-neon"
    assert critical_route.effort == "xhigh"
    assert critical_route.fallback_used is False
    assert "riserva=" not in critical_route.motivo
    assert "effort limitato:" not in critical_route.motivo


class _ThresholdFakeAdapter(_AntigravityEffortFakeAdapter):
    """Adattatore finto con quote per bucket (`gemini`, `3p`) e soglie per modello ed effort."""

    def __init__(
        self,
        cli_id: str,
        *,
        quotas: Mapping[str, float],
        thresholds: Mapping[str, float],
        min_fraction: float,
        supported_models: tuple[str, ...],
    ) -> None:
        super().__init__(cli_id, supported_models=supported_models)
        self._quotas = dict(quotas)
        self._thresholds = dict(thresholds)
        self._min_fraction = min_fraction
        self.quota_calls: list[tuple[str | None, str | None]] = []

    def quota_threshold(self, model: str, effort: str | None = None) -> float:
        return resolve_quota_threshold(model, effort, self._thresholds, self._min_fraction)

    def is_quota_exhausted(self, model: str | None = None, effort: str | None = None) -> bool:
        self.quota_calls.append((model, effort))
        if model is None:
            return any(fraction <= self._min_fraction for fraction in self._quotas.values())
        bucket = "gemini" if model.startswith("gemini") else "3p"
        return self._quotas[bucket] <= self.quota_threshold(model, effort)


def _threshold_router(
    app_config: AppConfig,
    *,
    gemini: float,
    third_party: float,
) -> tuple[Router, _ThresholdFakeAdapter]:
    """Router con Antigravity finta che usa le soglie predefinite del pacchetto."""
    cli_cfg = app_config.clis["antigravity"]
    adapter = _ThresholdFakeAdapter(
        "antigravity",
        quotas={"gemini": gemini, "3p": third_party},
        thresholds=cli_cfg.quota_thresholds,
        min_fraction=cli_cfg.min_quota_fraction,
        supported_models=_ANTIGRAVITY_MODELS_WITH_RESERVE,
    )
    registry = make_fake_registry()
    registry.register(adapter)
    return Router(app_config, registry), adapter


def _threshold_requirements(
    tier: ModelTier,
    effort: EffortLevel,
    task_kind: TaskKind = TaskKind.CRITICAL,
) -> TaskRequirements:
    return TaskRequirements(
        task_kind=task_kind,
        model_tier=tier,
        effort=effort,
        read_only=False,
        matched_rules=("soglie",),
    )


@pytest.mark.parametrize("effort", [EffortLevel.LOW, EffortLevel.MEDIUM])
def test_simple_task_stays_on_antigravity_when_quota_is_between_thresholds(
    app_config: AppConfig,
    effort: EffortLevel,
) -> None:
    router, adapter = _threshold_router(app_config, gemini=0.08, third_party=0.5)

    route = router.select_for_requirements(
        _threshold_requirements(ModelTier.DEFAULT, effort, TaskKind.CODE_WRITE)
    )
    assert route.cli == "antigravity"
    assert route.model == "gemini-helium"
    assert route.effort == effort.value
    assert route.fallback_used is False
    assert "riserva=" not in route.motivo
    assert adapter.quota_calls == [("gemini-helium", effort.value)]


def test_hard_task_moves_to_reserve_with_same_tier_and_effort(app_config: AppConfig) -> None:
    router, adapter = _threshold_router(app_config, gemini=0.08, third_party=0.5)

    route = router.select_for_requirements(
        _threshold_requirements(ModelTier.CAPABLE, EffortLevel.HIGH)
    )
    assert route.cli == "antigravity"
    assert route.model == "claude-opus-5-5"
    assert route.effort == "high"
    assert route.fallback_used is True
    assert (
        "riserva=claude-opus-5-5 (quota gemini-4-neon sotto la soglia 10% per effort high)"
        in route.motivo
    )
    assert adapter.quota_calls == [("gemini-4-neon", "high"), ("claude-opus-5-5", "high")]


def test_hard_task_moves_to_next_cli_when_reserve_is_also_below_threshold(
    app_config: AppConfig,
) -> None:
    router, adapter = _threshold_router(app_config, gemini=0.08, third_party=0.08)

    routes = router.select_routes_for_requirements(
        _threshold_requirements(ModelTier.CAPABLE, EffortLevel.HIGH)
    )
    assert routes[0].cli == "claude-code"
    assert routes[0].model == "opus"
    assert routes[0].effort == "high"
    assert routes[0].fallback_used is True
    assert (
        "antigravity (quota sotto la soglia 10% per gemini-4-neon/high, "
        "anche per la riserva claude-opus-5-5 (soglia 10%))"
    ) in routes[0].motivo
    assert adapter.quota_calls == [("gemini-4-neon", "high"), ("claude-opus-5-5", "high")]


def test_simple_task_moves_to_sonnet_reserve_when_quota_is_below_low_threshold(
    app_config: AppConfig,
) -> None:
    router, adapter = _threshold_router(app_config, gemini=0.04, third_party=0.5)

    route = router.select_for_requirements(
        _threshold_requirements(ModelTier.DEFAULT, EffortLevel.MEDIUM, TaskKind.CODE_WRITE)
    )
    assert route.cli == "antigravity"
    assert route.model == "claude-sonnet-5-5"
    assert route.effort == "medium"
    assert route.fallback_used is True
    assert (
        "riserva=claude-sonnet-5-5 (quota gemini-helium sotto la soglia 5% per effort medium)"
        in route.motivo
    )
    assert adapter.quota_calls == [("gemini-helium", "medium"), ("claude-sonnet-5-5", "medium")]


def test_quota_check_receives_effort_normalized_for_each_model(app_config: AppConfig) -> None:
    router, adapter = _threshold_router(app_config, gemini=0.08, third_party=0.5)

    route = router.select_for_requirements(
        _threshold_requirements(ModelTier.CAPABLE, EffortLevel.XHIGH)
    )
    assert route.model == "claude-opus-5-5"
    assert route.effort == "high"
    assert "effort limitato: xhigh -> high" in route.motivo
    # Il primario riceve l'effort del compito, la riserva quello normalizzato per claude-*.
    assert adapter.quota_calls == [("gemini-4-neon", "xhigh"), ("claude-opus-5-5", "high")]
