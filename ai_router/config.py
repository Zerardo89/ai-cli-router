"""Lettura, fusione e aggiornamento atomico della configurazione TOML di ai-router."""

from __future__ import annotations

import contextlib
import importlib.resources
import json
import os
import re
import tempfile
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ai_router.adapters.base import ALLOWED_EFFORTS
from ai_router.process import DEFAULT_TIMEOUT_SECONDS


class ConfigError(Exception):
    """Errore di caricamento o modifica della configurazione."""


@dataclass(frozen=True)
class GeneralConfig:
    """Impostazioni generali del router."""

    default_cwd: str = "."
    log_path: str = "logs/decisions.jsonl"
    prompt_preview_chars: int = 160
    log_prompt: bool = False


@dataclass(frozen=True)
class ClassifierProviderConfig:
    """Provider AI utilizzabile dal classificatore automatico."""

    cli: str
    model: str


DEFAULT_KNOWN_FAMILIES: tuple[str, ...] = (
    "neon",
    "carbon",
    "hydrogen",
    "helium",
    "pro-orchestrator",
    "pro-orchestrator-neon",
    "claude-opus",
    "claude-sonnet",
)


@dataclass(frozen=True)
class ClassifierConfig:
    """Modalità, provider, soglie e regole per il classificatore."""

    mode: str = "auto"
    provider_timeout_seconds: int = 45
    providers: tuple[ClassifierProviderConfig, ...] = (
        ClassifierProviderConfig(cli="antigravity", model="gemini-helium"),
        ClassifierProviderConfig(cli="claude-code", model="claude-haiku-5-5"),
    )
    long_prompt_chars: int = 600
    many_files_threshold: int = 4
    read_only_if_question: bool = True
    max_prompt_head_chars: int = 4000
    max_prompt_tail_chars: int = 1000
    read_only_keywords: tuple[str, ...] = ()
    code_write_stems: tuple[str, ...] = ()
    code_write_keywords: tuple[str, ...] = ()
    review_keywords: tuple[str, ...] = ()
    critical_keywords: tuple[str, ...] = ()
    coordination_keywords: tuple[str, ...] = ()


@dataclass(frozen=True)
class RoutingConfig:
    """Preferenze di instradamento per categoria di richiesta."""

    read_only_clis: tuple[str, ...] = ("claude-code", "codex", "antigravity")
    code_write_clis: tuple[str, ...] = ("antigravity", "codex", "claude-code")
    critical_clis: tuple[str, ...] = ("antigravity", "claude-code", "codex")
    review_clis: tuple[str, ...] = ("antigravity", "claude-code", "codex")
    coordination_clis: tuple[str, ...] = ("claude-code", "codex", "antigravity")
    review_mode: str = "antigravity"
    safe_write_fallback_patterns: tuple[str, ...] = ()


@dataclass(frozen=True)
class CliConfig:
    """Configurazione di una singola CLI AI."""

    id: str
    enabled: bool
    executable: str
    default_model: str
    cheap_model: str
    capable_model: str
    review_model: str
    effort_supported: bool = True
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS
    min_quota_fraction: float = 0.05
    quota_thresholds: dict[str, float] = field(default_factory=dict)
    cheap_fallback_model: str = ""
    default_fallback_model: str = ""
    capable_fallback_model: str = ""
    review_fallback_model: str = ""


@dataclass(frozen=True)
class ModelsConfig:
    """Impostazioni per aggiornamento automatico e rilevamento nuovi modelli."""

    auto_update: bool = True
    refresh_hours: int = 12
    known_families: tuple[str, ...] = DEFAULT_KNOWN_FAMILIES


@dataclass(frozen=True)
class PlanningConfig:
    """Impostazioni per i comandi di pianificazione (`brief` e `plan`)."""

    clis: tuple[str, ...] = ("antigravity", "claude-code", "codex")
    brief_effort: str = "medium"
    plan_effort: str = "high"
    max_questions: int = 5
    timeout_seconds: int = 900


@dataclass(frozen=True)
class AppConfig:
    """Configurazione completa di ai-router."""

    general: GeneralConfig
    classifier: ClassifierConfig
    routing: RoutingConfig
    clis: dict[str, CliConfig]
    models: ModelsConfig = field(default_factory=ModelsConfig)
    planning: PlanningConfig = field(default_factory=PlanningConfig)


def get_user_config_path() -> Path:
    """Restituisce il percorso predefinito della configurazione utente."""
    return Path.home() / ".ai-router" / "config.toml"


def get_user_data_dir() -> Path:
    """Restituisce la directory `~/.ai-router` per config e registri relativi."""
    return Path.home() / ".ai-router"


def _package_default_config_path() -> Path:
    return Path(__file__).resolve().parent / "default_config.toml"


def _read_default_config_text() -> str:
    try:
        resource = importlib.resources.files("ai_router").joinpath("default_config.toml")
        return resource.read_text(encoding="utf-8")
    except (FileNotFoundError, ModuleNotFoundError, OSError):
        fallback = _package_default_config_path()
        try:
            return fallback.read_text(encoding="utf-8")
        except OSError as exc:
            raise ConfigError(
                f"Impossibile leggere la configurazione predefinita '{fallback}': {exc}"
            ) from exc


def find_config_path(explicit_path: str | Path | None = None) -> Path | None:
    """Individua la configurazione esterna secondo l'ordine di sicurezza (mai cwd).

    Ordine: `--config`, variabile `AI_ROUTER_CONFIG`, `~/.ai-router/config.toml`.
    Restituisce None se nessuno esiste e va usato il predefinito del pacchetto.
    """
    if explicit_path is not None:
        return Path(explicit_path)

    env_path = os.environ.get("AI_ROUTER_CONFIG")
    if env_path:
        return Path(env_path)

    user_path = get_user_config_path()
    if user_path.is_file():
        return user_path

    return None


def _deep_merge_dicts(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = dict(base)
    for key, value in override.items():
        existing = merged.get(key)
        if isinstance(existing, dict) and isinstance(value, dict):
            merged[key] = _deep_merge_dicts(existing, value)
        else:
            merged[key] = value
    return merged


def _expect_table(data: Mapping[str, Any], key: str) -> dict[str, Any]:
    raw = data.get(key)
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ConfigError(f"La sezione [{key}] deve essere una tabella TOML.")
    return dict(raw)


def _expect_str(data: Mapping[str, Any], key: str, default: str) -> str:
    raw = data.get(key, default)
    if not isinstance(raw, str):
        raise ConfigError(f"Il campo '{key}' deve essere una stringa.")
    return raw


def _expect_int(data: Mapping[str, Any], key: str, default: int) -> int:
    raw = data.get(key, default)
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ConfigError(f"Il campo '{key}' deve essere un intero.")
    return raw


def _expect_float(data: Mapping[str, Any], key: str, default: float) -> float:
    raw = data.get(key, default)
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ConfigError(f"Il campo '{key}' deve essere un numero.")
    return float(raw)


def _expect_bool(data: Mapping[str, Any], key: str, default: bool) -> bool:
    raw = data.get(key, default)
    if not isinstance(raw, bool):
        raise ConfigError(f"Il campo '{key}' deve essere un booleano.")
    return raw


def _expect_str_tuple(
    data: Mapping[str, Any],
    key: str,
    default: tuple[str, ...],
) -> tuple[str, ...]:
    raw = data.get(key)
    if raw is None:
        return default
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        raise ConfigError(f"Il campo '{key}' deve essere una lista di stringhe.")
    return tuple(raw)


def _parse_providers(raw: object) -> tuple[ClassifierProviderConfig, ...]:
    if raw is None:
        return ClassifierConfig().providers
    if not isinstance(raw, list):
        raise ConfigError("Il campo 'classifier.providers' deve essere una lista di tabelle.")
    providers: list[ClassifierProviderConfig] = []
    for item in raw:
        if not isinstance(item, dict):
            raise ConfigError("Ogni voce di 'classifier.providers' deve essere una tabella.")
        cli_id = _expect_str(item, "cli", "")
        model = _expect_str(item, "model", "")
        if not cli_id.strip() or not model.strip():
            raise ConfigError("Ogni provider del classificatore deve indicare 'cli' e 'model'.")
        providers.append(ClassifierProviderConfig(cli=cli_id, model=model))
    return tuple(providers)


_QUOTA_THRESHOLD_EFFORTS: tuple[str, ...] = ("low", "medium", "high", "xhigh", "max")
_QUOTA_FAMILY_RE = re.compile(r"^[a-z0-9-]+$")


def _parse_quota_thresholds(cli_id: str, raw: object) -> dict[str, float]:
    """Valida e normalizza la tabella opzionale `quota_thresholds` di una CLI."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ConfigError(
            f"La CLI '{cli_id}' deve definire 'quota_thresholds' come tabella TOML."
        )
    thresholds: dict[str, float] = {}
    allowed_efforts_txt = ", ".join(_QUOTA_THRESHOLD_EFFORTS)
    for raw_key, raw_value in raw.items():
        if not isinstance(raw_key, str):
            raise ConfigError(
                f"Chiave non valida ({raw_key!r}) in 'quota_thresholds' per la CLI '{cli_id}'."
            )
        key = "".join(raw_key.lower().split())
        if not key:
            raise ConfigError(
                f"Chiave vuota in 'quota_thresholds' per la CLI '{cli_id}'."
            )
        if "+" in key:
            parts = key.split("+")
            if len(parts) != 2:
                raise ConfigError(
                    f"Chiave malformata '{raw_key}' in 'quota_thresholds' per la CLI '{cli_id}'."
                )
            family, effort = parts
            if not family or (family != "*" and not _QUOTA_FAMILY_RE.fullmatch(family)):
                raise ConfigError(
                    f"Famiglia non valida nella chiave '{raw_key}' in 'quota_thresholds' "
                    f"per la CLI '{cli_id}'."
                )
            if effort not in _QUOTA_THRESHOLD_EFFORTS:
                raise ConfigError(
                    f"Effort sconosciuto '{effort}' nella chiave '{raw_key}' in "
                    f"'quota_thresholds' per la CLI '{cli_id}'. "
                    f"Valori ammessi: {allowed_efforts_txt}."
                )
        else:
            if key == "*":
                raise ConfigError(
                    f"La chiave '*' senza effort non è ammessa in 'quota_thresholds' "
                    f"per la CLI '{cli_id}'."
                )
            if not _QUOTA_FAMILY_RE.fullmatch(key):
                raise ConfigError(
                    f"Chiave malformata '{raw_key}' in 'quota_thresholds' per la CLI '{cli_id}'."
                )
        if isinstance(raw_value, bool) or not isinstance(raw_value, (int, float)):
            raise ConfigError(
                f"Il valore per la chiave '{raw_key}' in 'quota_thresholds' "
                f"per la CLI '{cli_id}' deve essere un numero."
            )
        value = float(raw_value)
        if not 0.0 <= value <= 1.0:
            raise ConfigError(
                f"Il valore per la chiave '{raw_key}' in 'quota_thresholds' "
                f"per la CLI '{cli_id}' deve essere compreso tra 0.0 e 1.0."
            )
        thresholds[key] = value
    return thresholds


def _parse_cli_section(cli_id: str, raw: Mapping[str, Any]) -> CliConfig:
    default_model = _expect_str(raw, "default_model", "")
    if not default_model:
        raise ConfigError(f"La CLI '{cli_id}' deve definire 'default_model'.")
    executable = _expect_str(raw, "executable", cli_id)
    cheap_model = _expect_str(raw, "cheap_model", default_model)
    capable_model = _expect_str(raw, "capable_model", default_model)
    review_model = _expect_str(raw, "review_model", default_model)
    cheap_fallback_model = _expect_str(raw, "cheap_fallback_model", "")
    default_fallback_model = _expect_str(raw, "default_fallback_model", "")
    capable_fallback_model = _expect_str(raw, "capable_fallback_model", "")
    review_fallback_model = _expect_str(raw, "review_fallback_model", "")
    enabled = _expect_bool(raw, "enabled", True)
    effort_supported = _expect_bool(raw, "effort_supported", True)
    timeout_seconds = _expect_int(raw, "timeout_seconds", DEFAULT_TIMEOUT_SECONDS)
    if timeout_seconds < 0:
        raise ConfigError(f"La CLI '{cli_id}' deve avere timeout_seconds >= 0.")
    min_quota_fraction = _expect_float(raw, "min_quota_fraction", 0.05)
    if not 0.0 <= min_quota_fraction <= 1.0:
        raise ConfigError(
            f"La CLI '{cli_id}' deve avere min_quota_fraction compreso tra 0.0 e 1.0."
        )
    quota_thresholds = _parse_quota_thresholds(cli_id, raw.get("quota_thresholds"))
    return CliConfig(
        id=cli_id,
        enabled=enabled,
        executable=executable,
        default_model=default_model,
        cheap_model=cheap_model,
        capable_model=capable_model,
        review_model=review_model,
        effort_supported=effort_supported,
        timeout_seconds=timeout_seconds,
        min_quota_fraction=min_quota_fraction,
        quota_thresholds=quota_thresholds,
        cheap_fallback_model=cheap_fallback_model,
        default_fallback_model=default_fallback_model,
        capable_fallback_model=capable_fallback_model,
        review_fallback_model=review_fallback_model,
    )


def _read_toml_file(path: Path) -> dict[str, Any]:
    try:
        raw_bytes = path.read_bytes()
    except OSError as exc:
        raise ConfigError(f"Impossibile leggere la configurazione '{path}': {exc}") from exc
    try:
        parsed = tomllib.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"TOML non valido in '{path}': {exc}") from exc
    return dict(parsed)


def _load_default_config_dict() -> dict[str, Any]:
    try:
        return dict(tomllib.loads(_read_default_config_text()))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"TOML predefinito non valido: {exc}") from exc


def _parse_app_config(raw_data: Mapping[str, Any]) -> AppConfig:
    general_raw = _expect_table(raw_data, "general")
    general = GeneralConfig(
        default_cwd=_expect_str(general_raw, "default_cwd", "."),
        log_path=_expect_str(general_raw, "log_path", "logs/decisions.jsonl"),
        prompt_preview_chars=_expect_int(general_raw, "prompt_preview_chars", 160),
        log_prompt=_expect_bool(general_raw, "log_prompt", False),
    )
    if general.prompt_preview_chars <= 0:
        raise ConfigError("Il campo 'prompt_preview_chars' deve essere > 0.")

    cls_raw = _expect_table(raw_data, "classifier")
    rules_raw = _expect_table(cls_raw, "rules")
    mode = _expect_str(cls_raw, "mode", "auto")
    if mode not in ("auto", "rules"):
        raise ConfigError("Il campo 'classifier.mode' deve essere 'auto' o 'rules'.")

    provider_timeout = _expect_int(cls_raw, "provider_timeout_seconds", 45)
    if provider_timeout <= 0:
        raise ConfigError("Il campo 'classifier.provider_timeout_seconds' deve essere > 0.")

    max_head = _expect_int(cls_raw, "max_prompt_head_chars", 4000)
    max_tail = _expect_int(cls_raw, "max_prompt_tail_chars", 1000)
    if max_head <= 0 or max_tail <= 0:
        raise ConfigError("I limiti head/tail del classificatore devono essere positivi.")

    def _rule_list(key: str) -> tuple[str, ...]:
        if key in cls_raw:
            return _expect_str_tuple(cls_raw, key, ())
        return _expect_str_tuple(rules_raw, key, ())

    classifier = ClassifierConfig(
        mode=mode,
        provider_timeout_seconds=provider_timeout,
        providers=_parse_providers(cls_raw.get("providers")),
        long_prompt_chars=_expect_int(cls_raw, "long_prompt_chars", 600),
        many_files_threshold=_expect_int(cls_raw, "many_files_threshold", 4),
        read_only_if_question=_expect_bool(cls_raw, "read_only_if_question", True),
        max_prompt_head_chars=max_head,
        max_prompt_tail_chars=max_tail,
        read_only_keywords=_rule_list("read_only_keywords"),
        code_write_stems=_rule_list("code_write_stems"),
        code_write_keywords=_rule_list("code_write_keywords"),
        review_keywords=_rule_list("review_keywords"),
        critical_keywords=_rule_list("critical_keywords"),
        coordination_keywords=_rule_list("coordination_keywords"),
    )
    if classifier.long_prompt_chars <= 0 or classifier.many_files_threshold <= 0:
        raise ConfigError("Le soglie del classificatore devono essere positive.")

    routing_raw = _expect_table(raw_data, "routing")
    defaults = RoutingConfig()
    review_mode = _expect_str(routing_raw, "review_mode", defaults.review_mode)
    if review_mode not in ("antigravity", "claude-code"):
        raise ConfigError("Il campo 'review_mode' deve essere 'antigravity' o 'claude-code'.")

    fallback_patterns = _expect_str_tuple(
        routing_raw,
        "safe_write_fallback_patterns",
        defaults.safe_write_fallback_patterns,
    )
    for pattern in fallback_patterns:
        try:
            re.compile(pattern, re.IGNORECASE)
        except re.error as exc:
            raise ConfigError(
                f"Pattern regex non valido in 'safe_write_fallback_patterns': {pattern!r} ({exc})"
            ) from exc

    routing = RoutingConfig(
        read_only_clis=_expect_str_tuple(routing_raw, "read_only_clis", defaults.read_only_clis),
        code_write_clis=_expect_str_tuple(
            routing_raw, "code_write_clis", defaults.code_write_clis
        ),
        critical_clis=_expect_str_tuple(routing_raw, "critical_clis", defaults.critical_clis),
        review_clis=_expect_str_tuple(routing_raw, "review_clis", defaults.review_clis),
        coordination_clis=_expect_str_tuple(
            routing_raw, "coordination_clis", defaults.coordination_clis
        ),
        review_mode=review_mode,
        safe_write_fallback_patterns=fallback_patterns,
    )

    models_raw = _expect_table(raw_data, "models")
    models_defaults = ModelsConfig()
    refresh_hours = _expect_int(models_raw, "refresh_hours", models_defaults.refresh_hours)
    if refresh_hours <= 0:
        raise ConfigError("Il campo 'models.refresh_hours' deve essere > 0.")
    models = ModelsConfig(
        auto_update=_expect_bool(models_raw, "auto_update", models_defaults.auto_update),
        refresh_hours=refresh_hours,
        known_families=_expect_str_tuple(
            models_raw,
            "known_families",
            models_defaults.known_families,
        ),
    )

    planning_raw = _expect_table(raw_data, "planning")
    planning_defaults = PlanningConfig()
    planning_clis = _expect_str_tuple(planning_raw, "clis", planning_defaults.clis)
    if any(not item.strip() for item in planning_clis):
        raise ConfigError("Il campo 'planning.clis' non può contenere nomi CLI vuoti.")
    brief_effort = _expect_str(planning_raw, "brief_effort", planning_defaults.brief_effort)
    if brief_effort not in ALLOWED_EFFORTS:
        allowed_txt = ", ".join(ALLOWED_EFFORTS)
        raise ConfigError(
            f"Il campo 'planning.brief_effort' non è valido ('{brief_effort}'). "
            f"Valori ammessi: {allowed_txt}."
        )
    plan_effort = _expect_str(planning_raw, "plan_effort", planning_defaults.plan_effort)
    if plan_effort not in ALLOWED_EFFORTS:
        allowed_txt = ", ".join(ALLOWED_EFFORTS)
        raise ConfigError(
            f"Il campo 'planning.plan_effort' non è valido ('{plan_effort}'). "
            f"Valori ammessi: {allowed_txt}."
        )
    max_questions = _expect_int(planning_raw, "max_questions", planning_defaults.max_questions)
    if not 1 <= max_questions <= 10:
        raise ConfigError("Il campo 'planning.max_questions' deve essere compreso tra 1 e 10.")
    planning_timeout = _expect_int(
        planning_raw,
        "timeout_seconds",
        planning_defaults.timeout_seconds,
    )
    if planning_timeout <= 0:
        raise ConfigError("Il campo 'planning.timeout_seconds' deve essere > 0.")
    planning = PlanningConfig(
        clis=planning_clis,
        brief_effort=brief_effort,
        plan_effort=plan_effort,
        max_questions=max_questions,
        timeout_seconds=planning_timeout,
    )

    clis: dict[str, CliConfig] = {}
    clis_table = _expect_table(raw_data, "clis")
    for cli_id, section in clis_table.items():
        if not isinstance(section, dict):
            raise ConfigError(f"La sezione [clis.{cli_id}] deve essere una tabella TOML.")
        clis[cli_id] = _parse_cli_section(cli_id, section)

    reserved_sections = {"general", "classifier", "routing", "clis", "models", "planning"}
    for key, value in raw_data.items():
        if key in reserved_sections or key in clis:
            continue
        if isinstance(value, dict) and "enabled" in value:
            clis[key] = _parse_cli_section(key, value)

    if not clis:
        raise ConfigError("Nessuna CLI definita nella configurazione.")

    return AppConfig(
        general=general,
        classifier=classifier,
        routing=routing,
        clis=clis,
        models=models,
        planning=planning,
    )


def _validate_user_override_data(user_data: Mapping[str, Any]) -> AppConfig:
    default_data = _load_default_config_dict()
    merged = _deep_merge_dicts(default_data, user_data)
    return _parse_app_config(merged)


def load_config(path: str | Path | None = None) -> AppConfig:
    """Carica e valida AppConfig fondendo il file utente con default_config.toml."""
    default_data = _load_default_config_dict()

    resolved_path = find_config_path(path)
    raw_data: dict[str, Any]
    if resolved_path is not None:
        user_data = _read_toml_file(resolved_path)
        raw_data = _deep_merge_dicts(default_data, user_data)
    else:
        raw_data = dict(default_data)

    return _parse_app_config(raw_data)


_LINE_SPLIT_RE = re.compile(r"[^\n]*\n|[^\n]+")
_SECTION_HEADER_RE = re.compile(r"^\s*\[([^\[\]]+)\]\s*(?:#.*)?$")
_ARRAY_HEADER_RE = re.compile(r"^\s*\[\[([^\[\]]+)\]\]\s*(?:#.*)?$")
_BOOL_VALUE_PATTERN = r"(?:true|false)"
_STRING_VALUE_PATTERN = r'(?:"(?:[^"\\]|\\.)*"|\'[^\']*\')'
_CLI_MODEL_TIERS: dict[str, str] = {
    "cheap": "cheap_model",
    "default": "default_model",
    "capable": "capable_model",
    "review": "review_model",
    "cheap-fallback": "cheap_fallback_model",
    "default-fallback": "default_fallback_model",
    "capable-fallback": "capable_fallback_model",
    "review-fallback": "review_fallback_model",
}


def _split_line_ending(line: str) -> tuple[str, str]:
    if line.endswith("\r\n"):
        return line[:-2], "\r\n"
    if line.endswith("\n"):
        return line[:-1], "\n"
    return line, ""


def _detect_eol(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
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
            handle.write(data)
            handle.flush()
        os.replace(tmp_path, path)
    except OSError as exc:
        if tmp_path is not None:
            with contextlib.suppress(OSError):
                tmp_path.unlink(missing_ok=True)
        raise ConfigError(f"Impossibile salvare '{path}': {exc}") from exc


def resolve_writable_config_path(explicit_path: str | Path | None = None) -> Path:
    """Individua il file di configurazione modificabile da `enable`/`disable`."""
    if explicit_path is not None:
        return Path(explicit_path)
    env_path = os.environ.get("AI_ROUTER_CONFIG")
    if env_path:
        return Path(env_path)
    return get_user_config_path()


def _prepare_writable_config(
    config_path: str | Path | None,
    cli_id: str,
) -> tuple[Path, AppConfig, bool]:
    path = resolve_writable_config_path(config_path)
    with contextlib.suppress(OSError):
        if path.resolve() == _package_default_config_path().resolve():
            raise ConfigError("Non è consentito modificare il file predefinito del pacchetto.")

    if not path.exists():
        if config_path is not None:
            raise ConfigError(f"File di configurazione non trovato: '{path}'.")
        base_cfg = load_config()
        if cli_id not in base_cfg.clis:
            raise ConfigError(f"CLI '{cli_id}' non trovata nella configurazione.")
        return path, base_cfg, False

    effective_cfg = load_config(path)
    if cli_id not in effective_cfg.clis:
        raise ConfigError(f"CLI '{cli_id}' non trovata nella configurazione '{path}'.")
    return path, effective_cfg, True


def _validate_and_write_toml(path: Path, new_text: str) -> Path:
    try:
        parsed_new = tomllib.loads(new_text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"Aggiornamento TOML non valido in '{path}': {exc}") from exc
    _validate_user_override_data(parsed_new)
    _atomic_write_bytes(path, new_text.encode("utf-8"))
    return path


def _set_cli_field(
    config_path: str | Path | None,
    cli_id: str,
    field_name: str,
    formatted_value: str,
    value_pattern: str,
) -> Path:
    path, _effective_cfg, exists = _prepare_writable_config(config_path, cli_id)

    if not exists:
        content = f"[clis.{cli_id}]\n{field_name} = {formatted_value}\n"
        return _validate_and_write_toml(path, content)

    try:
        original_text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"Impossibile leggere '{path}': {exc}") from exc

    eol = _detect_eol(original_text)
    target_headers = {f"clis.{cli_id}", cli_id}
    field_line_re = re.compile(rf"^(\s*{re.escape(field_name)}\s*=\s*){value_pattern}(.*)$")
    lines = _LINE_SPLIT_RE.findall(original_text) if original_text else []
    in_target = False
    found_section = False
    updated = False
    result_lines: list[str] = []
    target_header_index = -1

    for line in lines:
        body, line_ending = _split_line_ending(line)
        if _ARRAY_HEADER_RE.match(body):
            in_target = False
            result_lines.append(line)
            continue

        header_match = _SECTION_HEADER_RE.match(body)
        if header_match:
            section_name = header_match.group(1).strip()
            in_target = section_name in target_headers
            if in_target:
                found_section = True
                target_header_index = len(result_lines)
            result_lines.append(line)
            continue

        if in_target and not updated:
            field_match = field_line_re.match(body)
            if field_match:
                new_body = f"{field_match.group(1)}{formatted_value}{field_match.group(2)}"
                result_lines.append(f"{new_body}{line_ending}")
                updated = True
                continue

        result_lines.append(line)

    if not found_section:
        if result_lines:
            last_body, last_eol = _split_line_ending(result_lines[-1])
            if not last_eol:
                result_lines[-1] = f"{last_body}{eol}"
            if last_body.strip():
                result_lines.append(eol)
        result_lines.append(f"[clis.{cli_id}]{eol}")
        result_lines.append(f"{field_name} = {formatted_value}{eol}")
    elif not updated:
        header_body, header_eol = _split_line_ending(result_lines[target_header_index])
        effective_header_eol = header_eol or eol
        if not header_eol:
            result_lines[target_header_index] = f"{header_body}{effective_header_eol}"
        result_lines.insert(
            target_header_index + 1,
            f"{field_name} = {formatted_value}{effective_header_eol}",
        )

    return _validate_and_write_toml(path, "".join(result_lines))


def set_cli_enabled(
    config_path: str | Path | None,
    cli_id: str,
    enabled: bool,
) -> Path:
    """Aggiorna solo il campo `enabled` preservando byte-per-byte il resto del file.

    Se `config_path` è None e `~/.ai-router/config.toml` non esiste, lo crea con
    la sola sezione necessaria senza modificare il file predefinito del pacchetto.
    """
    bool_literal = "true" if enabled else "false"
    return _set_cli_field(config_path, cli_id, "enabled", bool_literal, _BOOL_VALUE_PATTERN)


def set_cli_model(
    config_path: str | Path | None,
    cli_id: str,
    tier: str,
    model: str,
) -> Path:
    """Aggiorna il modello della fascia (`cheap|default|capable|review`) preservando il file."""
    field_name = _CLI_MODEL_TIERS.get(tier)
    if field_name is None:
        allowed = ", ".join(_CLI_MODEL_TIERS.keys())
        raise ConfigError(f"Fascia modello non valida '{tier}'. Valori ammessi: {allowed}.")
    cleaned_model = model.strip()
    if not cleaned_model or "\n" in cleaned_model or "\r" in cleaned_model:
        raise ConfigError("Il nome del modello non può essere vuoto o contenere a capo.")
    return _set_cli_field(
        config_path,
        cli_id,
        field_name,
        json.dumps(cleaned_model),
        _STRING_VALUE_PATTERN,
    )


def _format_classifier_providers_lines(
    providers: Sequence[ClassifierProviderConfig],
    eol: str,
) -> list[str]:
    out: list[str] = []
    for idx, provider in enumerate(providers):
        if idx > 0:
            out.append(eol)
        out.append(f"[[classifier.providers]]{eol}")
        out.append(f"cli = {json.dumps(provider.cli)}{eol}")
        out.append(f"model = {json.dumps(provider.model)}{eol}")
    return out


def _replace_classifier_providers_in_text(
    original_text: str,
    providers: Sequence[ClassifierProviderConfig],
) -> str:
    eol = _detect_eol(original_text)
    new_block = _format_classifier_providers_lines(providers, eol)
    lines = _LINE_SPLIT_RE.findall(original_text) if original_text else []
    if not lines:
        return "".join(new_block)

    result: list[str] = []
    insert_index: int | None = None
    idx = 0
    total = len(lines)

    while idx < total:
        line = lines[idx]
        body, _line_ending = _split_line_ending(line)
        arr_match = _ARRAY_HEADER_RE.match(body)
        if arr_match and arr_match.group(1).strip() == "classifier.providers":
            if insert_index is None:
                insert_index = len(result)
            idx += 1
            block_body: list[str] = []
            while idx < total:
                next_body, _ = _split_line_ending(lines[idx])
                if _ARRAY_HEADER_RE.match(next_body) or _SECTION_HEADER_RE.match(next_body):
                    break
                block_body.append(lines[idx])
                idx += 1

            next_is_same_array = False
            if idx < total:
                next_body, _ = _split_line_ending(lines[idx])
                next_arr = _ARRAY_HEADER_RE.match(next_body)
                next_is_same_array = bool(
                    next_arr and next_arr.group(1).strip() == "classifier.providers"
                )

            if not next_is_same_array:
                trailing: list[str] = []
                while block_body:
                    candidate_body, _ = _split_line_ending(block_body[-1])
                    stripped = candidate_body.strip()
                    if not stripped or stripped.startswith("#"):
                        trailing.append(block_body.pop())
                    else:
                        break
                trailing.reverse()
                result.extend(trailing)
            continue

        result.append(line)
        idx += 1

    if insert_index is not None:
        if insert_index > 0:
            prev_body, prev_eol = _split_line_ending(result[insert_index - 1])
            if not prev_eol:
                result[insert_index - 1] = f"{prev_body}{eol}"
        result[insert_index:insert_index] = new_block
        return "".join(result)

    last_body, last_eol = _split_line_ending(result[-1])
    if not last_eol:
        result[-1] = f"{last_body}{eol}"
    if last_body.strip():
        result.append(eol)
    result.extend(new_block)
    return "".join(result)


def set_classifier_provider_model(
    config_path: str | Path | None,
    cli_id: str,
    model: str,
) -> Path:
    """Aggiorna il provider di `cli_id` scrivendo l'intera lista `[[classifier.providers]]`."""
    cleaned_model = model.strip()
    if not cleaned_model or "\n" in cleaned_model or "\r" in cleaned_model:
        raise ConfigError("Il nome del modello non può essere vuoto o contenere a capo.")

    path, effective_cfg, exists = _prepare_writable_config(config_path, cli_id)

    updated_providers: list[ClassifierProviderConfig] = []
    replaced = False
    for provider in effective_cfg.classifier.providers:
        if provider.cli == cli_id:
            updated_providers.append(ClassifierProviderConfig(cli=cli_id, model=cleaned_model))
            replaced = True
        else:
            updated_providers.append(provider)
    if not replaced:
        updated_providers.append(ClassifierProviderConfig(cli=cli_id, model=cleaned_model))

    if not exists:
        new_text = "".join(_format_classifier_providers_lines(updated_providers, "\n"))
        return _validate_and_write_toml(path, new_text)

    try:
        original_text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"Impossibile leggere '{path}': {exc}") from exc

    new_text = _replace_classifier_providers_in_text(original_text, updated_providers)
    return _validate_and_write_toml(path, new_text)
