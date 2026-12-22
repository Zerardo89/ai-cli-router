"""Procedura guidata per collegare e verificare le CLI AI già installate."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from ai_router.adapters.base import CliAdapter
from ai_router.config import (
    CliConfig,
    load_config,
    resolve_writable_config_path,
    set_cli_enabled,
)
from ai_router.log import sanitize_text
from ai_router.model_ids import parse_model_id
from ai_router.process import (
    INTERRUPT_EXIT_CODE,
    Invocation,
    ProcessResult,
    resolve_executable,
    run_process,
)
from ai_router.registry import AdapterRegistry, create_default_registry

PROBE_PROMPT = "Rispondi solo con la parola OK."
PROBE_EFFORT = "low"
PROBE_TIMEOUT_SECONDS = 120
ERROR_EXCERPT_MAX_CHARS = 200
EXAMPLE_TRY_COMMAND = 'ai-router run "Spiega cosa fa questo progetto" --read-only'

_YES_ANSWERS = frozenset({"s", "si", "sì", "y", "yes"})
_NO_ANSWERS = frozenset({"n", "no"})

ProbeRunner = Callable[..., ProcessResult]
LoginRunner = Callable[[Sequence[str], Mapping[str, str]], int]


@dataclass(frozen=True)
class CliInspection:
    """Stato di una CLI configurata rilevato all'avvio della procedura."""

    cli_id: str
    config: CliConfig
    adapter: CliAdapter
    display_name: str
    installed: bool
    version: str | None


@dataclass(frozen=True)
class ProbeOutcome:
    """Esito della verifica (o salto verifica) per una CLI collegata."""

    cli_id: str
    display_name: str
    status: str
    detail: str | None = None
    login_command: str | None = None


def _write_line(stream: TextIO, text: str = "") -> None:
    stream.write(f"{text}\n")
    stream.flush()


def _is_interactive_stream(stream: TextIO) -> bool:
    isatty = getattr(stream, "isatty", None)
    if not callable(isatty):
        return False
    try:
        return bool(isatty())
    except (OSError, ValueError):
        return False


def _format_login_command(cli_cfg: CliConfig, adapter: CliAdapter) -> str | None:
    if not adapter.login_args:
        return None
    return " ".join([cli_cfg.executable, *adapter.login_args])


def _ask_yes_no(
    question: str,
    *,
    default: bool,
    input_stream: TextIO,
    output_stream: TextIO,
) -> bool:
    suffix = "[S/n]" if default else "[s/N]"
    while True:
        output_stream.write(f"{question} {suffix} ")
        output_stream.flush()
        raw = input_stream.readline()
        if raw == "":
            raise EOFError("Fine dell'input raggiunta.")
        normalized = raw.strip().lower()
        if not normalized:
            return default
        if normalized in _YES_ANSWERS:
            return True
        if normalized in _NO_ANSWERS:
            return False
        _write_line(output_stream, "Risposta non valida. Rispondi con s (sì) oppure n (no).")


def _inspect_clis(
    clis: Mapping[str, CliConfig],
    registry: AdapterRegistry,
) -> list[CliInspection]:
    inspections: list[CliInspection] = []
    for cli_id, cli_cfg in clis.items():
        adapter = registry.get(cli_id)
        if adapter is None:
            continue
        installed = adapter.is_available()
        version = adapter.get_version() if installed else None
        display_name = adapter.display_name.strip() or cli_id
        inspections.append(
            CliInspection(
                cli_id=cli_id,
                config=cli_cfg,
                adapter=adapter,
                display_name=display_name,
                installed=installed,
                version=version,
            )
        )
    return inspections


def _print_cli_overview(
    inspections: Sequence[CliInspection],
    output_stream: TextIO,
) -> None:
    _write_line(output_stream, "CLI rilevate:")
    for item in inspections:
        if item.installed:
            version_part = f" ({item.version})" if item.version else ""
            _write_line(
                output_stream,
                f"- {item.display_name} ({item.cli_id}): installata{version_part}",
            )
        elif item.adapter.install_url:
            _write_line(
                output_stream,
                f"- {item.display_name} ({item.cli_id}): non installata — "
                f"{item.adapter.install_url}",
            )
        else:
            _write_line(
                output_stream,
                f"- {item.display_name} ({item.cli_id}): non installata",
            )


def _save_selections(
    config_path: str | Path | None,
    inspections: Sequence[CliInspection],
    desired: Mapping[str, bool],
    *,
    has_existing_config: bool,
) -> Path:
    target_path = resolve_writable_config_path(config_path)
    written_path = target_path
    for item in inspections:
        want = desired[item.cli_id]
        if not has_existing_config or want != item.config.enabled:
            written_path = set_cli_enabled(config_path, item.cli_id, enabled=want)
    return written_path


def _extract_failure_detail(result: ProcessResult) -> str:
    for stream_text in (result.stderr_tail, result.stdout_tail):
        lines = [line.strip() for line in stream_text.splitlines() if line.strip()]
        if lines:
            return sanitize_text(lines[-1], max_chars=ERROR_EXCERPT_MAX_CHARS)
    if result.timed_out:
        return f"timeout scaduto dopo {PROBE_TIMEOUT_SECONDS} secondi"
    if not result.started:
        return "processo non avviato"
    if result.returncode == 0:
        return "risposta vuota"
    return f"codice di uscita {result.returncode}"


def run_login_process(
    argv: Sequence[str],
    extra_env: Mapping[str, str] | None = None,
) -> int:
    """Avvia la procedura ufficiale di accesso ereditando stdin/stdout/stderr."""
    if not argv:
        raise OSError("Comando di accesso vuoto.")
    resolved = resolve_executable(argv[0])
    if resolved is None:
        raise OSError(f"Eseguibile '{argv[0]}' non trovato nel PATH.")
    env = dict(os.environ)
    if extra_env:
        env.update(extra_env)
    completed = subprocess.run(
        [resolved, *argv[1:]],
        env=env,
        check=False,
    )
    return int(completed.returncode)


def _run_single_probe(
    item: CliInspection,
    runner: ProbeRunner,
) -> tuple[bool, str | None]:
    with tempfile.TemporaryDirectory(prefix="ai-router-setup-") as tmp_dir:
        invocation: Invocation = item.adapter.build_command(
            PROBE_PROMPT,
            item.config.cheap_model,
            PROBE_EFFORT,
            tmp_dir,
            read_only=True,
        )
        result = runner(
            invocation,
            cwd=tmp_dir,
            extra_env=item.adapter.build_env(),
            timeout_seconds=PROBE_TIMEOUT_SECONDS,
            stream_output=False,
        )
    if result.interrupted:
        raise KeyboardInterrupt
    if result.returncode == 0 and not result.timed_out and result.stdout_tail.strip():
        return True, None
    return False, _extract_failure_detail(result)


def _probe_and_maybe_login(
    item: CliInspection,
    *,
    interactive: bool,
    runner: ProbeRunner,
    login_runner: LoginRunner,
    input_stream: TextIO,
    output_stream: TextIO,
) -> ProbeOutcome:
    login_cmd = _format_login_command(item.config, item.adapter)
    _write_line(output_stream, f"Prova di {item.display_name}...")
    ok, detail = _run_single_probe(item, runner)
    if ok:
        _write_line(output_stream, f"  {item.display_name}: OK")
        return ProbeOutcome(
            cli_id=item.cli_id,
            display_name=item.display_name,
            status="ok",
            login_command=login_cmd,
        )

    _write_line(output_stream, f"  {item.display_name}: errore — {detail}")
    if not interactive:
        if login_cmd is not None:
            _write_line(output_stream, f"  Per accedere manualmente esegui: {login_cmd}")
        return ProbeOutcome(
            cli_id=item.cli_id,
            display_name=item.display_name,
            status="failed",
            detail=detail,
            login_command=login_cmd,
        )

    if not item.adapter.login_args:
        return ProbeOutcome(
            cli_id=item.cli_id,
            display_name=item.display_name,
            status="failed",
            detail=detail,
            login_command=None,
        )

    want_login = _ask_yes_no(
        f"Avvio l'accesso a {item.display_name}? Si apre la procedura ufficiale.",
        default=True,
        input_stream=input_stream,
        output_stream=output_stream,
    )
    if not want_login:
        return ProbeOutcome(
            cli_id=item.cli_id,
            display_name=item.display_name,
            status="failed",
            detail=detail,
            login_command=login_cmd,
        )

    login_argv = [item.adapter.executable, *item.adapter.login_args]
    login_env = item.adapter.build_env()
    try:
        login_rc = login_runner(login_argv, login_env)
    except OSError as exc:
        safe_err = sanitize_text(str(exc), max_chars=ERROR_EXCERPT_MAX_CHARS)
        _write_line(
            output_stream,
            f"  Impossibile avviare l'accesso per {item.display_name}: {safe_err}",
        )
        return ProbeOutcome(
            cli_id=item.cli_id,
            display_name=item.display_name,
            status="failed",
            detail=detail,
            login_command=login_cmd,
        )

    if login_rc != 0:
        _write_line(
            output_stream,
            f"  Accesso a {item.display_name} terminato con codice {login_rc}.",
        )
        return ProbeOutcome(
            cli_id=item.cli_id,
            display_name=item.display_name,
            status="failed",
            detail=detail,
            login_command=login_cmd,
        )

    _write_line(output_stream, f"Nuova prova di {item.display_name}...")
    retry_ok, retry_detail = _run_single_probe(item, runner)
    if retry_ok:
        _write_line(output_stream, f"  {item.display_name}: OK")
        return ProbeOutcome(
            cli_id=item.cli_id,
            display_name=item.display_name,
            status="ok",
            login_command=login_cmd,
        )

    _write_line(output_stream, f"  {item.display_name}: errore — {retry_detail}")
    return ProbeOutcome(
        cli_id=item.cli_id,
        display_name=item.display_name,
        status="failed",
        detail=retry_detail,
        login_command=login_cmd,
    )


def _configured_fallback_models(cli_cfg: CliConfig) -> tuple[str, ...]:
    raw_models = (
        cli_cfg.cheap_fallback_model,
        cli_cfg.default_fallback_model,
        cli_cfg.capable_fallback_model,
        cli_cfg.review_fallback_model,
    )
    return tuple(dict.fromkeys(model.strip() for model in raw_models if model.strip()))


def _format_fallback_summary_line(
    item: CliInspection,
    fallbacks: Sequence[str],
) -> str:
    try:
        raw_catalog = item.adapter.list_models()
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        raw_catalog = None

    if raw_catalog is None:
        return (
            f"- Riserva {item.display_name}: catalogo non leggibile, "
            "la riserva sarà verificata al primo uso"
        )

    cleaned_catalog = tuple(
        dict.fromkeys(model.strip() for model in raw_catalog if model.strip())
    )
    catalog_set = set(cleaned_catalog)
    best_by_family: dict[str, tuple[tuple[int, ...], str]] = {}
    for model_id in cleaned_catalog:
        family, version = parse_model_id(model_id)
        if not family:
            continue
        prev = best_by_family.get(family)
        if prev is None or version > prev[0]:
            best_by_family[family] = (version, model_id)

    available_models: list[str] = []
    skipped_models: list[str] = []
    for model_id in fallbacks:
        family, version = parse_model_id(model_id)
        best_entry = best_by_family.get(family) if family else None
        if best_entry is not None:
            best_version, best_model = best_entry
            chosen = (
                best_model
                if (best_version > version or model_id not in catalog_set)
                else model_id
            )
            available_models.append(chosen)
        elif model_id in catalog_set:
            available_models.append(model_id)
        else:
            skipped_models.append(model_id)

    unique_available = tuple(dict.fromkeys(available_models))
    unique_skipped = tuple(dict.fromkeys(skipped_models))
    if not unique_available:
        return (
            f"- Riserva {item.display_name}: "
            "nessun modello di riserva nel catalogo, verrà saltata"
        )

    line = (
        f"- Riserva {item.display_name} (quota Gemini esaurita): "
        f"disponibili {', '.join(unique_available)}"
    )
    if unique_skipped:
        line += f"; saltati (assenti dal catalogo): {', '.join(unique_skipped)}"
    return line


def _print_summary(
    inspections: Sequence[CliInspection],
    desired: Mapping[str, bool],
    outcomes: Sequence[ProbeOutcome],
    output_stream: TextIO,
) -> None:
    working = [item for item in outcomes if item.status == "ok"]
    pending_or_failed = [item for item in outcomes if item.status != "ok"]
    disconnected = [item for item in inspections if not desired[item.cli_id]]

    _write_line(output_stream)
    _write_line(output_stream, "Riepilogo configurazione:")

    working_txt = (
        ", ".join(f"{item.display_name} ({item.cli_id})" for item in working)
        if working
        else "nessuna"
    )
    _write_line(output_stream, f"- Collegate e funzionanti: {working_txt}")

    if pending_or_failed:
        _write_line(output_stream, "- Collegate ma non verificate/non funzionanti:")
        for item in pending_or_failed:
            if item.status == "skipped":
                _write_line(
                    output_stream,
                    f"  * {item.display_name} ({item.cli_id}): non verificata",
                )
            elif item.login_command is not None:
                _write_line(
                    output_stream,
                    f"  * {item.display_name} ({item.cli_id}): non funzionante "
                    f"(accedi a mano con: {item.login_command})",
                )
            else:
                _write_line(
                    output_stream,
                    f"  * {item.display_name} ({item.cli_id}): non funzionante",
                )
    else:
        _write_line(output_stream, "- Collegate ma non verificate/non funzionanti: nessuna")

    disc_txt = (
        ", ".join(f"{item.display_name} ({item.cli_id})" for item in disconnected)
        if disconnected
        else "nessuna"
    )
    _write_line(output_stream, f"- Non collegate: {disc_txt}")

    for inspection in inspections:
        if not desired.get(inspection.cli_id, False) or not inspection.installed:
            continue
        fallbacks = _configured_fallback_models(inspection.config)
        if not fallbacks:
            continue
        _write_line(output_stream, _format_fallback_summary_line(inspection, fallbacks))

    if any(item.status == "failed" for item in outcomes):
        _write_line(
            output_stream,
            "Avviso: configurazione salvata, ma alcune CLI collegate non hanno superato la prova.",
        )

    _write_line(output_stream)
    _write_line(output_stream, f"Prova: {EXAMPLE_TRY_COMMAND}")


def _parse_clis_option(
    raw_clis: str,
    inspections: Sequence[CliInspection],
    error_stream: TextIO,
) -> tuple[str, ...] | None:
    raw_parts = [part.strip() for part in raw_clis.split(",")]
    if not raw_clis.strip() or any(not part for part in raw_parts):
        _write_line(
            error_stream,
            "Errore: --clis richiede almeno un nome CLI valido "
            "(esempio: claude-code,antigravity).",
        )
        return None

    requested = tuple(dict.fromkeys(raw_parts))
    by_id = {item.cli_id: item for item in inspections}

    unknown = [name for name in requested if name not in by_id]
    if unknown:
        valid_txt = ", ".join(by_id.keys())
        _write_line(
            error_stream,
            f"Errore: CLI non riconosciute in --clis: {', '.join(unknown)}. "
            f"CLI disponibili: {valid_txt}.",
        )
        return None

    missing = [by_id[name] for name in requested if not by_id[name].installed]
    if missing:
        missing_txt = ", ".join(f"{item.display_name} ({item.cli_id})" for item in missing)
        _write_line(
            error_stream,
            f"Errore: le seguenti CLI non sono installate: {missing_txt}.",
        )
        for item in missing:
            if item.adapter.install_url:
                _write_line(error_stream, f"  - {item.display_name}: {item.adapter.install_url}")
        return None

    return requested


def run_setup(
    *,
    config_path: str | Path | None = None,
    clis: str | None = None,
    skip_test: bool = False,
    registry: AdapterRegistry | None = None,
    runner: ProbeRunner | None = None,
    login_runner: LoginRunner | None = None,
    input_stream: TextIO | None = None,
    output_stream: TextIO | None = None,
    error_stream: TextIO | None = None,
) -> int:
    """Esegue la procedura guidata (o non interattiva con `--clis`) di ai-router."""
    in_stream = input_stream if input_stream is not None else sys.stdin
    out_stream = output_stream if output_stream is not None else sys.stdout
    err_stream = error_stream if error_stream is not None else sys.stderr
    active_runner: ProbeRunner = runner if runner is not None else run_process
    active_login_runner: LoginRunner = (
        login_runner if login_runner is not None else run_login_process
    )

    config = load_config(config_path)
    active_registry = registry if registry is not None else create_default_registry(config)
    inspections = _inspect_clis(config.clis, active_registry)

    interactive = clis is None
    if interactive and not _is_interactive_stream(in_stream):
        _write_line(
            err_stream,
            "Errore: l'input non è interattivo. Specifica le CLI da collegare con "
            "--clis (esempio: ai-router setup --clis claude-code,antigravity).",
        )
        return 1

    has_existing_config = resolve_writable_config_path(config_path).is_file()
    saved = False

    try:
        if clis is not None:
            requested = _parse_clis_option(clis, inspections, err_stream)
            if requested is None:
                return 1
            requested_set = set(requested)
            desired = {item.cli_id: (item.cli_id in requested_set) for item in inspections}
        else:
            _write_line(out_stream, "Configurazione guidata di ai-router")
            _write_line(
                out_stream,
                "Usa le CLI già installate sul PC con i tuoi account: "
                "non chiede né salva password o chiavi.",
            )
            _write_line(out_stream)
            _print_cli_overview(inspections, out_stream)
            _write_line(out_stream)

            installed_items = [item for item in inspections if item.installed]
            if not installed_items:
                _write_line(
                    out_stream,
                    "Nessuna CLI AI installata trovata. Installane almeno una dai link "
                    "indicati sopra e poi rilancia 'ai-router setup'.",
                )
                return 1

            missing_items = [item for item in inspections if not item.installed]
            if missing_items:
                _write_line(
                    out_stream,
                    "Le CLI non installate restano disattivate. Rilancia 'ai-router setup' "
                    "dopo averle installate.",
                )

            selected_map: dict[str, bool] = {}
            for attempt in range(2):
                selected_map = {}
                for item in installed_items:
                    default_yes = item.config.enabled if has_existing_config else True
                    selected_map[item.cli_id] = _ask_yes_no(
                        f"Vuoi collegare {item.display_name}?",
                        default=default_yes,
                        input_stream=in_stream,
                        output_stream=out_stream,
                    )
                if any(selected_map.values()):
                    break
                if attempt == 0:
                    _write_line(
                        out_stream,
                        "Serve almeno una CLI collegata per usare ai-router. Riproviamo.",
                    )
                else:
                    _write_line(
                        out_stream,
                        "Nessuna CLI selezionata. Nessuna modifica salvata.",
                    )
                    return 1

            desired = {item.cli_id: selected_map.get(item.cli_id, False) for item in inspections}

        written_path = _save_selections(
            config_path,
            inspections,
            desired,
            has_existing_config=has_existing_config,
        )
        saved = True
        _write_line(out_stream, f"Configurazione salvata in {written_path}.")

        selected_items = [item for item in inspections if desired[item.cli_id]]
        if skip_test:
            should_test = False
        elif interactive:
            should_test = _ask_yes_no(
                "Provo se rispondono? Usa una piccola parte della quota.",
                default=True,
                input_stream=in_stream,
                output_stream=out_stream,
            )
        else:
            should_test = True

        outcomes: list[ProbeOutcome] = []
        for item in selected_items:
            if not should_test:
                outcomes.append(
                    ProbeOutcome(
                        cli_id=item.cli_id,
                        display_name=item.display_name,
                        status="skipped",
                        login_command=_format_login_command(item.config, item.adapter),
                    )
                )
            else:
                outcomes.append(
                    _probe_and_maybe_login(
                        item,
                        interactive=interactive,
                        runner=active_runner,
                        login_runner=active_login_runner,
                        input_stream=in_stream,
                        output_stream=out_stream,
                    )
                )

        _print_summary(inspections, desired, outcomes, out_stream)
        return 0
    except KeyboardInterrupt:
        if saved:
            _write_line(
                err_stream,
                "\nConfigurazione interrotta dall'utente. Le scelte salvate restano attive.",
            )
        else:
            _write_line(
                err_stream,
                "\nConfigurazione interrotta dall'utente. Nessuna modifica salvata.",
            )
        return INTERRUPT_EXIT_CODE
    except EOFError:
        if saved:
            _write_line(
                err_stream,
                "\nFine input raggiunta. Le scelte salvate restano attive.",
            )
        else:
            _write_line(
                err_stream,
                "\nFine input raggiunta. Nessuna modifica salvata.",
            )
        return 1
