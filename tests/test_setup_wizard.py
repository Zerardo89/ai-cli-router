"""Test per `ai-router setup`, `setup_wizard`, suggerimenti CLI e `installa.cmd`."""

from __future__ import annotations

import io
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import pytest

from ai_router import cli, setup_wizard
from ai_router.adapters.antigravity import AntigravityAdapter
from ai_router.adapters.base import ALLOWED_EFFORTS, CliAdapter
from ai_router.adapters.claude_code import ClaudeCodeAdapter
from ai_router.adapters.codex import CodexAdapter
from ai_router.config import get_user_config_path, load_config, set_cli_enabled
from ai_router.process import INTERRUPT_EXIT_CODE, Invocation, ProcessResult
from ai_router.registry import AdapterRegistry
from ai_router.setup_wizard import (
    ERROR_EXCERPT_MAX_CHARS,
    EXAMPLE_TRY_COMMAND,
    PROBE_EFFORT,
    PROBE_PROMPT,
    PROBE_TIMEOUT_SECONDS,
    run_login_process,
    run_setup,
)
from tests.conftest import CatalogFakeAdapter, FakeAdapter, make_fake_registry


class FakeTTY(io.StringIO):
    """Stream di input fittizio che simula un terminale interattivo."""

    def isatty(self) -> bool:
        return True


class InterruptingTTY(FakeTTY):
    """Stream interattivo che solleva KeyboardInterrupt o EOFError dopo N risposte."""

    def __init__(self, lines: Sequence[str], exc: BaseException) -> None:
        super().__init__()
        self._lines = list(lines)
        self._exc = exc
        self._index = 0

    def readline(self, size: int | None = -1, /) -> str:  # type: ignore[override]
        _ = size
        if self._index < len(self._lines):
            line = self._lines[self._index]
            self._index += 1
            return line
        raise self._exc


class SetupFakeAdapter(CatalogFakeAdapter):
    """Adattatore fittizio con metadati setup che vieta letture di quota."""

    def __init__(
        self,
        cli_id: str,
        *,
        display_name: str,
        login_args: tuple[str, ...],
        install_url: str,
        executable: str | None = None,
        available: bool = True,
        version: str | None = "1.2.3",
        supported_models: Sequence[str] = (),
        extra_env: dict[str, str] | None = None,
        catalog: Sequence[str] | None = None,
        catalog_fn: Callable[[], tuple[str, ...] | None] | None = None,
    ) -> None:
        self.display_name = display_name
        self.login_args = login_args
        self.install_url = install_url
        super().__init__(
            cli_id,
            catalog=catalog,
            catalog_fn=catalog_fn,
            available=available,
            version=version,
            supported_models=supported_models,
            supported_efforts=ALLOWED_EFFORTS,
            extra_env=extra_env,
        )
        if executable is not None:
            self.executable = executable

    def is_quota_exhausted(self, model: str | None = None, effort: str | None = None) -> bool:
        _ = (model, effort)
        raise AssertionError("setup non deve mai leggere la quota")

    def get_quota_status(self) -> str:
        raise AssertionError("setup non deve mai leggere lo stato quota")


def _forbid_catalog_read() -> tuple[str, ...] | None:
    raise AssertionError("setup non deve leggere il catalogo per CLI senza riserve")


def _make_setup_registry(
    *,
    available: dict[str, bool] | None = None,
    login_args_override: dict[str, tuple[str, ...]] | None = None,
    antigravity_catalog: Sequence[str] | None = None,
    antigravity_catalog_fn: Callable[[], tuple[str, ...] | None] | None = None,
) -> AdapterRegistry:
    avail = available or {}
    login_map = login_args_override or {}
    registry = AdapterRegistry()
    registry.register(
        SetupFakeAdapter(
            "claude-code",
            display_name="Claude Code",
            login_args=login_map.get("claude-code", ("auth", "login")),
            install_url="https://code.claude.com/docs/en/setup",
            executable="claude",
            available=avail.get("claude-code", True),
            version="2.1.300",
            supported_models=("claude-haiku-5-5", "sonnet", "opus"),
            catalog_fn=_forbid_catalog_read,
        )
    )
    registry.register(
        SetupFakeAdapter(
            "codex",
            display_name="Codex",
            login_args=login_map.get("codex", ("login",)),
            install_url="https://github.com/openai/codex",
            executable="codex",
            available=avail.get("codex", True),
            version="0.162.1",
            supported_models=("gpt-6-luna",),
            catalog_fn=_forbid_catalog_read,
        )
    )
    registry.register(
        SetupFakeAdapter(
            "antigravity",
            display_name="Antigravity",
            login_args=login_map.get("antigravity", ("login",)),
            install_url="https://antigravity.google/download",
            executable="agy",
            available=avail.get("antigravity", True),
            version="1.5.30",
            supported_models=("gemini-helium", "gemini-4-neon"),
            extra_env={"AGY_CLI_DISABLE_AUTO_UPDATE": "true"},
            catalog=antigravity_catalog,
            catalog_fn=antigravity_catalog_fn,
        )
    )
    return registry


def _ok_result(stdout: str = "OK\n") -> ProcessResult:
    return ProcessResult(
        returncode=0,
        started=True,
        timed_out=False,
        stdout_tail=stdout,
        stderr_tail="",
    )


def _fail_result(
    *,
    returncode: int = 1,
    stderr: str = "Error: not authenticated",
    stdout: str = "",
    started: bool = True,
    timed_out: bool = False,
) -> ProcessResult:
    return ProcessResult(
        returncode=returncode,
        started=started,
        timed_out=timed_out,
        stdout_tail=stdout,
        stderr_tail=stderr,
    )


def test_adapters_metadata_and_base_defaults() -> None:
    claude = ClaudeCodeAdapter()
    assert claude.display_name == "Claude Code"
    assert claude.login_args == ("auth", "login")
    assert claude.install_url == "https://code.claude.com/docs/en/setup"

    codex = CodexAdapter()
    assert codex.display_name == "Codex"
    assert codex.login_args == ("login",)
    assert codex.install_url == "https://github.com/openai/codex"

    agy = AntigravityAdapter()
    assert agy.display_name == "Antigravity"
    assert agy.login_args == ("login",)
    assert agy.install_url == "https://antigravity.google/download"

    assert CliAdapter.display_name == ""
    assert CliAdapter.login_args == ()
    assert CliAdapter.install_url == ""

    fake = FakeAdapter("custom")
    assert fake.display_name == ""
    assert fake.login_args == ()
    assert fake.install_url == ""


def test_setup_interactive_defaults_without_config_and_saves_choices() -> None:
    registry = _make_setup_registry(
        available={"claude-code": True, "codex": False, "antigravity": True}
    )
    out = io.StringIO()
    err = io.StringIO()
    # Invio per claude-code (default S), Invio per antigravity (default S), n per prova.
    inp = FakeTTY("\n\nn\n")

    rc = run_setup(
        registry=registry,
        input_stream=inp,
        output_stream=out,
        error_stream=err,
    )

    assert rc == 0
    text = out.getvalue()
    assert "non chiede né salva password" in text
    assert "Claude Code (claude-code): installata (2.1.300)" in text
    assert "Codex (codex): non installata — https://github.com/openai/codex" in text
    assert "Antigravity (antigravity): installata (1.5.30)" in text
    assert "Vuoi collegare Claude Code? [S/n]" in text
    assert "Vuoi collegare Antigravity? [S/n]" in text
    assert "Vuoi collegare Codex?" not in text
    assert "Rilancia 'ai-router setup'" in text
    assert f"Prova: {EXAMPLE_TRY_COMMAND}" in text

    user_cfg_path = get_user_config_path()
    assert user_cfg_path.is_file()
    cfg = load_config()
    assert cfg.clis["claude-code"].enabled is True
    assert cfg.clis["codex"].enabled is False
    assert cfg.clis["antigravity"].enabled is True


def test_setup_interactive_defaults_with_existing_config(temp_config_path: Path) -> None:
    set_cli_enabled(temp_config_path, "codex", enabled=False)
    registry = _make_setup_registry()
    out = io.StringIO()
    err = io.StringIO()
    # Accetta i predefiniti con Invio: claude-code (S), codex (N), antigravity (S).
    inp = FakeTTY("\n\n\n")

    rc = run_setup(
        config_path=temp_config_path,
        skip_test=True,
        registry=registry,
        input_stream=inp,
        output_stream=out,
        error_stream=err,
    )

    assert rc == 0
    text = out.getvalue()
    assert "Vuoi collegare Claude Code? [S/n]" in text
    assert "Vuoi collegare Codex? [s/N]" in text
    assert "Vuoi collegare Antigravity? [S/n]" in text

    cfg = load_config(temp_config_path)
    assert cfg.clis["claude-code"].enabled is True
    assert cfg.clis["codex"].enabled is False
    assert cfg.clis["antigravity"].enabled is True


def test_setup_reprompts_on_invalid_answers_and_accepts_variants() -> None:
    registry = _make_setup_registry()
    out = io.StringIO()
    err = io.StringIO()
    inp = FakeTTY("forse\nSÌ\n123\nNO\nYes\n")

    rc = run_setup(
        skip_test=True,
        registry=registry,
        input_stream=inp,
        output_stream=out,
        error_stream=err,
    )

    assert rc == 0
    assert out.getvalue().count("Risposta non valida") == 2
    cfg = load_config()
    assert cfg.clis["claude-code"].enabled is True
    assert cfg.clis["codex"].enabled is False
    assert cfg.clis["antigravity"].enabled is True


def test_setup_no_installed_clis_exits_1_with_links_and_no_save() -> None:
    registry = _make_setup_registry(
        available={"claude-code": False, "codex": False, "antigravity": False}
    )
    out = io.StringIO()
    err = io.StringIO()

    rc = run_setup(
        registry=registry,
        input_stream=FakeTTY(""),
        output_stream=out,
        error_stream=err,
    )

    assert rc == 1
    text = out.getvalue()
    assert text.count("https://code.claude.com/docs/en/setup") == 1
    assert text.count("https://github.com/openai/codex") == 1
    assert text.count("https://antigravity.google/download") == 1
    assert not get_user_config_path().exists()


def test_setup_no_selection_reprompts_once_then_exits_1_without_saving() -> None:
    registry = _make_setup_registry(
        available={"claude-code": True, "codex": False, "antigravity": True}
    )
    out = io.StringIO()
    err = io.StringIO()
    # Due giri completi di "n" per entrambe le CLI installate.
    inp = FakeTTY("n\nn\nn\nn\n")

    rc = run_setup(
        skip_test=True,
        registry=registry,
        input_stream=inp,
        output_stream=out,
        error_stream=err,
    )

    assert rc == 1
    text = out.getvalue()
    assert "Serve almeno una CLI" in text
    assert "Nessuna modifica salvata" in text
    assert not get_user_config_path().exists()


def test_setup_no_selection_first_round_succeeds_on_second_round() -> None:
    registry = _make_setup_registry(
        available={"claude-code": True, "codex": False, "antigravity": False}
    )
    out = io.StringIO()
    err = io.StringIO()
    inp = FakeTTY("n\nsi\n")

    rc = run_setup(
        skip_test=True,
        registry=registry,
        input_stream=inp,
        output_stream=out,
        error_stream=err,
    )

    assert rc == 0
    cfg = load_config()
    assert cfg.clis["claude-code"].enabled is True
    assert cfg.clis["codex"].enabled is False
    assert cfg.clis["antigravity"].enabled is False


def test_setup_preserves_existing_file_content_and_crlf(tmp_path: Path) -> None:
    cfg_path = tmp_path / "custom.toml"
    raw_content = (
        "# commento iniziale\r\n"
        "[general]\r\n"
        'log_path = "logs/custom.jsonl"\r\n'
        "\r\n"
        "[clis.codex] # commento sezione\r\n"
        "  enabled = true   # attiva\r\n"
        'executable = "codex"\r\n'
    )
    cfg_path.write_bytes(raw_content.encode("utf-8"))

    registry = _make_setup_registry()
    out = io.StringIO()
    err = io.StringIO()
    # claude-code rimane True, codex diventa False, antigravity rimane True.
    inp = FakeTTY("s\nn\ns\n")

    rc = run_setup(
        config_path=cfg_path,
        skip_test=True,
        registry=registry,
        input_stream=inp,
        output_stream=out,
        error_stream=err,
    )

    assert rc == 0
    expected = raw_content.replace("  enabled = true   # attiva", "  enabled = false   # attiva")
    assert cfg_path.read_bytes() == expected.encode("utf-8")
    cfg = load_config(cfg_path)
    assert cfg.clis["claude-code"].enabled is True
    assert cfg.clis["codex"].enabled is False
    assert cfg.clis["antigravity"].enabled is True


def test_setup_ctrl_c_before_save_exits_130_without_saving() -> None:
    registry = _make_setup_registry()
    out = io.StringIO()
    err = io.StringIO()
    inp = InterruptingTTY(["s\n"], KeyboardInterrupt())

    rc = run_setup(
        registry=registry,
        input_stream=inp,
        output_stream=out,
        error_stream=err,
    )

    assert rc == INTERRUPT_EXIT_CODE
    assert "Nessuna modifica salvata" in err.getvalue()
    assert not get_user_config_path().exists()


def test_setup_ctrl_c_after_save_keeps_saved_choices() -> None:
    registry = _make_setup_registry(
        available={"claude-code": True, "codex": False, "antigravity": False}
    )
    out = io.StringIO()
    err = io.StringIO()
    # Risponde sì a claude-code, poi Ctrl+C alla domanda sulla prova.
    inp = InterruptingTTY(["s\n"], KeyboardInterrupt())

    rc = run_setup(
        registry=registry,
        input_stream=inp,
        output_stream=out,
        error_stream=err,
    )

    assert rc == INTERRUPT_EXIT_CODE
    assert "scelte salvate restano attive" in err.getvalue()
    assert get_user_config_path().is_file()
    cfg = load_config()
    assert cfg.clis["claude-code"].enabled is True
    assert cfg.clis["codex"].enabled is False


def test_setup_eof_before_save_exits_1_without_saving() -> None:
    registry = _make_setup_registry()
    out = io.StringIO()
    err = io.StringIO()
    inp = FakeTTY("s\n")

    rc = run_setup(
        registry=registry,
        input_stream=inp,
        output_stream=out,
        error_stream=err,
    )

    assert rc == 1
    assert "Nessuna modifica salvata" in err.getvalue()
    assert not get_user_config_path().exists()


def test_setup_eof_after_save_keeps_saved_choices() -> None:
    registry = _make_setup_registry(
        available={"claude-code": True, "codex": False, "antigravity": False}
    )
    out = io.StringIO()
    err = io.StringIO()
    # Risponde sì a claude-code, poi EOF alla domanda sulla prova.
    inp = FakeTTY("s\n")

    rc = run_setup(
        registry=registry,
        input_stream=inp,
        output_stream=out,
        error_stream=err,
    )

    assert rc == 1
    assert "scelte salvate restano attive" in err.getvalue()
    assert get_user_config_path().is_file()
    assert load_config().clis["claude-code"].enabled is True


def test_setup_non_interactive_stdin_without_clis_fails() -> None:
    registry = _make_setup_registry()
    out = io.StringIO()
    err = io.StringIO()

    rc = run_setup(
        registry=registry,
        input_stream=io.StringIO(""),
        output_stream=out,
        error_stream=err,
    )

    assert rc == 1
    assert "--clis" in err.getvalue()
    assert not get_user_config_path().exists()


def test_setup_clis_valid_saves_exact_set_and_runs_probes_with_expected_args() -> None:
    registry = _make_setup_registry()
    seen_calls: list[dict[str, object]] = []

    def fake_runner(invocation: Invocation, **kwargs: object) -> ProcessResult:
        cwd_val = kwargs["cwd"]
        assert isinstance(cwd_val, str)
        cwd_path = Path(cwd_val)
        assert cwd_path.is_dir()
        assert list(cwd_path.iterdir()) == []
        seen_calls.append({"invocation": invocation, "kwargs": dict(kwargs)})
        return _ok_result("OK")

    out = io.StringIO()
    err = io.StringIO()
    rc = run_setup(
        clis="claude-code, antigravity",
        registry=registry,
        runner=fake_runner,
        input_stream=io.StringIO(""),
        output_stream=out,
        error_stream=err,
    )

    assert rc == 0
    assert err.getvalue() == ""
    cfg = load_config()
    assert cfg.clis["claude-code"].enabled is True
    assert cfg.clis["codex"].enabled is False
    assert cfg.clis["antigravity"].enabled is True

    assert len(seen_calls) == 2
    first_inv = seen_calls[0]["invocation"]
    assert isinstance(first_inv, Invocation)
    assert first_inv.stdin == PROBE_PROMPT
    assert "claude-haiku-5-5" in first_inv.argv
    assert PROBE_EFFORT in first_inv.argv
    assert "plan" in first_inv.argv

    first_kwargs = seen_calls[0]["kwargs"]
    assert isinstance(first_kwargs, dict)
    assert first_kwargs["timeout_seconds"] == PROBE_TIMEOUT_SECONDS
    assert first_kwargs["stream_output"] is False

    second_inv = seen_calls[1]["invocation"]
    assert isinstance(second_inv, Invocation)
    assert "gemini-helium" in second_inv.argv
    second_kwargs = seen_calls[1]["kwargs"]
    assert isinstance(second_kwargs, dict)
    assert second_kwargs["extra_env"] == {"AGY_CLI_DISABLE_AUTO_UPDATE": "true"}

    text = out.getvalue()
    assert "Prova di Claude Code..." in text
    assert "Claude Code: OK" in text
    assert "Prova di Antigravity..." in text
    assert "Antigravity: OK" in text
    assert "Collegate e funzionanti: Claude Code (claude-code), Antigravity (antigravity)" in text
    assert "Non collegate: Codex (codex)" in text


@pytest.mark.parametrize(
    "bad_clis",
    ["", "   ", "claude-code,", ",claude-code", "inesistente", "codex"],
)
def test_setup_clis_invalid_or_not_installed_exits_1_without_saving(bad_clis: str) -> None:
    registry = _make_setup_registry(
        available={"claude-code": True, "codex": False, "antigravity": True}
    )
    out = io.StringIO()
    err = io.StringIO()

    rc = run_setup(
        clis=bad_clis,
        registry=registry,
        input_stream=io.StringIO(""),
        output_stream=out,
        error_stream=err,
    )

    assert rc == 1
    assert err.getvalue().strip() != ""
    assert not get_user_config_path().exists()


def test_setup_clis_probe_failure_prints_manual_login_and_exits_0() -> None:
    registry = _make_setup_registry()
    login_called = False

    def fake_login(_argv: Sequence[str], _env: Mapping[str, str]) -> int:
        nonlocal login_called
        login_called = True
        return 0

    def fake_runner(_invocation: Invocation, **_kwargs: object) -> ProcessResult:
        return _fail_result(stderr="Error: login required")

    out = io.StringIO()
    err = io.StringIO()
    rc = run_setup(
        clis="claude-code",
        registry=registry,
        runner=fake_runner,
        login_runner=fake_login,
        input_stream=io.StringIO(""),
        output_stream=out,
        error_stream=err,
    )

    assert rc == 0
    assert login_called is False
    assert load_config().clis["claude-code"].enabled is True
    text = out.getvalue()
    assert "claude auth login" in text
    assert "Avviso:" in text


def test_setup_probe_empty_stdout_counts_as_failure() -> None:
    registry = _make_setup_registry(
        available={"claude-code": True, "codex": False, "antigravity": False},
        login_args_override={"claude-code": ()},
    )

    def fake_runner(_invocation: Invocation, **_kwargs: object) -> ProcessResult:
        return _ok_result("   \n")

    out = io.StringIO()
    err = io.StringIO()
    rc = run_setup(
        registry=registry,
        runner=fake_runner,
        input_stream=FakeTTY("s\ns\n"),
        output_stream=out,
        error_stream=err,
    )

    assert rc == 0
    text = out.getvalue()
    assert "risposta vuota" in text
    assert "Avvio l'accesso" not in text
    assert "non funzionante" in text


def test_setup_probe_failure_login_and_retry_succeeds() -> None:
    registry = _make_setup_registry(
        available={"claude-code": False, "codex": False, "antigravity": True}
    )
    probe_calls = 0
    login_calls: list[tuple[list[str], dict[str, str]]] = []

    def fake_runner(_invocation: Invocation, **_kwargs: object) -> ProcessResult:
        nonlocal probe_calls
        probe_calls += 1
        if probe_calls == 1:
            return _fail_result(stderr="Error: not authenticated")
        return _ok_result("OK")

    def fake_login(argv: Sequence[str], env: Mapping[str, str]) -> int:
        login_calls.append((list(argv), dict(env)))
        return 0

    out = io.StringIO()
    err = io.StringIO()
    # s (collega), s (prova), s (avvia accesso)
    rc = run_setup(
        registry=registry,
        runner=fake_runner,
        login_runner=fake_login,
        input_stream=FakeTTY("s\ns\ns\n"),
        output_stream=out,
        error_stream=err,
    )

    assert rc == 0
    assert probe_calls == 2
    assert login_calls == [(["agy", "login"], {"AGY_CLI_DISABLE_AUTO_UPDATE": "true"})]
    text = out.getvalue()
    assert "Avvio l'accesso a Antigravity? Si apre la procedura ufficiale. [S/n]" in text
    assert "Collegate e funzionanti: Antigravity (antigravity)" in text


def test_setup_probe_failure_login_and_retry_still_fails() -> None:
    registry = _make_setup_registry(
        available={"claude-code": True, "codex": False, "antigravity": False}
    )
    probe_calls = 0
    login_calls = 0

    def fake_runner(_invocation: Invocation, **_kwargs: object) -> ProcessResult:
        nonlocal probe_calls
        probe_calls += 1
        return _fail_result(stderr="", stdout="There's an issue with the selected model")

    def fake_login(_argv: Sequence[str], _env: Mapping[str, str]) -> int:
        nonlocal login_calls
        login_calls += 1
        return 0

    out = io.StringIO()
    err = io.StringIO()
    rc = run_setup(
        registry=registry,
        runner=fake_runner,
        login_runner=fake_login,
        input_stream=FakeTTY("s\ns\ns\n"),
        output_stream=out,
        error_stream=err,
    )

    assert rc == 0
    assert probe_calls == 2
    assert login_calls == 1
    assert load_config().clis["claude-code"].enabled is True
    text = out.getvalue()
    assert "There's an issue with the selected model" in text
    assert "accedi a mano con: claude auth login" in text


def test_setup_probe_failure_login_refused() -> None:
    registry = _make_setup_registry(
        available={"claude-code": True, "codex": False, "antigravity": False}
    )
    probe_calls = 0
    login_calls = 0

    def fake_runner(_invocation: Invocation, **_kwargs: object) -> ProcessResult:
        nonlocal probe_calls
        probe_calls += 1
        return _fail_result(stderr="Error: unauthorized")

    def fake_login(_argv: Sequence[str], _env: Mapping[str, str]) -> int:
        nonlocal login_calls
        login_calls += 1
        return 0

    out = io.StringIO()
    err = io.StringIO()
    # s (collega), s (prova), n (rifiuta accesso)
    rc = run_setup(
        registry=registry,
        runner=fake_runner,
        login_runner=fake_login,
        input_stream=FakeTTY("s\ns\nn\n"),
        output_stream=out,
        error_stream=err,
    )

    assert rc == 0
    assert probe_calls == 1
    assert login_calls == 0
    assert "accedi a mano con: claude auth login" in out.getvalue()


def test_setup_probe_failure_login_not_executable() -> None:
    registry = _make_setup_registry(
        available={"claude-code": True, "codex": False, "antigravity": False}
    )
    probe_calls = 0

    def fake_runner(_invocation: Invocation, **_kwargs: object) -> ProcessResult:
        nonlocal probe_calls
        probe_calls += 1
        return _fail_result(stderr="Error: login required")

    def failing_login(_argv: Sequence[str], _env: Mapping[str, str]) -> int:
        raise PermissionError("accesso negato all'eseguibile")

    out = io.StringIO()
    err = io.StringIO()
    rc = run_setup(
        registry=registry,
        runner=fake_runner,
        login_runner=failing_login,
        input_stream=FakeTTY("s\ns\ns\n"),
        output_stream=out,
        error_stream=err,
    )

    assert rc == 0
    assert probe_calls == 1
    assert load_config().clis["claude-code"].enabled is True
    text = out.getvalue()
    assert "Impossibile avviare l'accesso per Claude Code" in text
    assert "accedi a mano con: claude auth login" in text


def test_run_login_process_inherits_stdio_and_merges_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        setup_wizard,
        "resolve_executable",
        lambda exe: "C:\\bin\\agy.exe" if exe == "agy" else None,
    )
    seen: dict[str, object] = {}

    def fake_subproc_run(
        cmd: list[str],
        **kwargs: object,
    ) -> subprocess.CompletedProcess[bytes]:
        seen["cmd"] = cmd
        seen["kwargs"] = dict(kwargs)
        return subprocess.CompletedProcess(args=cmd, returncode=0)

    monkeypatch.setattr(subprocess, "run", fake_subproc_run)

    rc = run_login_process(["agy", "login"], {"AGY_CLI_DISABLE_AUTO_UPDATE": "true"})
    assert rc == 0
    assert seen["cmd"] == ["C:\\bin\\agy.exe", "login"]
    kwargs = seen["kwargs"]
    assert isinstance(kwargs, dict)
    assert kwargs["check"] is False
    env = kwargs["env"]
    assert isinstance(env, dict)
    assert env["AGY_CLI_DISABLE_AUTO_UPDATE"] == "true"
    for forbidden in (
        "capture_output",
        "stdin",
        "stdout",
        "stderr",
        "shell",
        "timeout",
        "creationflags",
    ):
        assert forbidden not in kwargs

    with pytest.raises(OSError, match="non trovato"):
        run_login_process(["missing-cli", "login"])


def test_setup_skip_test_skips_question_and_probes() -> None:
    registry = _make_setup_registry(
        available={"claude-code": True, "codex": False, "antigravity": False}
    )
    called = False

    def fake_runner(_invocation: Invocation, **_kwargs: object) -> ProcessResult:
        nonlocal called
        called = True
        return _ok_result()

    out = io.StringIO()
    err = io.StringIO()
    rc = run_setup(
        skip_test=True,
        registry=registry,
        runner=fake_runner,
        input_stream=FakeTTY("s\n"),
        output_stream=out,
        error_stream=err,
    )

    assert rc == 0
    assert called is False
    text = out.getvalue()
    assert "Provo se rispondono?" not in text
    assert "Claude Code (claude-code): non verificata" in text


def test_setup_probe_error_sanitizes_secret_and_truncates_to_200_chars() -> None:
    registry = _make_setup_registry(
        available={"claude-code": True, "codex": False, "antigravity": False}
    )
    secret = "sk-topsecret1234567890abcdef"
    long_line = f"Error: auth failed with token {secret} " + ("dettaglio " * 40)

    def fake_runner(_invocation: Invocation, **_kwargs: object) -> ProcessResult:
        return _fail_result(stderr=f"riga iniziale\n{long_line}\n")

    out = io.StringIO()
    err = io.StringIO()
    rc = run_setup(
        clis="claude-code",
        registry=registry,
        runner=fake_runner,
        input_stream=io.StringIO(""),
        output_stream=out,
        error_stream=err,
    )

    assert rc == 0
    text = out.getvalue()
    assert secret not in text
    assert "[REDACTED]" in text
    error_lines = [line for line in text.splitlines() if "Claude Code: errore — " in line]
    assert len(error_lines) == 1
    excerpt = error_lines[0].split("Claude Code: errore — ", maxsplit=1)[1]
    assert len(excerpt) <= ERROR_EXCERPT_MAX_CHARS
    assert excerpt.endswith("...")


def test_cli_setup_subcommand_and_no_subcommand_behavior(
    capsys: pytest.CaptureFixture[str],
) -> None:
    registry = _make_setup_registry()
    rc = cli.main(
        ["setup", "--clis", "claude-code", "--skip-test"],
        registry=registry,
    )
    assert rc == 0
    captured = capsys.readouterr()
    assert "Configurazione salvata" in captured.out
    assert load_config().clis["claude-code"].enabled is True
    assert load_config().clis["codex"].enabled is False

    with pytest.raises(SystemExit) as exc_info:
        cli.main([])
    assert exc_info.value.code == 2


@pytest.mark.parametrize(
    "argv",
    [
        ["route", "--rules", "--no-log", "Spiega cosa fa questo file"],
        ["run", "--rules", "--no-log", "Spiega cosa fa questo file"],
        ["brief", "--no-log", "App contapassi"],
        ["plan", "--no-log", "App contapassi"],
    ],
)
def test_no_available_cli_error_prints_setup_hint(
    argv: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    registry = make_fake_registry(
        available={"claude-code": False, "codex": False, "antigravity": False}
    )
    rc = cli.main(argv, registry=registry)
    assert rc == 1
    captured = capsys.readouterr()
    assert (
        "Suggerimento: usa 'ai-router setup' per scegliere le CLI da collegare."
        in captured.err
    )


def test_installa_cmd_is_ascii_and_has_required_checks() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    script_path = repo_root / "installa.cmd"
    raw_bytes = script_path.read_bytes()

    assert all(byte < 128 for byte in raw_bytes), "installa.cmd deve contenere solo byte ASCII"

    text = raw_bytes.decode("ascii")
    assert "@echo off" in text
    assert "setlocal" in text
    assert "py -3" in text
    assert "python -c" in text
    assert "sys.version_info >= (3,11)" in text
    assert "https://www.python.org/downloads/windows/" in text
    assert 'pushd "%TEMP%"' in text
    assert '-m pip install --disable-pip-version-check "%~dp0."' in text
    assert "-m ai_router.cli setup %*" in text
    assert "where ai-router" in text
    assert "AI_ROUTER_NO_PAUSE" in text
    assert "pause" in text

    gitattributes = (repo_root / ".gitattributes").read_text(encoding="utf-8")
    assert "*.cmd text eol=crlf" in gitattributes


def test_setup_via_cli_main_reads_monkeypatched_stdin(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "stdin", FakeTTY("s\n"))
    registry = _make_setup_registry(
        available={"claude-code": True, "codex": False, "antigravity": False}
    )
    rc = cli.main(["setup", "--skip-test"], registry=registry)
    assert rc == 0
    assert "Claude Code (claude-code): non verificata" in capsys.readouterr().out


def test_setup_summary_shows_antigravity_fallbacks_and_never_probes_claude() -> None:
    registry = _make_setup_registry(
        antigravity_catalog=(
            "gemini-helium",
            "gemini-4-neon",
            "claude-sonnet-5-5",
            "claude-opus-5-5",
        )
    )
    seen_invocations: list[Invocation] = []

    def fake_runner(invocation: Invocation, **_kwargs: object) -> ProcessResult:
        seen_invocations.append(invocation)
        return _ok_result("OK")

    out = io.StringIO()
    err = io.StringIO()
    rc = run_setup(
        clis="antigravity",
        registry=registry,
        runner=fake_runner,
        input_stream=io.StringIO(""),
        output_stream=out,
        error_stream=err,
    )

    assert rc == 0
    assert err.getvalue() == ""
    text = out.getvalue()
    assert (
        "- Riserva Antigravity (quota Gemini esaurita): "
        "disponibili claude-sonnet-5-5, claude-opus-5-5"
    ) in text
    assert "saltati" not in text
    assert len(seen_invocations) == 1
    assert "gemini-helium" in seen_invocations[0].argv
    assert not any("claude-" in arg for inv in seen_invocations for arg in inv.argv)

    agy_adapter = registry.get("antigravity")
    claude_adapter = registry.get("claude-code")
    assert isinstance(agy_adapter, CatalogFakeAdapter)
    assert isinstance(claude_adapter, CatalogFakeAdapter)
    assert agy_adapter.list_models_calls == 1
    assert claude_adapter.list_models_calls == 0


def test_setup_summary_shows_partial_fallback_and_same_family_match() -> None:
    registry = _make_setup_registry(
        antigravity_catalog=(
            "gemini-helium",
            "gemini-4-neon",
            "claude-sonnet-5-6",
        )
    )
    out = io.StringIO()
    err = io.StringIO()
    rc = run_setup(
        clis="antigravity",
        skip_test=True,
        registry=registry,
        input_stream=io.StringIO(""),
        output_stream=out,
        error_stream=err,
    )

    assert rc == 0
    assert (
        "- Riserva Antigravity (quota Gemini esaurita): "
        "disponibili claude-sonnet-5-6; "
        "saltati (assenti dal catalogo): claude-opus-5-5"
    ) in out.getvalue()


def test_setup_summary_shows_fallback_skipped_when_absent_from_catalog() -> None:
    registry = _make_setup_registry(
        antigravity_catalog=("gemini-helium", "gemini-4-neon")
    )
    out = io.StringIO()
    err = io.StringIO()
    rc = run_setup(
        clis="antigravity",
        skip_test=True,
        registry=registry,
        input_stream=io.StringIO(""),
        output_stream=out,
        error_stream=err,
    )

    assert rc == 0
    assert (
        "- Riserva Antigravity: nessun modello di riserva nel catalogo, verrà saltata"
    ) in out.getvalue()


def test_setup_summary_handles_unreadable_and_failing_catalog() -> None:
    registry_none = _make_setup_registry(antigravity_catalog=None)
    out_none = io.StringIO()
    err_none = io.StringIO()
    rc_none = run_setup(
        clis="antigravity",
        skip_test=True,
        registry=registry_none,
        input_stream=io.StringIO(""),
        output_stream=out_none,
        error_stream=err_none,
    )

    assert rc_none == 0
    assert err_none.getvalue() == ""
    assert (
        "- Riserva Antigravity: catalogo non leggibile, "
        "la riserva sarà verificata al primo uso"
    ) in out_none.getvalue()

    def failing_catalog() -> tuple[str, ...] | None:
        raise RuntimeError("agy models fallito")

    registry_err = _make_setup_registry(antigravity_catalog_fn=failing_catalog)
    out_err = io.StringIO()
    err_err = io.StringIO()
    rc_err = run_setup(
        clis="antigravity",
        skip_test=True,
        registry=registry_err,
        input_stream=io.StringIO(""),
        output_stream=out_err,
        error_stream=err_err,
    )

    assert rc_err == 0
    assert err_err.getvalue() == ""
    assert (
        "- Riserva Antigravity: catalogo non leggibile, "
        "la riserva sarà verificata al primo uso"
    ) in out_err.getvalue()


def test_setup_summary_skip_test_keeps_fallback_line_and_skips_when_not_configured(
    tmp_path: Path,
) -> None:
    registry = _make_setup_registry(
        antigravity_catalog=(
            "gemini-helium",
            "gemini-4-neon",
            "claude-sonnet-5-5",
            "claude-opus-5-5",
        )
    )
    runner_called = False

    def fake_runner(_invocation: Invocation, **_kwargs: object) -> ProcessResult:
        nonlocal runner_called
        runner_called = True
        return _ok_result("OK")

    out = io.StringIO()
    err = io.StringIO()
    rc = run_setup(
        clis="antigravity",
        skip_test=True,
        registry=registry,
        runner=fake_runner,
        input_stream=io.StringIO(""),
        output_stream=out,
        error_stream=err,
    )

    assert rc == 0
    assert runner_called is False
    assert (
        "- Riserva Antigravity (quota Gemini esaurita): "
        "disponibili claude-sonnet-5-5, claude-opus-5-5"
    ) in out.getvalue()

    cfg_no_fallback = tmp_path / "no_fallback.toml"
    cfg_no_fallback.write_text(
        "[clis.antigravity]\n"
        'cheap_fallback_model = ""\n'
        'default_fallback_model = ""\n'
        'capable_fallback_model = ""\n'
        'review_fallback_model = ""\n',
        encoding="utf-8",
    )
    registry_no_fb = _make_setup_registry(
        antigravity_catalog=(
            "gemini-helium",
            "claude-sonnet-5-5",
            "claude-opus-5-5",
        )
    )
    out_no_fb = io.StringIO()
    rc_no_fb = run_setup(
        config_path=cfg_no_fallback,
        clis="antigravity",
        skip_test=True,
        registry=registry_no_fb,
        input_stream=io.StringIO(""),
        output_stream=out_no_fb,
        error_stream=io.StringIO(),
    )

    assert rc_no_fb == 0
    assert "Riserva" not in out_no_fb.getvalue()
    agy_no_fb = registry_no_fb.get("antigravity")
    assert isinstance(agy_no_fb, CatalogFakeAdapter)
    assert agy_no_fb.list_models_calls == 0
