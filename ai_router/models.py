"""Gestione catalogo modelli, cache locale, aggiornamento automatico e rilevamento novità."""

from __future__ import annotations

import contextlib
import json
import os
import sys
import tempfile
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, TextIO

from ai_router.adapters.base import CliAdapter
from ai_router.config import AppConfig, ClassifierProviderConfig, get_user_data_dir
from ai_router.model_ids import parse_model_catalog, parse_model_id, strip_effort_suffix

if TYPE_CHECKING:
    from ai_router.registry import AdapterRegistry

MODELS_CACHE_FILENAME = "models.json"
RETRY_COOLDOWN_MINUTES = 15

__all__ = [
    "MODELS_CACHE_FILENAME",
    "RETRY_COOLDOWN_MINUTES",
    "ModelResolution",
    "ModelsCache",
    "NewModelFamily",
    "acknowledge_model_family",
    "adapter_supports_catalog",
    "get_catalog_for_cli",
    "get_models_cache_path",
    "is_cache_refresh_needed",
    "load_models_cache",
    "parse_model_catalog",
    "parse_model_id",
    "refresh_and_resolve_models",
    "resolve_models",
    "save_models_cache",
    "strip_effort_suffix",
    "try_save_models_cache",
]


@dataclass(frozen=True)
class NewModelFamily:
    """Nuova famiglia di modelli rilevata in un catalogo CLI."""

    cli: str
    family: str
    model: str


@dataclass(frozen=True)
class ModelsCache:
    """Contenuto persistente della cache `~/.ai-router/models.json`."""

    fetched_at: datetime | None = None
    failed_at: datetime | None = None
    catalogs: dict[str, tuple[str, ...]] = field(default_factory=dict)
    acknowledged_families: tuple[str, ...] = ()


@dataclass(frozen=True)
class ModelResolution:
    """Esito della risoluzione dei modelli configurati rispetto ai cataloghi noti."""

    config: AppConfig
    updates: tuple[str, ...] = ()
    new_families: tuple[NewModelFamily, ...] = ()
    catalogs: dict[str, tuple[str, ...]] = field(default_factory=dict)
    fetched_at: datetime | None = None
    refreshed: bool = False
    refresh_failed: bool = False

    @property
    def new_models(self) -> tuple[str, ...]:
        """Restituisce gli id base dei modelli appartenenti a famiglie nuove."""
        return tuple(dict.fromkeys(item.model for item in self.new_families))


def _resolve_single_model(
    configured_model: str,
    *,
    catalog_set: set[str],
    best_by_family: Mapping[str, tuple[tuple[int, ...], str]],
    resolved_default: str | None,
) -> str:
    family, version = parse_model_id(configured_model)
    best_entry = best_by_family.get(family) if family else None
    if best_entry is not None:
        best_version, best_model = best_entry
        if best_version > version:
            return best_model
        return configured_model

    if configured_model in catalog_set:
        return configured_model

    if resolved_default is not None and resolved_default in catalog_set:
        return resolved_default
    return configured_model


def _resolve_fallback_model(
    configured_model: str,
    *,
    catalog_set: set[str],
    best_by_family: Mapping[str, tuple[tuple[int, ...], str]],
) -> str:
    if not configured_model:
        return ""

    family, version = parse_model_id(configured_model)
    best_entry = best_by_family.get(family) if family else None
    if best_entry is not None:
        best_version, best_model = best_entry
        if best_version > version:
            return best_model

    if configured_model in catalog_set:
        return configured_model

    return ""


def resolve_models(
    config: AppConfig,
    catalogs: Mapping[str, Sequence[str]],
    *,
    acknowledged_families: Collection[str] = (),
) -> ModelResolution:
    """Risolve in modo puro i modelli configurati rispetto ai cataloghi noti."""
    normalized_catalogs: dict[str, tuple[str, ...]] = {
        cli_id: tuple(dict.fromkeys(m.strip() for m in items if m.strip()))
        for cli_id, items in catalogs.items()
    }
    if not config.models.auto_update:
        return ModelResolution(config=config, catalogs=normalized_catalogs)

    known_set = {
        item.strip().lower() for item in config.models.known_families if item.strip()
    } | {item.strip().lower() for item in acknowledged_families if item.strip()}

    new_clis = dict(config.clis)
    updates: list[str] = []
    new_families: list[NewModelFamily] = []
    resolved_defaults_by_cli: dict[str, str] = {}
    catalog_index_by_cli: dict[str, tuple[set[str], dict[str, tuple[tuple[int, ...], str]]]] = {}

    for cli_id, cli_cfg in config.clis.items():
        if not cli_cfg.enabled:
            continue
        catalog = normalized_catalogs.get(cli_id, ())
        if not catalog:
            continue

        catalog_set = set(catalog)
        best_by_family: dict[str, tuple[tuple[int, ...], str]] = {}
        family_order: list[str] = []
        for model_id in catalog:
            family, version = parse_model_id(model_id)
            if not family:
                continue
            if family not in best_by_family:
                best_by_family[family] = (version, model_id)
                family_order.append(family)
            else:
                prev_version, _prev_model = best_by_family[family]
                if version > prev_version:
                    best_by_family[family] = (version, model_id)

        resolved_default = _resolve_single_model(
            cli_cfg.default_model,
            catalog_set=catalog_set,
            best_by_family=best_by_family,
            resolved_default=None,
        )
        resolved_cheap = _resolve_single_model(
            cli_cfg.cheap_model,
            catalog_set=catalog_set,
            best_by_family=best_by_family,
            resolved_default=resolved_default,
        )
        resolved_capable = _resolve_single_model(
            cli_cfg.capable_model,
            catalog_set=catalog_set,
            best_by_family=best_by_family,
            resolved_default=resolved_default,
        )
        resolved_review = _resolve_single_model(
            cli_cfg.review_model,
            catalog_set=catalog_set,
            best_by_family=best_by_family,
            resolved_default=resolved_default,
        )

        resolved_cheap_fallback = _resolve_fallback_model(
            cli_cfg.cheap_fallback_model,
            catalog_set=catalog_set,
            best_by_family=best_by_family,
        )
        resolved_default_fallback = _resolve_fallback_model(
            cli_cfg.default_fallback_model,
            catalog_set=catalog_set,
            best_by_family=best_by_family,
        )
        resolved_capable_fallback = _resolve_fallback_model(
            cli_cfg.capable_fallback_model,
            catalog_set=catalog_set,
            best_by_family=best_by_family,
        )
        resolved_review_fallback = _resolve_fallback_model(
            cli_cfg.review_fallback_model,
            catalog_set=catalog_set,
            best_by_family=best_by_family,
        )

        for tier_name, old_val, new_val in (
            ("cheap", cli_cfg.cheap_model, resolved_cheap),
            ("default", cli_cfg.default_model, resolved_default),
            ("capable", cli_cfg.capable_model, resolved_capable),
            ("review", cli_cfg.review_model, resolved_review),
        ):
            if new_val != old_val:
                updates.append(f"{cli_id}.{tier_name}: {old_val} -> {new_val}")

        for tier_name, old_val, new_val in (
            ("cheap_fallback", cli_cfg.cheap_fallback_model, resolved_cheap_fallback),
            ("default_fallback", cli_cfg.default_fallback_model, resolved_default_fallback),
            ("capable_fallback", cli_cfg.capable_fallback_model, resolved_capable_fallback),
            ("review_fallback", cli_cfg.review_fallback_model, resolved_review_fallback),
        ):
            if new_val and new_val != old_val:
                updates.append(f"{cli_id}.{tier_name}: {old_val} -> {new_val}")

        new_clis[cli_id] = replace(
            cli_cfg,
            cheap_model=resolved_cheap,
            default_model=resolved_default,
            capable_model=resolved_capable,
            review_model=resolved_review,
            cheap_fallback_model=resolved_cheap_fallback,
            default_fallback_model=resolved_default_fallback,
            capable_fallback_model=resolved_capable_fallback,
            review_fallback_model=resolved_review_fallback,
        )
        resolved_defaults_by_cli[cli_id] = resolved_default
        catalog_index_by_cli[cli_id] = (catalog_set, best_by_family)

        for family in family_order:
            if family not in known_set:
                _best_ver, best_model = best_by_family[family]
                new_families.append(NewModelFamily(cli=cli_id, family=family, model=best_model))

    new_providers: list[ClassifierProviderConfig] = []
    providers_changed = False
    for provider in config.classifier.providers:
        cli_index = catalog_index_by_cli.get(provider.cli)
        if cli_index is None:
            new_providers.append(provider)
            continue
        c_set, b_by_fam = cli_index
        resolved_provider_model = _resolve_single_model(
            provider.model,
            catalog_set=c_set,
            best_by_family=b_by_fam,
            resolved_default=resolved_defaults_by_cli.get(provider.cli),
        )
        if resolved_provider_model != provider.model:
            updates.append(
                f"classifier.{provider.cli}: {provider.model} -> {resolved_provider_model}"
            )
            new_providers.append(replace(provider, model=resolved_provider_model))
            providers_changed = True
        else:
            new_providers.append(provider)

    new_classifier = (
        replace(config.classifier, providers=tuple(new_providers))
        if providers_changed
        else config.classifier
    )
    resolved_config = replace(config, clis=new_clis, classifier=new_classifier)

    return ModelResolution(
        config=resolved_config,
        updates=tuple(updates),
        new_families=tuple(new_families),
        catalogs=normalized_catalogs,
    )


def get_models_cache_path() -> Path:
    """Restituisce il percorso della cache modelli (`~/.ai-router/models.json`)."""
    return get_user_data_dir() / MODELS_CACHE_FILENAME


def _parse_utc_timestamp(raw: object) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        parsed = datetime.fromisoformat(raw.strip())
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _format_utc_timestamp(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(UTC).isoformat(timespec="seconds")


def load_models_cache(cache_path: Path | None = None) -> tuple[ModelsCache, bool]:
    """Carica la cache modelli restituendo `(cache, is_corrupt)`."""
    target = cache_path if cache_path is not None else get_models_cache_path()
    if not target.exists():
        return ModelsCache(), False

    try:
        raw_text = target.read_bytes().decode("utf-8")
        data = json.loads(raw_text)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return ModelsCache(), True

    if not isinstance(data, dict):
        return ModelsCache(), True

    is_corrupt = False

    fetched_at: datetime | None = None
    raw_fetched = data.get("fetched_at")
    if raw_fetched is not None:
        fetched_at = _parse_utc_timestamp(raw_fetched)
        if fetched_at is None:
            is_corrupt = True

    failed_at: datetime | None = None
    raw_failed = data.get("failed_at")
    if raw_failed is not None:
        failed_at = _parse_utc_timestamp(raw_failed)

    catalogs: dict[str, tuple[str, ...]] = {}
    raw_catalogs = data.get("catalogs")
    if raw_catalogs is not None:
        if isinstance(raw_catalogs, dict):
            for cli_id, raw_items in raw_catalogs.items():
                if not isinstance(cli_id, str) or not isinstance(raw_items, list):
                    is_corrupt = True
                    continue
                cleaned_items: list[str] = []
                valid_items = True
                for item in raw_items:
                    if not isinstance(item, str):
                        valid_items = False
                        break
                    stripped = item.strip()
                    if stripped and stripped not in cleaned_items:
                        cleaned_items.append(stripped)
                if valid_items:
                    catalogs[cli_id] = tuple(cleaned_items)
                else:
                    is_corrupt = True
        else:
            is_corrupt = True

    acknowledged_families: tuple[str, ...] = ()
    raw_ack = data.get("acknowledged_families")
    if raw_ack is not None:
        if isinstance(raw_ack, list):
            ack_items: list[str] = []
            valid_ack = True
            for item in raw_ack:
                if not isinstance(item, str):
                    valid_ack = False
                    break
                stripped = item.strip().lower()
                if stripped and stripped not in ack_items:
                    ack_items.append(stripped)
            if valid_ack:
                acknowledged_families = tuple(ack_items)
            else:
                is_corrupt = True
        else:
            is_corrupt = True

    cache = ModelsCache(
        fetched_at=fetched_at,
        failed_at=failed_at,
        catalogs=catalogs,
        acknowledged_families=acknowledged_families,
    )
    return cache, is_corrupt


def _atomic_write_json(path: Path, payload: Mapping[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw_bytes = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(raw_bytes)
            handle.flush()
        os.replace(tmp_path, path)
    except OSError:
        if tmp_path is not None:
            with contextlib.suppress(OSError):
                tmp_path.unlink(missing_ok=True)
        raise


def save_models_cache(cache: ModelsCache, cache_path: Path | None = None) -> Path:
    """Salva atomicamente la cache modelli su disco."""
    target = cache_path if cache_path is not None else get_models_cache_path()
    payload: dict[str, object] = {
        "fetched_at": _format_utc_timestamp(cache.fetched_at),
        "failed_at": _format_utc_timestamp(cache.failed_at),
        "catalogs": {cli_id: list(items) for cli_id, items in cache.catalogs.items()},
        "acknowledged_families": list(cache.acknowledged_families),
    }
    _atomic_write_json(target, payload)
    return target


def try_save_models_cache(
    cache: ModelsCache,
    cache_path: Path | None = None,
    *,
    warning_stream: TextIO | None = None,
) -> bool:
    """Salva la cache emettendo un avviso su stderr in caso di errore senza bloccare."""
    target = cache_path if cache_path is not None else get_models_cache_path()
    try:
        save_models_cache(cache, target)
    except OSError as exc:
        err_stream = warning_stream if warning_stream is not None else sys.stderr
        print(
            f"Avviso: impossibile salvare la cache modelli '{target}': {exc}",
            file=err_stream,
        )
        return False
    return True


def acknowledge_model_family(
    family: str,
    cache_path: Path | None = None,
) -> tuple[str, Path]:
    """Registra una famiglia di modelli come confermata nella cache locale."""
    cleaned = family.strip().lower()
    if not cleaned:
        raise ValueError("Il nome della famiglia non può essere vuoto.")

    cache, is_corrupt = load_models_cache(cache_path)
    base_cache = ModelsCache() if is_corrupt else cache
    ack_list = list(base_cache.acknowledged_families)
    if cleaned not in ack_list:
        ack_list.append(cleaned)
    updated_cache = replace(base_cache, acknowledged_families=tuple(ack_list))
    written_path = save_models_cache(updated_cache, cache_path)
    return cleaned, written_path


def adapter_supports_catalog(adapter: CliAdapter) -> bool:
    """Indica se l'adattatore implementa la lettura del catalogo modelli."""
    return (
        type(adapter).list_models is not CliAdapter.list_models
        or "list_models" in adapter.__dict__
    )


def is_cache_refresh_needed(
    cache: ModelsCache,
    *,
    is_corrupt: bool,
    refresh_hours: int,
    now: datetime,
) -> bool:
    """Determina se occorre rileggere il catalogo rispettando scadenza e pausa errori."""
    current = now.astimezone(UTC)
    if not is_corrupt and cache.failed_at is not None:
        since_failure = current - cache.failed_at
        if timedelta(0) <= since_failure < timedelta(minutes=RETRY_COOLDOWN_MINUTES):
            return False

    if is_corrupt or cache.fetched_at is None:
        return True

    elapsed = current - cache.fetched_at
    if elapsed < timedelta(0):
        return True
    return elapsed >= timedelta(hours=refresh_hours)


def refresh_and_resolve_models(
    config: AppConfig,
    registry: AdapterRegistry,
    *,
    force_refresh: bool = False,
    cache_path: Path | None = None,
    now: datetime | None = None,
    warning_stream: TextIO | None = None,
) -> ModelResolution:
    """Aggiorna la cache se necessario e risolve i modelli per le CLI attive."""
    current_time = now.astimezone(UTC) if now is not None else datetime.now(tz=UTC)

    if not config.models.auto_update and not force_refresh:
        return ModelResolution(config=config)

    queryable_adapters: list[tuple[str, CliAdapter]] = []
    for cli_id, cli_cfg in config.clis.items():
        if not cli_cfg.enabled:
            continue
        adapter = registry.get(cli_id)
        if adapter is None or not adapter_supports_catalog(adapter):
            continue
        if not adapter.is_available():
            continue
        queryable_adapters.append((cli_id, adapter))

    cache, is_corrupt = load_models_cache(cache_path)
    need_refresh = force_refresh or is_cache_refresh_needed(
        cache,
        is_corrupt=is_corrupt,
        refresh_hours=config.models.refresh_hours,
        now=current_time,
    )

    refreshed = False
    refresh_failed = False

    if need_refresh and queryable_adapters:
        new_catalogs = dict(cache.catalogs)
        any_succeeded = False
        any_failed = False
        for cli_id, adapter in queryable_adapters:
            fetched = adapter.list_models()
            if fetched:
                new_catalogs[cli_id] = tuple(dict.fromkeys(fetched))
                any_succeeded = True
            else:
                any_failed = True

        if any_succeeded and not any_failed:
            updated_cache = ModelsCache(
                fetched_at=current_time,
                failed_at=None,
                catalogs=new_catalogs,
                acknowledged_families=cache.acknowledged_families,
            )
        elif any_succeeded and any_failed:
            updated_cache = ModelsCache(
                fetched_at=current_time,
                failed_at=current_time,
                catalogs=new_catalogs,
                acknowledged_families=cache.acknowledged_families,
            )
        else:
            kept_fetched_at = (
                cache.fetched_at
                if (
                    not is_corrupt
                    and cache.fetched_at is not None
                    and cache.fetched_at <= current_time
                )
                else None
            )
            updated_cache = ModelsCache(
                fetched_at=kept_fetched_at,
                failed_at=current_time,
                catalogs=new_catalogs,
                acknowledged_families=cache.acknowledged_families,
            )

        try_save_models_cache(updated_cache, cache_path, warning_stream=warning_stream)
        cache = updated_cache
        refreshed = any_succeeded
        refresh_failed = any_failed
    elif force_refresh and not queryable_adapters:
        refresh_failed = True

    resolved = resolve_models(
        config,
        cache.catalogs,
        acknowledged_families=cache.acknowledged_families,
    )
    return replace(
        resolved,
        catalogs=dict(cache.catalogs),
        fetched_at=cache.fetched_at,
        refreshed=refreshed,
        refresh_failed=refresh_failed,
    )


def get_catalog_for_cli(
    config: AppConfig,
    registry: AdapterRegistry,
    cli_id: str,
    *,
    cache_path: Path | None = None,
    now: datetime | None = None,
    warning_stream: TextIO | None = None,
) -> tuple[str, ...] | None:
    """Restituisce il catalogo noto per `cli_id` o None se la CLI non ha catalogo."""
    adapter = registry.get(cli_id)
    has_capability = adapter is not None and adapter_supports_catalog(adapter)

    if not has_capability:
        cache, is_corrupt = load_models_cache(cache_path)
        cached = cache.catalogs.get(cli_id)
        if not is_corrupt and cached:
            return cached
        return None

    cli_cfg = config.clis.get(cli_id)
    if (
        config.models.auto_update
        and cli_cfg is not None
        and cli_cfg.enabled
        and adapter is not None
        and adapter.is_available()
    ):
        resolution = refresh_and_resolve_models(
            config,
            registry,
            cache_path=cache_path,
            now=now,
            warning_stream=warning_stream,
        )
        catalog = resolution.catalogs.get(cli_id)
        return catalog or ()

    cache, is_corrupt = load_models_cache(cache_path)
    cached = cache.catalogs.get(cli_id)
    if not is_corrupt and cached:
        return cached
    return None
