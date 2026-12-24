"""Interfaccia a riga di comando per ai-router."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from ai_router.classifier import ProcessRunner, RouteContext, build_classifier
from ai_router.config import (
    AppConfig,
    ConfigError,
    get_user_data_dir,
    load_config,
    set_classifier_provider_model,
    set_cli_enabled,
    set_cli_model,
)
from ai_router.log import try_log_decision
from ai_router.models import (
    ModelResolution,
    acknowledge_model_family,
    get_catalog_for_cli,
    load_models_cache,
    refresh_and_resolve_models,
)
from ai_router.planner import (
    PlannerError,
    PlannerInterruptedError,
    brief_result_to_dict,
    format_brief_human,
    load_answers_file,
    plan_result_to_dict,
    prepare_plan_output_path,
    resolve_idea_text,
    resolve_prompt_text,
    run_brief,
    run_plan,
)
from ai_router.process import INTERRUPT_EXIT_CODE, Invocation, ProcessResult, run_process
from ai_router.registry import AdapterRegistry, create_default_registry
from ai_router.router import NoAvailableCliError, Route, Router
from ai_router.setup_wizard import run_setup


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ai-router",
        description="Seleziona e avvia automaticamente la CLI AI più adatta.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    for cmd_name, help_text in (
        ("route", "Mostra la decisione di routing senza eseguire il comando (dry-run)."),
        ("run", "Seleziona la CLI e avvia l'esecuzione del prompt."),
    ):
        sub = subparsers.add_parser(cmd_name, help=help_text)
        sub.add_argument(
            "prompt",
            help="Richiesta da classificare e instradare ('-' per leggere da stdin in UTF-8).",
        )
        sub.add_argument(
            "--files",
            type=int,
            default=0,
            help="Numero di file coinvolti nel compito.",
        )
        mode_group = sub.add_mutually_exclusive_group()
        mode_group.add_argument(
            "--read-only",
            dest="read_only",
            action="store_const",
            const=True,
            default=None,
            help="Forza il contesto come sola lettura.",
        )
        mode_group.add_argument(
            "--write",
            dest="read_only",
            action="store_const",
            const=False,
            help="Forza il contesto come operazione di scrittura.",
        )
        sub.add_argument(
            "--rules",
            action="store_true",
            help="Usa il classificatore a regole invece del classificatore a modello.",
        )
        sub.add_argument("--cwd", default=None, help="Cartella di lavoro per il comando.")
        sub.add_argument("--config", default=None, help="Percorso del file config.toml.")
        sub.add_argument("--no-log", action="store_true", help="Non scrivere il registro JSONL.")
        if cmd_name == "route":
            sub.add_argument("--json", action="store_true", help="Stampa la Route in JSON.")

    for plan_cmd, plan_help in (
        ("brief", "Analizza un'idea, migliora il prompt e prepara domande mirate."),
        ("plan", "Genera una specifica e un piano di lavoro a passi in sola lettura."),
    ):
        sub = subparsers.add_parser(plan_cmd, help=plan_help)
        sub.add_argument(
            "idea",
            help="Idea o richiesta da analizzare ('-' per leggere da stdin in UTF-8).",
        )
        sub.add_argument("--cwd", default=None, help="Cartella di lavoro del progetto.")
        sub.add_argument("--config", default=None, help="Percorso del file config.toml.")
        sub.add_argument(
            "--answers",
            default=None,
            help="File JSON UTF-8 con le risposte alle domande precedenti.",
        )
        sub.add_argument("--json", action="store_true", help="Stampa l'esito in formato JSON.")
        sub.add_argument("--no-log", action="store_true", help="Non scrivere il registro JSONL.")
        if plan_cmd == "plan":
            sub.add_argument(
                "--out",
                default=None,
                help="File Markdown di uscita (relativo a --cwd se non assoluto).",
            )
            sub.add_argument(
                "--force",
                action="store_true",
                help="Consente di sovrascrivere il file indicato da --out.",
            )
            sub.add_argument(
                "--size",
                choices=("piccola", "media", "grande"),
                default=None,
                help="Dimensione stimata del compito (piccola riduce l'effort a medium).",
            )

    status_parser = subparsers.add_parser(
        "status",
        help="Mostra CLI attive, disponibilità, versioni e stato quota.",
    )
    status_parser.add_argument("--config", default=None, help="Percorso del file config.toml.")
    status_parser.add_argument("--json", action="store_true", help="Stampa lo stato in JSON.")

    setup_parser = subparsers.add_parser(
        "setup",
        help="Procedura guidata per scegliere e verificare le CLI AI da collegare.",
    )
    setup_parser.add_argument("--config", default=None, help="Percorso del file config.toml.")
    setup_parser.add_argument(
        "--clis",
        default=None,
        help="Elenco di CLI da attivare separate da virgole (modalità non interattiva).",
    )
    setup_parser.add_argument(
        "--skip-test",
        action="store_true",
        help="Salva la configurazione senza eseguire la prova delle CLI.",
    )

    for toggle_name, toggle_help in (
        ("enable", "Attiva una CLI nella configurazione utente o nel file indicato."),
        ("disable", "Disattiva una CLI nella configurazione utente o nel file indicato."),
    ):
        sub = subparsers.add_parser(toggle_name, help=toggle_help)
        sub.add_argument(
            "cli",
            help="Identificativo della CLI (es. claude-code, codex, antigravity).",
        )
        sub.add_argument("--config", default=None, help="Percorso del file config.toml.")

    models_parser = subparsers.add_parser(
        "models",
        help="Mostra, aggiorna, imposta o conferma i modelli delle CLI.",
    )
    models_parser.add_argument("--config", default=None, help="Percorso del file config.toml.")
    models_parser.add_argument(
        "--json",
        action="store_true",
        help="Stampa il riepilogo modelli in formato JSON.",
    )
    models_subparsers = models_parser.add_subparsers(dest="models_action")

    refresh_parser = models_subparsers.add_parser(
        "refresh",
        help="Forza la rilettura del catalogo modelli dalle CLI supportate.",
    )
    refresh_parser.add_argument(
        "--config",
        dest="sub_config",
        default=None,
        help="Percorso del file config.toml.",
    )

    set_parser = models_subparsers.add_parser(
        "set",
        help="Imposta il modello per una fascia o per il classificatore.",
    )
    set_parser.add_argument(
        "cli",
        help="Identificativo della CLI (es. claude-code, codex, antigravity).",
    )
    set_parser.add_argument(
        "role",
        choices=(
            "cheap",
            "default",
            "capable",
            "review",
            "cheap-fallback",
            "default-fallback",
            "capable-fallback",
            "review-fallback",
            "classifier",
        ),
        help="Fascia del modello, fascia di riserva ('<fascia>-fallback') o 'classifier'.",
    )
    set_parser.add_argument("model", help="Identificativo del modello da salvare.")
    set_parser.add_argument(
        "--config",
        dest="sub_config",
        default=None,
        help="Percorso del file config.toml.",
    )

    ack_parser = models_subparsers.add_parser(
        "ack",
        help="Conferma una nuova famiglia di modelli per non segnalarla più.",
    )
    ack_parser.add_argument("family", help="Nome della famiglia da confermare.")
    ack_parser.add_argument(
        "--config",
        dest="sub_config",
        default=None,
        help="Percorso del file config.toml.",
    )

    return parser


def resolve_log_path(raw_log_path: str) -> Path:
    """Risolve un percorso relativo del registro dentro `~/.ai-router/`."""
    candidate = Path(raw_log_path)
    if candidate.is_absolute():
        return candidate
    return get_user_data_dir() / candidate


def _format_route_human(route: Route, invocation: Invocation) -> str:
    lines = [
        f"CLI: {route.cli}",
        f"Modello: {route.model}",
        f"Effort: {route.effort}",
        f"Sola lettura: {'sì' if route.read_only else 'no'}",
        f"Fallback usato: {'sì' if route.fallback_used else 'no'}",
        f"Motivo: {route.motivo}",
        f"Comando: {' '.join(invocation.argv)}",
        f"Prompt su stdin: {'sì' if invocation.stdin is not None else 'no'}",
    ]
    return "\n".join(lines)


def _compile_fallback_patterns(raw_patterns: Sequence[str]) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(pattern, re.IGNORECASE) for pattern in raw_patterns)


_ERROR_LINE_PREFIX_RE = re.compile(r"^\s*(?:error|errore)\b", re.IGNORECASE)
_CLAUDE_MODEL_ISSUE_PREFIX = "There's an issue with the selected model"
_CLAUDE_MODEL_ISSUE_MAX_CHARS = 600


def _extract_candidate_error_lines(stderr_tail: str) -> list[str]:
    """Estrae prima riga e ultime 5 righe non vuote di stderr che iniziano con error/errore."""
    non_empty = [line.strip() for line in stderr_tail.splitlines() if line.strip()]
    if not non_empty:
        return []
    candidates = non_empty if len(non_empty) <= 5 else [non_empty[0], *non_empty[-5:]]
    return [line for line in candidates if _ERROR_LINE_PREFIX_RE.match(line)]


def _classify_fallback_safety(
    route: Route,
    result: ProcessResult,
    patterns: Sequence[re.Pattern[str]],
) -> tuple[bool, str]:
    """Determina se dopo un fallimento di `run` è sicuro provare la CLI successiva."""
    if result.timed_out:
        return False, "timeout scaduto"
    if result.interrupted:
        return False, "interruzione utente (Ctrl+C)"
    if not result.started:
        return True, "processo non avviato"
    if route.read_only and result.returncode != 0:
        return True, f"sola lettura fallita (uscita {result.returncode})"
    if result.returncode != 0:
        trimmed_stdout = result.stdout_tail.strip()
        if (
            result.returncode == 1
            and len(trimmed_stdout) < _CLAUDE_MODEL_ISSUE_MAX_CHARS
            and trimmed_stdout.startswith(_CLAUDE_MODEL_ISSUE_PREFIX)
        ):
            return True, "modello non disponibile (stdout)"
        error_lines = _extract_candidate_error_lines(result.stderr_tail)
        for line in error_lines:
            for pattern in patterns:
                if pattern.search(line):
                    return True, f"errore recuperabile ({pattern.pattern})"
    return False, f"uscita {result.returncode} in modalità scrittura"


def _emit_model_notifications(resolution: ModelResolution) -> None:
    for update in resolution.updates:
        print(f"[ai-router] Modello aggiornato: {update}", file=sys.stderr)
    for item in resolution.new_families:
        print(
            f"[ai-router] Nuova famiglia disponibile ({item.cli}): "
            f"{item.family} ({item.model}) — conferma con: ai-router models ack {item.family}",
            file=sys.stderr,
        )


def _sync_injected_registry_models(
    original_config: AppConfig,
    resolved_config: AppConfig,
    registry: AdapterRegistry,
) -> None:
    for cli_id, resolved_cfg in resolved_config.clis.items():
        orig_cfg = original_config.clis.get(cli_id)
        if orig_cfg is None or resolved_cfg == orig_cfg:
            continue
        adapter = registry.get(cli_id)
        if adapter is None or not adapter.supported_models:
            continue
        resolved_models = tuple(
            model
            for model in (
                resolved_cfg.cheap_model,
                resolved_cfg.default_model,
                resolved_cfg.capable_model,
                resolved_cfg.review_model,
                resolved_cfg.cheap_fallback_model,
                resolved_cfg.default_fallback_model,
                resolved_cfg.capable_fallback_model,
                resolved_cfg.review_fallback_model,
            )
            if model
        )
        adapter.supported_models = tuple(
            dict.fromkeys([*adapter.supported_models, *resolved_models])
        )


def _prepare_runtime(
    config_path: str | Path | None,
    *,
    registry: AdapterRegistry | None,
    emit_notifications: bool = True,
    loaded_config: AppConfig | None = None,
) -> tuple[AppConfig, AdapterRegistry, ModelResolution]:
    raw_config = loaded_config if loaded_config is not None else load_config(config_path)
    if registry is not None:
        resolution = refresh_and_resolve_models(raw_config, registry)
        _sync_injected_registry_models(raw_config, resolution.config, registry)
        active_registry = registry
    else:
        probe_registry = create_default_registry(raw_config)
        resolution = refresh_and_resolve_models(raw_config, probe_registry)
        active_registry = create_default_registry(resolution.config)

    if emit_notifications:
        _emit_model_notifications(resolution)
    return resolution.config, active_registry, resolution


def _handle_route(
    args: argparse.Namespace,
    *,
    registry: AdapterRegistry | None,
    runner: ProcessRunner | None,
) -> int:
    prompt = resolve_prompt_text(args.prompt)
    config, active_registry, resolution = _prepare_runtime(args.config, registry=registry)
    classifier = build_classifier(
        config,
        active_registry,
        force_rules=bool(args.rules),
        runner=runner,
    )
    router = Router(config, active_registry, classifier=classifier)

    effective_cwd = args.cwd if args.cwd is not None else config.general.default_cwd
    context = RouteContext(
        prompt=prompt,
        files_count=args.files,
        read_only=args.read_only,
        cwd=effective_cwd,
    )
    route = router.route(context)

    if not args.no_log:
        log_file = resolve_log_path(config.general.log_path)
        try_log_decision(
            log_file,
            prompt,
            route,
            mode="route",
            max_prompt_chars=config.general.prompt_preview_chars,
            log_prompt=config.general.log_prompt,
        )

    adapter = active_registry.get(route.cli)
    if adapter is None:
        print(f"Errore: adattatore non trovato per '{route.cli}'.", file=sys.stderr)
        return 1

    invocation = adapter.build_command(
        prompt,
        route.model,
        route.effort,
        effective_cwd,
        read_only=route.read_only,
    )

    if getattr(args, "json", False):
        payload = {
            "cli": route.cli,
            "model": route.model,
            "effort": route.effort,
            "motivo": route.motivo,
            "read_only": route.read_only,
            "fallback_used": route.fallback_used,
            "command": invocation.argv,
            "uses_stdin": invocation.stdin is not None,
            "model_updates": list(resolution.updates),
            "new_models": list(resolution.new_models),
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(_format_route_human(route, invocation))
    return 0


def _handle_run(
    args: argparse.Namespace,
    *,
    registry: AdapterRegistry | None,
    runner: ProcessRunner | None,
) -> int:
    prompt = resolve_prompt_text(args.prompt)
    config, active_registry, _resolution = _prepare_runtime(args.config, registry=registry)
    classifier = build_classifier(
        config,
        active_registry,
        force_rules=bool(args.rules),
        runner=runner,
    )
    router = Router(config, active_registry, classifier=classifier)

    effective_cwd = args.cwd if args.cwd is not None else config.general.default_cwd
    context = RouteContext(
        prompt=prompt,
        files_count=args.files,
        read_only=args.read_only,
        cwd=effective_cwd,
    )
    candidates = router.routes(context)
    patterns = _compile_fallback_patterns(config.routing.safe_write_fallback_patterns)
    active_runner: ProcessRunner = runner if runner is not None else run_process
    log_file = resolve_log_path(config.general.log_path)

    previous_failure_reason: str | None = None
    last_returncode = 1

    for idx, candidate in enumerate(candidates):
        adapter = active_registry.get(candidate.cli)
        if adapter is None:
            continue

        if idx == 0:
            attempt_route = candidate
            attempt_line = (
                f"[ai-router] Tentativo: cli={attempt_route.cli} | "
                f"modello={attempt_route.model} | effort={attempt_route.effort} | "
                f"motivo={attempt_route.motivo}"
            )
        else:
            switch_motivo = (
                f"{candidate.motivo} | passaggio dopo: {previous_failure_reason}"
                if previous_failure_reason
                else candidate.motivo
            )
            attempt_route = replace(candidate, fallback_used=True, motivo=switch_motivo)
            attempt_line = (
                f"[ai-router] Passaggio a: cli={attempt_route.cli} | "
                f"modello={attempt_route.model} | effort={attempt_route.effort} | "
                f"motivo={attempt_route.motivo}"
            )

        print(attempt_line, file=sys.stderr)

        if not args.no_log:
            try_log_decision(
                log_file,
                prompt,
                attempt_route,
                mode="run",
                max_prompt_chars=config.general.prompt_preview_chars,
                log_prompt=config.general.log_prompt,
            )

        invocation = adapter.build_command(
            prompt,
            attempt_route.model,
            attempt_route.effort,
            effective_cwd,
            read_only=attempt_route.read_only,
        )
        cli_cfg = config.clis[attempt_route.cli]
        result = active_runner(
            invocation,
            cwd=effective_cwd,
            extra_env=adapter.build_env(),
            timeout_seconds=cli_cfg.timeout_seconds,
            stream_output=True,
        )
        last_returncode = result.returncode
        if result.returncode == 0:
            return 0

        if result.timed_out or result.interrupted:
            return result.returncode

        safe_to_fallback, reason = _classify_fallback_safety(attempt_route, result, patterns)
        if not safe_to_fallback:
            print(
                f"Errore: '{attempt_route.cli}' è terminato con codice {result.returncode} "
                "durante una richiesta di scrittura; i file potrebbero essere stati "
                "modificati in parte. Fallback interrotto.",
                file=sys.stderr,
            )
            return result.returncode

        previous_failure_reason = f"{attempt_route.cli}: {reason}"

    fail_detail = previous_failure_reason or "esito != 0"
    print(
        f"Errore: tutte le CLI candidate hanno fallito ({fail_detail}).",
        file=sys.stderr,
    )
    return last_returncode


def _handle_brief(
    args: argparse.Namespace,
    *,
    registry: AdapterRegistry | None,
    runner: ProcessRunner | None,
) -> int:
    idea = resolve_idea_text(args.idea)
    answers = load_answers_file(args.answers) if args.answers is not None else ()
    config, active_registry, resolution = _prepare_runtime(args.config, registry=registry)
    effective_cwd = args.cwd if args.cwd is not None else config.general.default_cwd
    result = run_brief(
        idea,
        config=config,
        registry=active_registry,
        cwd=effective_cwd,
        answers=answers,
        runner=runner,
        no_log=bool(args.no_log),
        log_path=resolve_log_path(config.general.log_path),
        resolution=resolution,
    )
    if getattr(args, "json", False):
        print(json.dumps(brief_result_to_dict(result), ensure_ascii=False, indent=2))
    else:
        print(format_brief_human(result))
    return 0


def _handle_plan(
    args: argparse.Namespace,
    *,
    registry: AdapterRegistry | None,
    runner: ProcessRunner | None,
) -> int:
    idea = resolve_idea_text(args.idea)
    answers = load_answers_file(args.answers) if args.answers is not None else ()
    raw_config = load_config(args.config)
    effective_cwd = args.cwd if args.cwd is not None else raw_config.general.default_cwd
    out_path = (
        prepare_plan_output_path(args.out, effective_cwd, force=bool(args.force))
        if args.out is not None
        else None
    )

    config, active_registry, resolution = _prepare_runtime(
        args.config,
        registry=registry,
        loaded_config=raw_config,
    )
    result = run_plan(
        idea,
        config=config,
        registry=active_registry,
        cwd=effective_cwd,
        answers=answers,
        size=str(args.size) if args.size is not None else None,
        out_path=out_path,
        force=bool(args.force),
        runner=runner,
        no_log=bool(args.no_log),
        log_path=resolve_log_path(config.general.log_path),
        resolution=resolution,
    )
    if getattr(args, "json", False):
        print(json.dumps(plan_result_to_dict(result), ensure_ascii=False, indent=2))
    elif result.out_path is not None:
        steps_count = len(result.plan.passi)
        label = "passo" if steps_count == 1 else "passi"
        print(f"Piano salvato in {result.out_path} ({steps_count} {label}).")
    else:
        print(result.markdown, end="")
    return 0


def _handle_status(args: argparse.Namespace, *, registry: AdapterRegistry | None) -> int:
    config, active_registry, _resolution = _prepare_runtime(args.config, registry=registry)

    rows: list[dict[str, object]] = []
    for cli_id, cli_cfg in config.clis.items():
        adapter = active_registry.get(cli_id)
        available = adapter.is_available() if adapter is not None else False
        version = adapter.get_version() if (adapter is not None and available) else None
        quota = adapter.get_quota_status() if adapter is not None else "adattatore mancante"
        rows.append(
            {
                "cli": cli_id,
                "enabled": cli_cfg.enabled,
                "executable": cli_cfg.executable,
                "available": available,
                "version": version,
                "quota": quota,
                "effort_supported": bool(adapter.supported_efforts) if adapter else False,
            }
        )

    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0

    for row in rows:
        state = "attiva" if row["enabled"] else "disattivata"
        avail = "installata" if row["available"] else "non trovata"
        version_txt = row["version"] or "-"
        effort_txt = "sì" if row["effort_supported"] else "no (ripiego su modello)"
        print(
            f"- {row['cli']} [{state}] | {avail} ({row['executable']}) "
            f"| versione: {version_txt} | effort flag: {effort_txt} | quota: {row['quota']}"
        )
    return 0


def _handle_setup(
    args: argparse.Namespace,
    *,
    registry: AdapterRegistry | None,
    runner: ProcessRunner | None,
) -> int:
    return run_setup(
        config_path=args.config,
        clis=args.clis,
        skip_test=bool(args.skip_test),
        registry=registry,
        runner=runner,
    )


def _handle_toggle(args: argparse.Namespace, *, enabled: bool) -> int:
    written_path = set_cli_enabled(args.config, args.cli, enabled=enabled)
    action_label = "attivata" if enabled else "disattivata"
    print(f"CLI '{args.cli}' {action_label} in {written_path}.")
    return 0


def _format_fallback_entry(configured: str, resolved: str) -> str:
    if not configured:
        return "-"
    if not resolved:
        return f"{configured} (assente, saltata)"
    return resolved


def _handle_models(args: argparse.Namespace, *, registry: AdapterRegistry | None) -> int:
    effective_config = getattr(args, "sub_config", None) or args.config
    action = getattr(args, "models_action", None)

    if action == "ack":
        load_config(effective_config)
        try:
            family, cache_path = acknowledge_model_family(args.family)
        except OSError as exc:
            raise ConfigError(f"Impossibile salvare la cache modelli: {exc}") from exc
        print(f"Famiglia '{family}' confermata in {cache_path}: non verrà più segnalata.")
        return 0

    raw_config = load_config(effective_config)
    active_registry = registry if registry is not None else create_default_registry(raw_config)

    if action == "refresh":
        resolution = refresh_and_resolve_models(
            raw_config,
            active_registry,
            force_refresh=True,
        )
        if resolution.refresh_failed or not resolution.refreshed:
            print("Errore: impossibile aggiornare il catalogo modelli.", file=sys.stderr)
            return 1
        fetched_txt = (
            resolution.fetched_at.isoformat(timespec="seconds")
            if resolution.fetched_at is not None
            else "-"
        )
        print(f"Catalogo modelli aggiornato ({fetched_txt}).")
        for cli_id, catalog_items in resolution.catalogs.items():
            print(f"- {cli_id}: {len(catalog_items)} modelli ({', '.join(catalog_items)})")
        _emit_model_notifications(resolution)
        return 0

    if action == "set":
        cli_id = str(args.cli)
        role = str(args.role)
        model = str(args.model).strip()
        if cli_id not in raw_config.clis:
            raise ConfigError(f"CLI '{cli_id}' non trovata nella configurazione.")
        if not model:
            raise ConfigError("Il nome del modello non può essere vuoto.")

        catalog = get_catalog_for_cli(raw_config, active_registry, cli_id)
        if catalog is not None:
            if not catalog:
                raise ConfigError(
                    f"Impossibile verificare il modello '{model}' per '{cli_id}': "
                    "catalogo non disponibile."
                )
            if model not in catalog:
                available_txt = ", ".join(catalog)
                raise ConfigError(
                    f"Modello '{model}' non presente nel catalogo di '{cli_id}'. "
                    f"Modelli disponibili: {available_txt}."
                )

        if role == "classifier":
            written_path = set_classifier_provider_model(effective_config, cli_id, model)
        else:
            written_path = set_cli_model(effective_config, cli_id, role, model)
        print(f"Modello '{role}' di '{cli_id}' impostato a '{model}' in {written_path}.")
        return 0

    if raw_config.models.auto_update:
        resolution = refresh_and_resolve_models(raw_config, active_registry)
    else:
        cache, is_corrupt = load_models_cache()
        resolution = ModelResolution(
            config=raw_config,
            catalogs={} if is_corrupt else dict(cache.catalogs),
            fetched_at=None if is_corrupt else cache.fetched_at,
        )

    resolved_config = resolution.config
    classifier_by_cli: dict[str, str] = {}
    for provider in resolved_config.classifier.providers:
        classifier_by_cli.setdefault(provider.cli, provider.model)

    clis_payload: dict[str, dict[str, object]] = {}
    for cli_id, cli_cfg in resolved_config.clis.items():
        if not cli_cfg.enabled:
            continue
        clis_payload[cli_id] = {
            "cheap": cli_cfg.cheap_model,
            "default": cli_cfg.default_model,
            "capable": cli_cfg.capable_model,
            "review": cli_cfg.review_model,
            "cheap_fallback": cli_cfg.cheap_fallback_model,
            "default_fallback": cli_cfg.default_fallback_model,
            "capable_fallback": cli_cfg.capable_fallback_model,
            "review_fallback": cli_cfg.review_fallback_model,
            "classifier": classifier_by_cli.get(cli_id),
            "catalog": list(resolution.catalogs.get(cli_id, ())),
        }

    fetched_iso = (
        resolution.fetched_at.isoformat(timespec="seconds")
        if resolution.fetched_at is not None
        else None
    )

    if getattr(args, "json", False):
        payload: dict[str, object] = {
            "auto_update": resolved_config.models.auto_update,
            "refresh_hours": resolved_config.models.refresh_hours,
            "fetched_at": fetched_iso,
            "clis": clis_payload,
            "model_updates": list(resolution.updates),
            "new_models": list(resolution.new_models),
            "new_families": [
                {"cli": item.cli, "family": item.family, "model": item.model}
                for item in resolution.new_families
            ],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    auto_state = "attivo" if resolved_config.models.auto_update else "disattivato"
    print(f"Ultima lettura catalogo: {fetched_iso or 'mai'}")
    print(
        f"Aggiornamento automatico: {auto_state} "
        f"(ogni {resolved_config.models.refresh_hours} ore)"
    )
    for cli_id, info in clis_payload.items():
        cls_model = info["classifier"]
        cls_part = f" | classifier={cls_model}" if cls_model else ""
        print(
            f"- {cli_id}: cheap={info['cheap']} | default={info['default']} "
            f"| capable={info['capable']} | review={info['review']}{cls_part}"
        )
        raw_cli_cfg = raw_config.clis[cli_id]
        resolved_cli_cfg = resolved_config.clis[cli_id]
        raw_fallbacks = (
            raw_cli_cfg.cheap_fallback_model,
            raw_cli_cfg.default_fallback_model,
            raw_cli_cfg.capable_fallback_model,
            raw_cli_cfg.review_fallback_model,
        )
        if any(raw_fallbacks):
            cheap_fb = _format_fallback_entry(
                raw_cli_cfg.cheap_fallback_model,
                resolved_cli_cfg.cheap_fallback_model,
            )
            default_fb = _format_fallback_entry(
                raw_cli_cfg.default_fallback_model,
                resolved_cli_cfg.default_fallback_model,
            )
            capable_fb = _format_fallback_entry(
                raw_cli_cfg.capable_fallback_model,
                resolved_cli_cfg.capable_fallback_model,
            )
            review_fb = _format_fallback_entry(
                raw_cli_cfg.review_fallback_model,
                resolved_cli_cfg.review_fallback_model,
            )
            print(
                f"  Riserva: cheap={cheap_fb} | default={default_fb} "
                f"| capable={capable_fb} | review={review_fb}"
            )
        raw_cat = info["catalog"]
        cat_items = raw_cat if isinstance(raw_cat, list) else []
        cat_txt = ", ".join(str(item) for item in cat_items) if cat_items else "non disponibile"
        print(f"  Catalogo: {cat_txt}")

    if resolution.updates:
        print("Sostituzioni applicate:")
        for update in resolution.updates:
            print(f"  - {update}")

    if resolution.new_families:
        print("Nuove famiglie rilevate:")
        for item in resolution.new_families:
            print(
                f"  - {item.cli}: {item.family} ({item.model}) "
                f"— conferma con: ai-router models ack {item.family}"
            )
    else:
        print("Nessuna novità nei modelli.")
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    registry: AdapterRegistry | None = None,
    runner: ProcessRunner | None = None,
) -> int:
    """Entry point principale del comando ai-router."""
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        if args.command == "route":
            return _handle_route(args, registry=registry, runner=runner)
        if args.command == "run":
            return _handle_run(args, registry=registry, runner=runner)
        if args.command == "brief":
            return _handle_brief(args, registry=registry, runner=runner)
        if args.command == "plan":
            return _handle_plan(args, registry=registry, runner=runner)
        if args.command == "status":
            return _handle_status(args, registry=registry)
        if args.command == "setup":
            return _handle_setup(args, registry=registry, runner=runner)
        if args.command == "enable":
            return _handle_toggle(args, enabled=True)
        if args.command == "disable":
            return _handle_toggle(args, enabled=False)
        if args.command == "models":
            return _handle_models(args, registry=registry)
    except PlannerInterruptedError as exc:
        print(f"Errore: {exc}", file=sys.stderr)
        return INTERRUPT_EXIT_CODE
    except NoAvailableCliError as exc:
        print(f"Errore: {exc}", file=sys.stderr)
        if args.command in ("route", "run", "brief", "plan"):
            print(
                "Suggerimento: usa 'ai-router setup' per scegliere le CLI da collegare.",
                file=sys.stderr,
            )
        return 1
    except (ConfigError, PlannerError, ValueError) as exc:
        print(f"Errore: {exc}", file=sys.stderr)
        return 1

    parser.print_help(sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
