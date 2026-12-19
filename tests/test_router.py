"""Test per Router: routes(), classificazione singola, quota, limiti e fallback."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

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
        def is_quota_exhausted(self, model: str | None = None) -> bool:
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
