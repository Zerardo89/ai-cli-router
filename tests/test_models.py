"""Test per aggiornamento automatico modelli, cache, risoluzione e comando `models`."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ai_router import cli
from ai_router.config import (
    AppConfig,
    ClassifierProviderConfig,
    get_user_config_path,
    load_config,
    set_classifier_provider_model,
    set_cli_enabled,
    set_cli_model,
)
from ai_router.models import (
    ModelsCache,
    NewModelFamily,
    acknowledge_model_family,
    get_models_cache_path,
    load_models_cache,
    parse_model_catalog,
    parse_model_id,
    refresh_and_resolve_models,
    resolve_models,
    save_models_cache,
)
from ai_router.process import Invocation, ProcessResult
from ai_router.registry import AdapterRegistry, create_default_registry
from tests.conftest import CatalogFakeAdapter, FakeAdapter, make_fake_registry


def _make_catalog_registry(
    *,
    antigravity_catalog: tuple[str, ...] | None = (
        "gemini-helium",
        "gemini-4-neon",
    ),
    antigravity_available: bool = True,
) -> tuple[AdapterRegistry, CatalogFakeAdapter]:
    registry = AdapterRegistry()
    registry.register(
        FakeAdapter(
            "claude-code",
            supported_models=("claude-haiku-5-5", "sonnet", "opus"),
        )
    )
    registry.register(
        FakeAdapter(
            "codex",
            supported_models=("gpt-6-luna",),
        )
    )
    agy_adapter = CatalogFakeAdapter(
        "antigravity",
        catalog=antigravity_catalog,
        available=antigravity_available,
        supported_models=("gemini-helium", "gemini-4-neon"),
        extra_env={"AGY_CLI_DISABLE_AUTO_UPDATE": "true"},
        max_prompt_chars=30000,
    )
    registry.register(agy_adapter)
    return registry, agy_adapter


def test_parse_model_catalog_filters_invalid_strips_effort_and_preserves_order() -> None:
    raw = "\n".join(
        [
            "Fetching available models...",
            "",
            "riga senza tab",
            "\tsenza id",
            "id con spazi\tNon Valido",
            "---\tSeparatore",
            "gemini-4-neon-high\tGemini 4 Neon (High)",
            "gemini-4-neon-xhigh\tGemini 4 Neon (XHigh)",
            "gemini-4-carbon-low\tGemini 4 Carbon (Low)",
            "gemini-helium-medium\tGemini Helium (Medium)",
            "gemini-4-hydrogen-low\tGemini 4 Hydrogen (Low)",
            "gemini-pro-orchestrator-neon\tOrchestrator (Neon)",
            "gemini-pro-orchestrator\tOrchestrator",
            "claude-opus-5-5-high\tClaude Opus 5.5 (High)",
            "claude-opus-5-5-max\tClaude Opus 5.5 (Max)",
            "claude-sonnet-5-5-low\tClaude Sonnet 5.5 (Low)",
        ]
    )
    parsed = parse_model_catalog(raw)
    assert parsed == (
        "gemini-4-neon",
        "gemini-4-carbon",
        "gemini-helium",
        "gemini-4-hydrogen",
        "gemini-pro-orchestrator-neon",
        "gemini-pro-orchestrator",
        "claude-opus-5-5",
        "claude-sonnet-5-5",
    )


@pytest.mark.parametrize(
    ("model_id", "expected_family", "expected_version"),
    [
        ("gemini-4-hydrogen", "hydrogen", (4,)),
        ("gemini-4.5-helium", "helium", (4, 5)),
        ("gemini-helium", "helium", ()),
        ("gemini-pro-orchestrator", "pro-orchestrator", ()),
        ("gemini-pro-orchestrator-neon", "pro-orchestrator-neon", ()),
        ("claude-opus-5-5", "claude-opus", (5, 5)),
        ("claude-sonnet-5-5", "claude-sonnet", (5, 5)),
    ],
)
def test_parse_model_id_examples(
    model_id: str,
    expected_family: str,
    expected_version: tuple[int, ...],
) -> None:
    family, version = parse_model_id(model_id)
    assert family == expected_family
    assert version == expected_version


def test_parse_model_id_missing_version_is_lowest() -> None:
    _, v_none = parse_model_id("gemini-helium")
    _, v_zero = parse_model_id("gemini-0-helium")
    _, v_four = parse_model_id("gemini-4-helium")
    _, v_four_five = parse_model_id("gemini-4.5-helium")
    _, v_five = parse_model_id("gemini-5-helium")
    assert v_none < v_zero < v_four < v_four_five < v_five


def test_resolve_models_upgrades_same_family_to_highest_version(app_config: AppConfig) -> None:
    catalog = {
        "antigravity": (
            "gemini-helium",
            "gemini-4.5-helium",
            "gemini-4-neon",
            "gemini-4.5-neon",
            "gemini-5-neon",
            "claude-sonnet-5-5",
            "claude-opus-5-5",
        )
    }
    resolution = resolve_models(app_config, catalog)
    agy = resolution.config.clis["antigravity"]
    assert agy.cheap_model == "gemini-4.5-helium"
    assert agy.default_model == "gemini-4.5-helium"
    assert agy.capable_model == "gemini-5-neon"
    assert agy.review_model == "gemini-5-neon"
    assert resolution.config.classifier.providers[0] == ClassifierProviderConfig(
        cli="antigravity",
        model="gemini-4.5-helium",
    )
    assert len(resolution.updates) == 5
    assert resolution.new_families == ()
    assert resolution.new_models == ()


def test_resolve_models_missing_model_and_family_falls_back_to_resolved_default(
    app_config: AppConfig,
) -> None:
    clis = dict(app_config.clis)
    clis["antigravity"] = replace(
        clis["antigravity"],
        cheap_model="gemini-4-hydrogen",
        default_model="gemini-helium",
        capable_model="gemini-4-neon",
        review_model="gemini-4-neon",
    )
    providers = (
        ClassifierProviderConfig(cli="antigravity", model="gemini-4-hydrogen"),
        *app_config.classifier.providers[1:],
    )
    cfg = replace(
        app_config,
        clis=clis,
        classifier=replace(app_config.classifier, providers=providers),
    )

    resolution = resolve_models(
        cfg,
        {"antigravity": ("gemini-4.5-helium", "gemini-4-neon")},
    )
    agy = resolution.config.clis["antigravity"]
    assert agy.default_model == "gemini-4.5-helium"
    assert agy.cheap_model == "gemini-4.5-helium"
    assert agy.capable_model == "gemini-4-neon"
    assert agy.review_model == "gemini-4-neon"
    assert resolution.config.classifier.providers[0].model == "gemini-4.5-helium"


def test_resolve_models_keeps_configured_when_default_also_missing(app_config: AppConfig) -> None:
    clis = dict(app_config.clis)
    clis["antigravity"] = replace(
        clis["antigravity"],
        cheap_model="gemini-4-hydrogen",
        default_model="gemini-4-hydrogen",
        capable_model="gemini-4-neon",
        review_model="gemini-4-neon",
        cheap_fallback_model="",
        default_fallback_model="",
        capable_fallback_model="",
        review_fallback_model="",
    )
    cfg = replace(app_config, clis=clis)

    resolution = resolve_models(cfg, {"antigravity": ("gemini-4-carbon",)})
    agy = resolution.config.clis["antigravity"]
    assert agy.default_model == "gemini-4-hydrogen"
    assert agy.cheap_model == "gemini-4-hydrogen"
    assert agy.capable_model == "gemini-4-neon"
    assert agy.review_model == "gemini-4-neon"
    assert resolution.updates == ()


def test_resolve_models_reports_new_family_without_adopting_and_respects_ack(
    app_config: AppConfig,
) -> None:
    catalog = {
        "antigravity": (
            "gemini-helium",
            "gemini-4-neon",
            "claude-sonnet-5-5",
            "claude-opus-5-5",
            "gemini-5-nova",
            "gemini-6-nova",
        )
    }
    res1 = resolve_models(app_config, catalog)
    assert res1.updates == ()
    assert res1.config.clis["antigravity"] == app_config.clis["antigravity"]
    assert res1.new_families == (
        NewModelFamily(cli="antigravity", family="nova", model="gemini-6-nova"),
    )
    assert res1.new_models == ("gemini-6-nova",)

    ack_family, _ = acknowledge_model_family("Nova")
    assert ack_family == "nova"
    cache, is_corrupt = load_models_cache()
    assert not is_corrupt
    assert "nova" in cache.acknowledged_families

    res2 = resolve_models(app_config, catalog, acknowledged_families=cache.acknowledged_families)
    assert res2.new_families == ()
    assert res2.new_models == ()


def test_resolve_models_keeps_fallback_models_when_present_in_catalog(
    app_config: AppConfig,
) -> None:
    catalog = {
        "antigravity": (
            "gemini-helium",
            "gemini-4-neon",
            "claude-sonnet-5-5",
            "claude-opus-5-5",
        )
    }
    resolution = resolve_models(app_config, catalog)
    agy = resolution.config.clis["antigravity"]
    assert agy.cheap_fallback_model == "claude-sonnet-5-5"
    assert agy.default_fallback_model == "claude-sonnet-5-5"
    assert agy.capable_fallback_model == "claude-opus-5-5"
    assert agy.review_fallback_model == "claude-opus-5-5"
    assert resolution.updates == ()


def test_resolve_models_upgrades_fallback_models_in_same_family(app_config: AppConfig) -> None:
    catalog = {
        "antigravity": (
            "gemini-helium",
            "gemini-4-neon",
            "claude-sonnet-5-5",
            "claude-sonnet-5-6",
            "claude-opus-5-5",
        )
    }
    resolution = resolve_models(app_config, catalog)
    agy = resolution.config.clis["antigravity"]
    assert agy.cheap_fallback_model == "claude-sonnet-5-6"
    assert agy.default_fallback_model == "claude-sonnet-5-6"
    assert agy.capable_fallback_model == "claude-opus-5-5"
    assert agy.review_fallback_model == "claude-opus-5-5"
    assert resolution.updates == (
        "antigravity.cheap_fallback: claude-sonnet-5-5 -> claude-sonnet-5-6",
        "antigravity.default_fallback: claude-sonnet-5-5 -> claude-sonnet-5-6",
    )


def test_resolve_models_skips_missing_fallback_models_never_falling_back_to_gemini(
    app_config: AppConfig,
) -> None:
    catalog = {"antigravity": ("gemini-helium", "gemini-4-neon")}
    resolution = resolve_models(app_config, catalog)
    agy = resolution.config.clis["antigravity"]
    assert agy.cheap_fallback_model == ""
    assert agy.default_fallback_model == ""
    assert agy.capable_fallback_model == ""
    assert agy.review_fallback_model == ""
    assert resolution.updates == ()

    # Anche con una versione più vecchia in catalogo della stessa famiglia, la riserva è saltata
    clis = dict(app_config.clis)
    clis["antigravity"] = replace(
        clis["antigravity"],
        cheap_fallback_model="",
        default_fallback_model="claude-sonnet-5-6",
        capable_fallback_model="claude-opus-5-5",
        review_fallback_model="",
    )
    cfg_custom = replace(app_config, clis=clis)
    res_older = resolve_models(
        cfg_custom,
        {
            "antigravity": (
                "gemini-helium",
                "gemini-4-neon",
                "claude-sonnet-5-5",
                "claude-opus-5-5",
            )
        },
    )
    agy_older = res_older.config.clis["antigravity"]
    assert agy_older.cheap_fallback_model == ""
    assert agy_older.default_fallback_model == ""
    assert agy_older.capable_fallback_model == "claude-opus-5-5"
    assert agy_older.review_fallback_model == ""
    assert res_older.updates == ()


def test_resolve_models_keeps_fallback_models_without_catalog_or_auto_update_false(
    app_config: AppConfig,
) -> None:
    res_no_catalog = resolve_models(app_config, {})
    agy_no_cat = res_no_catalog.config.clis["antigravity"]
    assert agy_no_cat.cheap_fallback_model == "claude-sonnet-5-5"
    assert agy_no_cat.default_fallback_model == "claude-sonnet-5-5"
    assert agy_no_cat.capable_fallback_model == "claude-opus-5-5"
    assert agy_no_cat.review_fallback_model == "claude-opus-5-5"
    assert res_no_catalog.updates == ()

    cfg_no_auto = replace(app_config, models=replace(app_config.models, auto_update=False))
    res_no_auto = resolve_models(
        cfg_no_auto,
        {"antigravity": ("gemini-helium", "gemini-4-neon")},
    )
    agy_no_auto = res_no_auto.config.clis["antigravity"]
    assert agy_no_auto.cheap_fallback_model == "claude-sonnet-5-5"
    assert agy_no_auto.default_fallback_model == "claude-sonnet-5-5"
    assert agy_no_auto.capable_fallback_model == "claude-opus-5-5"
    assert agy_no_auto.review_fallback_model == "claude-opus-5-5"
    assert res_no_auto.updates == ()


def test_default_registry_includes_fallback_models_in_supported_models(
    app_config: AppConfig,
) -> None:
    registry = create_default_registry(app_config)
    agy = registry.get("antigravity")
    assert agy is not None
    assert agy.supported_models == (
        "gemini-helium",
        "gemini-4-neon",
        "claude-sonnet-5-5",
        "claude-opus-5-5",
    )
    claude = registry.get("claude-code")
    codex = registry.get("codex")
    assert claude is not None and "" not in claude.supported_models
    assert codex is not None and "" not in codex.supported_models


def test_injected_registry_sync_includes_resolved_fallback_models(
    temp_config_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    registry, agy = _make_catalog_registry(
        antigravity_catalog=(
            "gemini-helium",
            "gemini-4-neon",
            "claude-sonnet-5-6",
            "claude-opus-5-5",
        )
    )
    rc = cli.main(
        [
            "route",
            "--rules",
            "--json",
            "--no-log",
            "--config",
            str(temp_config_path),
            "Implementa una funzione di utilità",
        ],
        registry=registry,
    )
    assert rc == 0
    capsys.readouterr()
    assert "claude-sonnet-5-6" in agy.supported_models
    assert "claude-opus-5-5" in agy.supported_models
    assert "" not in agy.supported_models


def test_injected_registry_sync_omits_skipped_empty_fallback_models(
    temp_config_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    registry, agy = _make_catalog_registry(
        antigravity_catalog=("gemini-helium", "gemini-4-neon")
    )
    rc = cli.main(
        [
            "route",
            "--rules",
            "--json",
            "--no-log",
            "--config",
            str(temp_config_path),
            "Implementa una funzione di utilità",
        ],
        registry=registry,
    )
    assert rc == 0
    capsys.readouterr()
    assert "" not in agy.supported_models
    assert agy.supported_models == ("gemini-helium", "gemini-4-neon")


def test_cache_valid_expired_corrupt_and_future_date(app_config: AppConfig) -> None:
    now = datetime(2026, 12, 19, 20, 0, 0, tzinfo=UTC)
    cache_path = get_models_cache_path()

    # Cache valida entro 12 ore: nessuna lettura CLI
    save_models_cache(
        ModelsCache(
            fetched_at=now - timedelta(hours=3),
            catalogs={"antigravity": ("gemini-helium", "gemini-5-neon")},
        ),
        cache_path,
    )
    registry, agy = _make_catalog_registry(antigravity_catalog=("gemini-helium", "gemini-6-neon"))
    res_valid = refresh_and_resolve_models(app_config, registry, now=now)
    assert agy.list_models_calls == 0
    assert res_valid.config.clis["antigravity"].capable_model == "gemini-5-neon"

    # Cache scaduta (> 12 ore): rilegge
    res_expired = refresh_and_resolve_models(
        app_config,
        registry,
        now=now + timedelta(hours=10),
    )
    assert agy.list_models_calls == 1
    assert res_expired.config.clis["antigravity"].capable_model == "gemini-6-neon"

    # Cache corrotta: rilegge
    cache_path.write_text("{non-e-json", encoding="utf-8")
    res_corrupt = refresh_and_resolve_models(app_config, registry, now=now)
    assert agy.list_models_calls == 2
    assert res_corrupt.config.clis["antigravity"].capable_model == "gemini-6-neon"

    # Data nel futuro: rilegge
    save_models_cache(
        ModelsCache(
            fetched_at=now + timedelta(hours=2),
            catalogs={"antigravity": ("gemini-helium", "gemini-4-neon")},
        ),
        cache_path,
    )
    res_future = refresh_and_resolve_models(app_config, registry, now=now)
    assert agy.list_models_calls == 3
    assert res_future.config.clis["antigravity"].capable_model == "gemini-6-neon"


def test_failed_refresh_keeps_old_cache_and_waits_15_minutes(app_config: AppConfig) -> None:
    now = datetime(2026, 12, 19, 20, 0, 0, tzinfo=UTC)
    cache_path = get_models_cache_path()
    save_models_cache(
        ModelsCache(
            fetched_at=now - timedelta(hours=24),
            catalogs={"antigravity": ("gemini-helium", "gemini-5-neon")},
        ),
        cache_path,
    )

    should_fail = True

    def dynamic_catalog() -> tuple[str, ...] | None:
        if should_fail:
            return None
        return ("gemini-helium", "gemini-6-neon")

    registry = make_fake_registry()
    agy = CatalogFakeAdapter(
        "antigravity",
        catalog_fn=dynamic_catalog,
        supported_models=("gemini-helium", "gemini-4-neon"),
    )
    registry.register(agy)

    # Tentativo fallito: usa cache vecchia
    res1 = refresh_and_resolve_models(app_config, registry, now=now)
    assert agy.list_models_calls == 1
    assert res1.refresh_failed is True
    assert res1.config.clis["antigravity"].capable_model == "gemini-5-neon"

    # Dopo 5 minuti: in pausa (non riprova) e continua a usare la cache vecchia
    res2 = refresh_and_resolve_models(app_config, registry, now=now + timedelta(minutes=5))
    assert agy.list_models_calls == 1
    assert res2.config.clis["antigravity"].capable_model == "gemini-5-neon"

    # Dopo 16 minuti: riprova e aggiorna
    should_fail = False
    res3 = refresh_and_resolve_models(app_config, registry, now=now + timedelta(minutes=16))
    assert agy.list_models_calls == 2
    assert res3.refreshed is True
    assert res3.config.clis["antigravity"].capable_model == "gemini-6-neon"


def test_cache_write_error_warns_without_blocking(
    app_config: AppConfig,
    tmp_path: Path,
) -> None:
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("file", encoding="utf-8")
    bad_cache_path = blocker / "models.json"

    registry, agy = _make_catalog_registry(antigravity_catalog=("gemini-helium", "gemini-5-neon"))
    warn_stream = io.StringIO()
    res = refresh_and_resolve_models(
        app_config,
        registry,
        cache_path=bad_cache_path,
        warning_stream=warn_stream,
    )
    assert agy.list_models_calls == 1
    assert res.config.clis["antigravity"].capable_model == "gemini-5-neon"
    assert "Avviso: impossibile salvare la cache modelli" in warn_stream.getvalue()


def test_auto_update_false_skips_fetch_and_substitutions(app_config: AppConfig) -> None:
    cfg = replace(app_config, models=replace(app_config.models, auto_update=False))
    registry, agy = _make_catalog_registry(
        antigravity_catalog=("gemini-helium", "gemini-5-neon", "gemini-6-nova")
    )
    res = refresh_and_resolve_models(cfg, registry)
    assert agy.list_models_calls == 0
    assert res.config.clis["antigravity"].capable_model == "gemini-4-neon"
    assert res.updates == ()
    assert res.new_models == ()


def test_disabled_or_unavailable_cli_is_not_queried(app_config: AppConfig) -> None:
    clis_disabled = dict(app_config.clis)
    clis_disabled["antigravity"] = replace(clis_disabled["antigravity"], enabled=False)
    cfg_disabled = replace(app_config, clis=clis_disabled)

    reg1, agy1 = _make_catalog_registry(antigravity_catalog=("gemini-helium", "gemini-5-neon"))
    refresh_and_resolve_models(cfg_disabled, reg1)
    assert agy1.list_models_calls == 0

    reg2, agy2 = _make_catalog_registry(
        antigravity_catalog=("gemini-helium", "gemini-5-neon"),
        antigravity_available=False,
    )
    refresh_and_resolve_models(app_config, reg2)
    assert agy2.list_models_calls == 0


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_set_cli_model_preserves_bytes_and_handles_missing_section(
    tmp_path: Path,
    newline: str,
) -> None:
    cfg_path = tmp_path / "custom.toml"
    raw_content = (
        "# intestazione"
        + newline
        + "[general]"
        + newline
        + "log_prompt = false"
        + newline
        + newline
        + "[clis.antigravity]"
        + newline
        + '  default_model = "gemini-helium"  # commento'
        + newline
        + 'capable_model = "gemini-4-neon"'
        + newline
    )
    cfg_path.write_bytes(raw_content.encode("utf-8"))

    set_cli_model(cfg_path, "antigravity", "default", "gemini-4.5-helium")
    after = cfg_path.read_bytes()
    expected = raw_content.replace(
        '  default_model = "gemini-helium"  # commento',
        '  default_model = "gemini-4.5-helium"  # commento',
    )
    assert after == expected.encode("utf-8")

    # Sezione assente nel file: viene aggiunta usando lo stesso fine riga
    set_cli_model(cfg_path, "claude-code", "default", "opus")
    after_missing = cfg_path.read_bytes().decode("utf-8")
    assert f'[clis.claude-code]{newline}default_model = "opus"{newline}' in after_missing
    assert load_config(cfg_path).clis["claude-code"].default_model == "opus"


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_set_classifier_provider_model_writes_full_list_and_preserves_file(
    tmp_path: Path,
    newline: str,
) -> None:
    # Caso 1: file senza [[classifier.providers]]
    cfg_no_block = tmp_path / "no_providers.toml"
    raw1 = (
        "# file utente"
        + newline
        + "[clis.codex]"
        + newline
        + "enabled = false"
        + newline
    )
    cfg_no_block.write_bytes(raw1.encode("utf-8"))
    set_classifier_provider_model(cfg_no_block, "antigravity", "gemini-4-neon")
    text1 = cfg_no_block.read_bytes().decode("utf-8")
    assert text1.startswith(raw1)
    assert f"[[classifier.providers]]{newline}" in text1
    loaded1 = load_config(cfg_no_block)
    assert loaded1.classifier.providers == (
        ClassifierProviderConfig(cli="antigravity", model="gemini-4-neon"),
        ClassifierProviderConfig(cli="claude-code", model="claude-haiku-5-5"),
    )

    # Caso 2: file con [[classifier.providers]] esistenti in mezzo ad altre sezioni
    cfg_with_block = tmp_path / "with_providers.toml"
    raw2 = (
        "[classifier]"
        + newline
        + 'mode = "auto"'
        + newline
        + newline
        + "[[classifier.providers]]"
        + newline
        + 'cli = "antigravity"'
        + newline
        + 'model = "gemini-helium"'
        + newline
        + newline
        + "[[classifier.providers]]"
        + newline
        + 'cli = "claude-code"'
        + newline
        + 'model = "claude-haiku-5-5"'
        + newline
        + newline
        + "[clis.codex]"
        + newline
        + "enabled = false"
        + newline
    )
    cfg_with_block.write_bytes(raw2.encode("utf-8"))
    set_classifier_provider_model(cfg_with_block, "antigravity", "gemini-4-neon")
    text2 = cfg_with_block.read_bytes().decode("utf-8")
    assert text2.endswith(f"{newline}[clis.codex]{newline}enabled = false{newline}")
    assert "\r\n" in text2 if newline == "\r\n" else "\r\n" not in text2
    loaded2 = load_config(cfg_with_block)
    assert loaded2.classifier.providers == (
        ClassifierProviderConfig(cli="antigravity", model="gemini-4-neon"),
        ClassifierProviderConfig(cli="claude-code", model="claude-haiku-5-5"),
    )


def test_cli_models_commands_show_refresh_set_and_ack(
    temp_config_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    registry, agy = _make_catalog_registry(
        antigravity_catalog=("gemini-helium", "gemini-5-neon", "gemini-6-nova")
    )

    # `models --json`
    rc_show = cli.main(
        ["models", "--json", "--config", str(temp_config_path)],
        registry=registry,
    )
    assert rc_show == 0
    show_payload = json.loads(capsys.readouterr().out)
    assert show_payload["clis"]["antigravity"]["capable"] == "gemini-5-neon"
    assert show_payload["clis"]["antigravity"]["catalog"] == [
        "gemini-helium",
        "gemini-5-neon",
        "gemini-6-nova",
    ]
    assert show_payload["fetched_at"] is not None
    assert show_payload["new_models"] == ["gemini-6-nova"]
    assert any("gemini-5-neon" in item for item in show_payload["model_updates"])

    # `models` senza azione (testo leggibile)
    rc_human = cli.main(
        ["models", "--config", str(temp_config_path)],
        registry=registry,
    )
    assert rc_human == 0
    human_out = capsys.readouterr().out
    assert "Ultima lettura catalogo:" in human_out
    assert "gemini-5-neon" in human_out
    assert "nova" in human_out

    # `models refresh` riuscito
    rc_ref = cli.main(
        ["models", "refresh", "--config", str(temp_config_path)],
        registry=registry,
    )
    assert rc_ref == 0
    assert agy.list_models_calls == 2
    capsys.readouterr()

    # `models refresh` fallito -> codice 1
    failing_reg, _ = _make_catalog_registry(antigravity_catalog=None)
    rc_fail = cli.main(
        ["models", "refresh", "--config", str(temp_config_path)],
        registry=failing_reg,
    )
    assert rc_fail == 1
    assert "Errore:" in capsys.readouterr().err

    # `models set` con modello non presente nel catalogo -> rifiutato
    rc_bad_set = cli.main(
        [
            "models",
            "set",
            "antigravity",
            "default",
            "modello-inesistente",
            "--config",
            str(temp_config_path),
        ],
        registry=registry,
    )
    assert rc_bad_set == 1
    assert "non presente nel catalogo" in capsys.readouterr().err

    # `models set` con modello valido -> salvato
    rc_good_set = cli.main(
        [
            "models",
            "set",
            "antigravity",
            "default",
            "gemini-5-neon",
            "--config",
            str(temp_config_path),
        ],
        registry=registry,
    )
    assert rc_good_set == 0
    assert load_config(temp_config_path).clis["antigravity"].default_model == "gemini-5-neon"
    capsys.readouterr()

    # `models set` classifier senza --config -> crea ~/.ai-router/config.toml
    rc_cls_set = cli.main(
        ["models", "set", "antigravity", "classifier", "gemini-5-neon"],
        registry=registry,
    )
    assert rc_cls_set == 0
    assert get_user_config_path().is_file()
    assert load_config().classifier.providers[0].model == "gemini-5-neon"
    capsys.readouterr()

    # `models set` per CLI senza catalogo -> accettato
    rc_claude_set = cli.main(
        ["models", "set", "claude-code", "default", "opus", "--config", str(temp_config_path)],
        registry=registry,
    )
    assert rc_claude_set == 0
    assert load_config(temp_config_path).clis["claude-code"].default_model == "opus"
    capsys.readouterr()

    # `models ack nova` -> non viene più segnalata
    rc_ack = cli.main(["models", "ack", "nova", "--config", str(temp_config_path)])
    assert rc_ack == 0
    capsys.readouterr()

    rc_after_ack = cli.main(
        ["models", "--json", "--config", str(temp_config_path)],
        registry=registry,
    )
    assert rc_after_ack == 0
    after_payload = json.loads(capsys.readouterr().out)
    assert after_payload["new_models"] == []


def test_cli_route_json_and_stderr_include_model_updates_and_new_models(
    temp_config_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    registry, _ = _make_catalog_registry(
        antigravity_catalog=("gemini-helium", "gemini-5-neon", "gemini-6-nova")
    )

    rc = cli.main(
        [
            "route",
            "--rules",
            "--json",
            "--no-log",
            "--config",
            str(temp_config_path),
            "Modifica schema autenticazione del database",
        ],
        registry=registry,
    )
    assert rc == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["cli"] == "antigravity"
    assert payload["model"] == "gemini-5-neon"
    assert "antigravity.capable: gemini-4-neon -> gemini-5-neon" in payload["model_updates"]
    assert payload["new_models"] == ["gemini-6-nova"]

    err_lines = [line for line in captured.err.splitlines() if line.strip()]
    assert any("gemini-4-neon -> gemini-5-neon" in line for line in err_lines)
    assert any("nova" in line and "gemini-6-nova" in line for line in err_lines)


def test_cli_run_and_status_use_resolved_models_without_rebuilding_registry(
    temp_config_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    registry, _ = _make_catalog_registry(
        antigravity_catalog=("gemini-helium", "gemini-5-neon")
    )
    seen_argv: list[list[str]] = []

    def fake_runner(invocation: Invocation, **_kwargs: object) -> ProcessResult:
        seen_argv.append(list(invocation.argv))
        return ProcessResult(
            returncode=0,
            started=True,
            timed_out=False,
            stdout_tail="ok",
            stderr_tail="",
        )

    rc_run = cli.main(
        [
            "run",
            "--rules",
            "--no-log",
            "--config",
            str(temp_config_path),
            "Modifica schema autenticazione del database",
        ],
        registry=registry,
        runner=fake_runner,
    )
    assert rc_run == 0
    assert seen_argv
    assert "gemini-5-neon" in seen_argv[0]
    capsys.readouterr()

    set_cli_enabled(temp_config_path, "codex", enabled=False)
    rc_status = cli.main(
        ["status", "--json", "--config", str(temp_config_path)],
        registry=registry,
    )
    assert rc_status == 0
    captured = capsys.readouterr()
    rows = json.loads(captured.out)
    assert any(row["cli"] == "antigravity" for row in rows)
    assert "gemini-4-neon -> gemini-5-neon" in captured.err


@pytest.mark.parametrize(
    "module_name",
    [
        "ai_router",
        "ai_router.models",
        "ai_router.model_ids",
        "ai_router.adapters.antigravity",
        "ai_router.planner",
        "ai_router.setup_wizard",
        "ai_router.cli",
    ],
)
def test_standalone_module_import_has_no_circular_dependency(module_name: str) -> None:
    repo_root = Path(__file__).resolve().parent.parent
    env = dict(os.environ)
    existing_pythonpath = env.get("PYTHONPATH")
    env["PYTHONPATH"] = (
        f"{repo_root}{os.pathsep}{existing_pythonpath}"
        if existing_pythonpath
        else str(repo_root)
    )
    completed = subprocess.run(
        [sys.executable, "-c", f"import {module_name}"],
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=15,
    )
    assert completed.returncode == 0, completed.stderr
