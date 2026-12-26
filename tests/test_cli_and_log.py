"""Test per interfaccia CLI, fallback sicuro in run e registro JSONL."""

from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path

import pytest

from ai_router import cli
from ai_router.config import get_user_config_path, get_user_data_dir, load_config
from ai_router.log import log_decision, sanitize_text
from ai_router.process import Invocation, ProcessResult
from ai_router.registry import AdapterRegistry
from ai_router.router import Route
from tests.conftest import CatalogFakeAdapter, FakeAdapter, make_fake_registry


def test_cli_disable_without_config_uses_user_home_and_routes_safely(
    capsys: pytest.CaptureFixture[str],
) -> None:
    rc_disable = cli.main(["disable", "codex"])
    assert rc_disable == 0
    assert get_user_config_path().is_file()
    capsys.readouterr()

    registry = make_fake_registry(available={"antigravity": False, "codex": True})
    rc_route = cli.main(
        ["route", "--rules", "Implementa il modulo log", "--json"],
        registry=registry,
    )
    assert rc_route == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["cli"] == "claude-code"
    assert payload["fallback_used"] is True


def test_cli_route_all_disabled_returns_nonzero_exit_code(
    temp_config_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for cli_id in ("claude-code", "codex", "antigravity"):
        assert cli.main(["disable", cli_id, "--config", str(temp_config_path)]) == 0

    rc = cli.main(
        ["route", "--rules", "Spiega il codice", "--config", str(temp_config_path)],
        registry=make_fake_registry(),
    )
    assert rc != 0
    assert "Errore:" in capsys.readouterr().err


def test_cli_status_json_shows_local_quota_messages(
    temp_config_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rc = cli.main(
        ["status", "--config", str(temp_config_path), "--json"],
        registry=make_fake_registry(available={"codex": False}),
    )
    assert rc == 0
    rows = json.loads(capsys.readouterr().out)
    by_id = {row["cli"]: row for row in rows}
    assert by_id["antigravity"]["available"] is True
    assert by_id["codex"]["available"] is False
    assert "non leggibile" in by_id["claude-code"]["quota"]
    assert "non leggibile" in by_id["codex"]["quota"]


def test_run_fallback_when_process_not_started(
    temp_config_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seen: list[str] = []

    def fake_runner(invocation: Invocation, **_kwargs: object) -> ProcessResult:
        seen.append(invocation.argv[0])
        if invocation.argv[0] == "antigravity":
            return ProcessResult(
                returncode=127,
                started=False,
                timed_out=False,
                stdout_tail="",
                stderr_tail="non trovato",
            )
        print("RISPOSTA_FINALE")
        return ProcessResult(
            returncode=0,
            started=True,
            timed_out=False,
            stdout_tail="RISPOSTA_FINALE\n",
            stderr_tail="",
        )

    rc = cli.main(
        ["run", "--rules", "Implementa parser", "--config", str(temp_config_path)],
        registry=make_fake_registry(),
        runner=fake_runner,
    )
    assert rc == 0
    assert seen == ["antigravity", "codex"]
    captured = capsys.readouterr()
    assert captured.out.strip() == "RISPOSTA_FINALE"
    assert "[ai-router] Tentativo: cli=antigravity" in captured.err
    assert "[ai-router] Passaggio a: cli=codex" in captured.err
    log_file = get_user_data_dir() / "logs" / "decisions.jsonl"
    assert len(log_file.read_text(encoding="utf-8").splitlines()) == 2


def test_run_fallback_on_read_only_nonzero_exit(
    temp_config_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seen: list[str] = []

    def fake_runner(invocation: Invocation, **_kwargs: object) -> ProcessResult:
        seen.append(invocation.argv[0])
        if invocation.argv[0] == "claude-code":
            return ProcessResult(
                returncode=2,
                started=True,
                timed_out=False,
                stdout_tail="",
                stderr_tail="errore generico in lettura",
            )
        return ProcessResult(
            returncode=0,
            started=True,
            timed_out=False,
            stdout_tail="",
            stderr_tail="",
        )

    rc = cli.main(
        [
            "run",
            "--rules",
            "Spiega come funziona?",
            "--config",
            str(temp_config_path),
            "--no-log",
        ],
        registry=make_fake_registry(),
        runner=fake_runner,
    )
    assert rc == 0
    assert seen == ["claude-code", "codex"]
    capsys.readouterr()


@pytest.mark.parametrize(
    "stderr_msg",
    [
        "Error: model not found",
        "Error: authentication failed, please log in",
        "ERROR: status 429 quota exceeded",
        (
            "error: Individual quota reached. Please upgrade your subscription "
            "to increase your limits. Resets in 2h27m58s."
        ),
        "Error: RESOURCE_EXHAUSTED (code 429): Individual quota reached.",
    ],
)
def test_run_fallback_on_write_with_safe_stderr_pattern(
    temp_config_path: Path,
    stderr_msg: str,
) -> None:
    seen: list[str] = []

    def fake_runner(invocation: Invocation, **_kwargs: object) -> ProcessResult:
        seen.append(invocation.argv[0])
        if invocation.argv[0] == "antigravity":
            return ProcessResult(
                returncode=1,
                started=True,
                timed_out=False,
                stdout_tail="",
                stderr_tail=stderr_msg,
            )
        return ProcessResult(
            returncode=0,
            started=True,
            timed_out=False,
            stdout_tail="",
            stderr_tail="",
        )

    rc = cli.main(
        [
            "run",
            "--rules",
            "Implementa funzione",
            "--config",
            str(temp_config_path),
            "--no-log",
        ],
        registry=make_fake_registry(),
        runner=fake_runner,
    )
    assert rc == 0
    assert seen == ["antigravity", "codex"]


def test_run_stops_without_fallback_on_unsafe_write_error(
    temp_config_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seen: list[str] = []

    def fake_runner(invocation: Invocation, **_kwargs: object) -> ProcessResult:
        seen.append(invocation.argv[0])
        return ProcessResult(
            returncode=3,
            started=True,
            timed_out=False,
            stdout_tail="",
            stderr_tail="syntax error after editing partial files",
        )

    rc = cli.main(
        [
            "run",
            "--rules",
            "Implementa funzione",
            "--config",
            str(temp_config_path),
            "--no-log",
        ],
        registry=make_fake_registry(),
        runner=fake_runner,
    )
    assert rc == 3
    assert seen == ["antigravity"]
    err = capsys.readouterr().err
    assert "modificati in parte" in err


@pytest.mark.parametrize(
    ("timed_out", "interrupted", "code"),
    [(True, False, 124), (False, True, 130)],
)
def test_run_never_falls_back_after_timeout_or_ctrl_c(
    temp_config_path: Path,
    timed_out: bool,
    interrupted: bool,
    code: int,
) -> None:
    seen: list[str] = []

    def fake_runner(invocation: Invocation, **_kwargs: object) -> ProcessResult:
        seen.append(invocation.argv[0])
        return ProcessResult(
            returncode=code,
            started=True,
            timed_out=timed_out,
            stdout_tail="",
            stderr_tail="",
            interrupted=interrupted,
        )

    rc = cli.main(
        [
            "run",
            "--rules",
            "Spiega come funziona?",
            "--config",
            str(temp_config_path),
            "--no-log",
        ],
        registry=make_fake_registry(),
        runner=fake_runner,
    )
    assert rc == code
    assert seen == ["claude-code"]


@pytest.mark.parametrize(
    ("stdout_msg", "stderr_msg"),
    [
        (
            "",
            "\n".join(
                [
                    'error: invalid model selection (--model "x" --effort ""): '
                    "model x is not recognized as a known model",
                    *[f"  - model-{idx}" for idx in range(25)],
                ]
            ),
        ),
        (
            "",
            "user: modifica file.py\n"
            "thinking: avvio\n"
            'ERROR: {"type":"error","status":400,"error":{"type":"invalid_request_error",'
            '"message":"The \'x\' model is not supported when using Codex with a ChatGPT '
            'account.","code":"model_not_found"}}',
        ),
        (
            "There's an issue with the selected model (x). "
            "It may not exist or you may not have access to it.",
            "",
        ),
    ],
)
def test_run_fallback_on_real_model_errors_agy_codex_claude(
    temp_config_path: Path,
    stdout_msg: str,
    stderr_msg: str,
) -> None:
    seen: list[str] = []

    def fake_runner(invocation: Invocation, **_kwargs: object) -> ProcessResult:
        seen.append(invocation.argv[0])
        if invocation.argv[0] == "antigravity":
            return ProcessResult(
                returncode=1,
                started=True,
                timed_out=False,
                stdout_tail=stdout_msg,
                stderr_tail=stderr_msg,
            )
        return ProcessResult(
            returncode=0,
            started=True,
            timed_out=False,
            stdout_tail="",
            stderr_tail="",
        )

    rc = cli.main(
        [
            "run",
            "--rules",
            "Implementa funzione",
            "--config",
            str(temp_config_path),
            "--no-log",
        ],
        registry=make_fake_registry(),
        runner=fake_runner,
    )
    assert rc == 0
    assert seen == ["antigravity", "codex"]


@pytest.mark.parametrize(
    ("stdout_msg", "stderr_msg"),
    [
        (
            "",
            "\n".join(
                [
                    "sessione avviata",
                    "user: gestisci errore quota exceeded e status 429 nella richiesta",
                    "assistant: modifico il file auth.py",
                    "riga 4",
                    "riga 5",
                    "riga 6",
                    "riga 7",
                    "fallimento generico durante il test",
                ]
            ),
        ),
        (
            "",
            "assistant: quota exceeded 429 nella conversazione\nfallimento finale",
        ),
        (
            "There's an issue with the selected model " + ("x" * 600),
            "",
        ),
    ],
)
def test_run_no_fallback_when_quota_or_429_outside_error_lines(
    temp_config_path: Path,
    capsys: pytest.CaptureFixture[str],
    stdout_msg: str,
    stderr_msg: str,
) -> None:
    seen: list[str] = []

    def fake_runner(invocation: Invocation, **_kwargs: object) -> ProcessResult:
        seen.append(invocation.argv[0])
        return ProcessResult(
            returncode=1,
            started=True,
            timed_out=False,
            stdout_tail=stdout_msg,
            stderr_tail=stderr_msg,
        )

    rc = cli.main(
        [
            "run",
            "--rules",
            "Implementa funzione",
            "--config",
            str(temp_config_path),
            "--no-log",
        ],
        registry=make_fake_registry(),
        runner=fake_runner,
    )
    assert rc == 1
    assert seen == ["antigravity"]
    assert "modificati in parte" in capsys.readouterr().err


def test_log_default_omits_prompt_text_and_logs_length(tmp_path: Path) -> None:
    log_file = tmp_path / "decisions.jsonl"
    route = Route(cli="antigravity", model="gemini-helium", effort="medium", motivo="test")
    prompt = "Testo riservato da non salvare"

    log_decision(log_file, prompt, route, mode="route")
    record = json.loads(log_file.read_text(encoding="utf-8").splitlines()[0])
    assert record["prompt_length"] == len(prompt)
    assert "prompt_preview" not in record
    assert prompt not in log_file.read_text(encoding="utf-8")


def test_log_redacts_all_secret_patterns_when_log_prompt_enabled(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AI_ROUTER_TEST_SECRET_ENV", "valore-env-da-non-loggare")
    fake_jwt = "eyJ" + "hbGciOiJIUzI1NiJ9" + "." + "eyJzdWIiOiIxMjMifQ" + "." + "fakesig123"
    fake_sbp = "sbp_" + "0000" + "1111" + "2222"
    fake_sb_sec = "sb_" + "secret_" + "0000" + "1111"
    fake_akia = "AKIA" + "0000" + "1111" + "2222" + "3333"
    fake_ghpat = "github_" + "pat_" + "0000" + "1111" + "2222"
    fake_sk = "sk-" + "fake" + "12345678"
    fake_url = "postgres://utente:" + "finta" + "pass9" + "@localhost:5432/db"
    fake_pem = (
        "-----BEGIN "
        + "FAKE PRIVATE KEY-----\n"
        + "AAAA"
        + "BBBB\n"
        + "-----END "
        + "FAKE PRIVATE KEY-----"
    )
    fake_pw_it = "la password " + "è " + "fintapass1"
    fake_pw_it2 = "la password " + "e' " + "fintapass2"
    fake_pw_en = "the password " + "is " + "fintapass3"

    full_text = " | ".join(
        [
            fake_jwt,
            fake_sbp,
            fake_sb_sec,
            fake_akia,
            fake_ghpat,
            fake_sk,
            fake_url,
            fake_pem,
            fake_pw_it,
            fake_pw_it2,
            fake_pw_en,
        ]
    )
    redacted = sanitize_text(full_text)
    for sensitive in (
        "fakesig123",
        "000011112222",
        "00001111",
        "12345678",
        "fintapass9",
        "AAAABBBB",
        "fintapass1",
        "fintapass2",
        "fintapass3",
        "valore-env-da-non-loggare",
    ):
        assert sensitive not in redacted
    assert "postgres://utente:[REDACTED]@localhost:5432/db" in redacted

    log_file = tmp_path / "decisions.jsonl"
    route = Route(cli="antigravity", model="gemini-helium", effort="medium", motivo="test")
    log_decision(log_file, fake_sbp, route, mode="route", log_prompt=True, max_prompt_chars=80)
    saved = log_file.read_text(encoding="utf-8")
    assert "000011112222" not in saved
    assert "[REDACTED]" in saved
    assert os.environ["AI_ROUTER_TEST_SECRET_ENV"] == "valore-env-da-non-loggare"


def test_log_write_error_warns_without_blocking(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("file", encoding="utf-8")
    bad_log = blocker / "decisions.jsonl"

    cfg_file = tmp_path / "cfg.toml"
    cfg_file.write_text(f'[general]\nlog_path = "{bad_log.as_posix()}"\n', encoding="utf-8")

    rc = cli.main(
        ["route", "--rules", "Spiega questo file", "--config", str(cfg_file)],
        registry=make_fake_registry(),
    )
    assert rc == 0
    captured = capsys.readouterr()
    assert "Avviso: impossibile scrivere il registro" in captured.err
    assert "CLI: claude-code" in captured.out


def test_log_redacts_password_e_apostrophe_without_false_positive() -> None:
    assert "abc" not in sanitize_text("password e' abc")
    assert "abc" not in sanitize_text("password è abc")
    assert "abc" not in sanitize_text("password is abc")
    assert sanitize_text("password isolation") == "password isolation"


def test_run_with_reserve_logs_motivo_and_shows_attempt_line(
    temp_config_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    registry = make_fake_registry()
    registry.register(
        FakeAdapter(
            "antigravity",
            exhausted_models=("gemini-helium",),
            supported_models=(
                "gemini-helium",
                "gemini-4-neon",
                "claude-sonnet-5-5",
                "claude-opus-5-5",
            ),
        )
    )
    seen_invocations: list[list[str]] = []

    def fake_runner(invocation: Invocation, **_kwargs: object) -> ProcessResult:
        seen_invocations.append(list(invocation.argv))
        return ProcessResult(
            returncode=0,
            started=True,
            timed_out=False,
            stdout_tail="OK\n",
            stderr_tail="",
        )

    rc = cli.main(
        ["run", "--rules", "Implementa parser", "--config", str(temp_config_path)],
        registry=registry,
        runner=fake_runner,
    )
    assert rc == 0
    assert seen_invocations == [
        [
            "antigravity",
            "--model",
            "claude-sonnet-5-5",
            "--mode",
            "write",
            "--effort",
            "medium",
        ]
    ]

    err = capsys.readouterr().err
    expected_note = "riserva=claude-sonnet-5-5 (quota gemini-helium esaurita)"
    assert "[ai-router] Tentativo: cli=antigravity | modello=claude-sonnet-5-5" in err
    assert expected_note in err

    log_file = get_user_data_dir() / "logs" / "decisions.jsonl"
    lines = log_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["cli"] == "antigravity"
    assert record["model"] == "claude-sonnet-5-5"
    assert record["fallback_used"] is True
    assert expected_note in record["motivo"]


def _make_models_catalog_registry(
    antigravity_catalog: tuple[str, ...] | None,
) -> AdapterRegistry:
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
    registry.register(
        CatalogFakeAdapter(
            "antigravity",
            catalog=antigravity_catalog,
            supported_models=("gemini-helium", "gemini-4-neon"),
        )
    )
    return registry


def test_models_set_fallback_writes_key_and_preserves_file(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cfg_path = tmp_path / "config.toml"
    original_text = (
        "# commento iniziale\n"
        "[clis.antigravity]\n"
        'default_model = "gemini-helium"\n'
        'capable_fallback_model = "claude-sonnet-5-5"  # nota\n'
        'cheap_fallback_model = ""\n'
        "\n"
        "[clis.claude-code]\n"
        "enabled = true\n"
    )
    cfg_path.write_bytes(original_text.encode("utf-8"))

    registry = _make_models_catalog_registry(
        ("gemini-helium", "gemini-4-neon", "claude-sonnet-5-5", "claude-opus-5-5")
    )

    rc = cli.main(
        [
            "models",
            "set",
            "antigravity",
            "capable-fallback",
            "claude-opus-5-5",
            "--config",
            str(cfg_path),
        ],
        registry=registry,
    )
    assert rc == 0
    expected_text = original_text.replace(
        'capable_fallback_model = "claude-sonnet-5-5"  # nota',
        'capable_fallback_model = "claude-opus-5-5"  # nota',
    )
    assert cfg_path.read_bytes() == expected_text.encode("utf-8")
    loaded = load_config(cfg_path)
    assert loaded.clis["antigravity"].capable_fallback_model == "claude-opus-5-5"
    assert loaded.clis["antigravity"].cheap_fallback_model == ""
    capsys.readouterr()

    rc_bad = cli.main(
        [
            "models",
            "set",
            "antigravity",
            "capable-fallback",
            "modello-assente",
            "--config",
            str(cfg_path),
        ],
        registry=registry,
    )
    assert rc_bad == 1
    assert "non presente nel catalogo" in capsys.readouterr().err


def test_models_json_includes_resolved_fallback_fields(
    temp_config_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    registry = _make_models_catalog_registry(
        ("gemini-helium", "gemini-4-neon", "claude-sonnet-5-5", "claude-opus-5-5")
    )
    rc = cli.main(
        ["models", "--json", "--config", str(temp_config_path)],
        registry=registry,
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    agy = payload["clis"]["antigravity"]
    assert agy["cheap_fallback"] == "claude-sonnet-5-5"
    assert agy["default_fallback"] == "claude-sonnet-5-5"
    assert agy["capable_fallback"] == "claude-opus-5-5"
    assert agy["review_fallback"] == "claude-opus-5-5"

    claude = payload["clis"]["claude-code"]
    assert claude["cheap_fallback"] == ""
    assert claude["default_fallback"] == ""
    assert claude["capable_fallback"] == ""
    assert claude["review_fallback"] == ""


def test_models_text_shows_reserve_line_only_when_configured(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text(
        '[clis.antigravity]\ncheap_fallback_model = ""\n',
        encoding="utf-8",
    )

    registry_full = _make_models_catalog_registry(
        ("gemini-helium", "gemini-4-neon", "claude-sonnet-5-5", "claude-opus-5-5")
    )
    rc_full = cli.main(
        ["models", "--config", str(cfg_path)],
        registry=registry_full,
    )
    assert rc_full == 0
    out_full = capsys.readouterr().out
    lines_full = out_full.splitlines()
    expected_agy_reserve = (
        "  Riserva: cheap=- | default=claude-sonnet-5-5 "
        "| capable=claude-opus-5-5 | review=claude-opus-5-5"
    )
    assert expected_agy_reserve in lines_full

    agy_idx = next(i for i, line in enumerate(lines_full) if line.startswith("- antigravity:"))
    assert lines_full[agy_idx + 1] == expected_agy_reserve
    assert lines_full[agy_idx + 2].startswith("  Catalogo:")

    claude_idx = next(i for i, line in enumerate(lines_full) if line.startswith("- claude-code:"))
    assert lines_full[claude_idx + 1].startswith("  Catalogo:")
    assert sum(1 for line in lines_full if line.startswith("  Riserva:")) == 1


def test_models_text_shows_missing_skipped_reserve_without_claude_catalog(
    temp_config_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    registry_no_claude = _make_models_catalog_registry(
        ("gemini-helium", "gemini-4-neon")
    )
    rc = cli.main(
        ["models", "--config", str(temp_config_path)],
        registry=registry_no_claude,
    )
    assert rc == 0
    out = capsys.readouterr().out
    expected_line = (
        "  Riserva: cheap=claude-sonnet-5-5 (assente, saltata) "
        "| default=claude-sonnet-5-5 (assente, saltata) "
        "| capable=claude-opus-5-5 (assente, saltata) "
        "| review=claude-opus-5-5 (assente, saltata)"
    )
    assert expected_line in out.splitlines()
    assert sum(1 for line in out.splitlines() if line.startswith("  Riserva:")) == 1


def _set_stdin_utf8(monkeypatch: pytest.MonkeyPatch, data: bytes) -> None:
    """Simula `sys.stdin` come flusso di testo UTF-8 con `.buffer` binario."""
    stream = io.TextIOWrapper(io.BytesIO(data), encoding="utf-8")
    monkeypatch.setattr(sys, "stdin", stream)


def test_route_prompt_dash_reads_text_from_stdin(
    temp_config_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Con '-' preso alla lettera la richiesta sarebbe in sola lettura; il verbo
    # «Implementa» nel testo letto da stdin (con BOM e accenti) la rende una scrittura.
    _set_stdin_utf8(monkeypatch, "﻿Implementa la funzione perché è già così\n".encode())
    rc = cli.main(
        ["route", "-", "--rules", "--json", "--config", str(temp_config_path)],
        registry=make_fake_registry(),
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["read_only"] is False
    assert payload["command"][payload["command"].index("--mode") + 1] == "write"


@pytest.mark.parametrize("command", ["route", "run"])
@pytest.mark.parametrize("stdin_data", [b"", b"  \r\n\t "])
def test_prompt_dash_with_empty_stdin_fails_with_error(
    command: str,
    stdin_data: bytes,
    temp_config_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _set_stdin_utf8(monkeypatch, stdin_data)

    def fail_runner(invocation: Invocation, **_kwargs: object) -> ProcessResult:
        raise AssertionError(f"nessuna CLI deve partire: {invocation.argv}")

    rc = cli.main(
        [command, "-", "--rules", "--config", str(temp_config_path)],
        registry=make_fake_registry(),
        runner=fail_runner,
    )
    assert rc == 1
    err = capsys.readouterr().err
    assert "Errore:" in err
    assert "prompt" in err


def test_run_prompt_dash_passes_stdin_text_to_chosen_cli(
    temp_config_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    text = "Implementa il parser: gestisci \"virgolette\" e l'accento di perché"
    _set_stdin_utf8(monkeypatch, f"{text}\n".encode())
    received: list[Invocation] = []

    def fake_runner(invocation: Invocation, **_kwargs: object) -> ProcessResult:
        received.append(invocation)
        return ProcessResult(
            returncode=0,
            started=True,
            timed_out=False,
            stdout_tail="",
            stderr_tail="",
        )

    rc = cli.main(
        ["run", "-", "--rules", "--config", str(temp_config_path)],
        registry=make_fake_registry(),
        runner=fake_runner,
    )
    assert rc == 0
    capsys.readouterr()
    assert [inv.stdin for inv in received] == [text]
    assert received[0].argv[0] == "antigravity"
