"""Test puri per la costruzione dei comandi e la quota degli adattatori."""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from ai_router.adapters.antigravity import AntigravityAdapter
from ai_router.adapters.claude_code import ClaudeCodeAdapter
from ai_router.adapters.codex import CodexAdapter

FORBIDDEN_FLAGS = {
    "--dangerously-skip-permissions",
    "--dangerously-bypass-approvals-and-sandbox",
    "--yolo",
}


def test_claude_code_build_command_read_only_and_write() -> None:
    adapter = ClaudeCodeAdapter()
    assert adapter.supported_efforts == ("low", "medium", "high", "xhigh", "max")
    assert adapter.supported_models == ("claude-haiku-5-5", "sonnet", "opus")

    inv_ro = adapter.build_command(
        "Analizza il file",
        "claude-haiku-5-5",
        "low",
        ".",
        read_only=True,
    )
    assert inv_ro.argv == [
        "claude",
        "-p",
        "--model",
        "claude-haiku-5-5",
        "--effort",
        "low",
        "--permission-mode",
        "plan",
    ]
    assert inv_ro.stdin == "Analizza il file"
    assert not (FORBIDDEN_FLAGS & set(inv_ro.argv))

    inv_rw = adapter.build_command(
        "Modifica il file",
        "sonnet",
        "xhigh",
        ".",
        read_only=False,
    )
    assert inv_rw.argv == [
        "claude",
        "-p",
        "--model",
        "sonnet",
        "--effort",
        "xhigh",
        "--permission-mode",
        "acceptEdits",
    ]
    assert inv_rw.stdin == "Modifica il file"


def test_codex_build_command_uses_stdin_and_sandbox_flag() -> None:
    adapter = CodexAdapter()
    assert adapter.supported_efforts == ("low", "medium", "high", "xhigh", "max")

    inv_ro = adapter.build_command("Spiega", "gpt-6-luna", "low", ".", read_only=True)
    assert inv_ro.argv == [
        "codex",
        "exec",
        "--skip-git-repo-check",
        "-s",
        "read-only",
        "--model",
        "gpt-6-luna",
        "-c",
        "model_reasoning_effort=low",
        "-",
    ]
    assert inv_ro.stdin == "Spiega"
    assert not (FORBIDDEN_FLAGS & set(inv_ro.argv))

    inv_rw = adapter.build_command("Scrivi test", "gpt-6-luna", "max", ".", read_only=False)
    assert inv_rw.argv == [
        "codex",
        "exec",
        "--skip-git-repo-check",
        "-s",
        "workspace-write",
        "--model",
        "gpt-6-luna",
        "-c",
        "model_reasoning_effort=max",
        "-",
    ]
    assert inv_rw.stdin == "Scrivi test"


def test_antigravity_build_command_env_and_can_handle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda exe: "C:\\bin\\agy.exe" if exe == "agy" else None)
    adapter = AntigravityAdapter()
    assert adapter.supported_models == ("gemini-helium", "gemini-4-neon")
    inv = adapter.build_command(
        "-prompt con trattino iniziale",
        "gemini-helium",
        "medium",
        ".",
        read_only=False,
    )
    assert inv.argv == [
        "agy",
        "--print=-prompt con trattino iniziale",
        "--model",
        "gemini-helium",
        "--effort",
        "medium",
        "--mode",
        "accept-edits",
    ]
    assert inv.stdin is None
    assert adapter.build_env() == {"AGY_CLI_DISABLE_AUTO_UPDATE": "true"}
    assert not (FORBIDDEN_FLAGS & set(inv.argv))

    inv_ro = adapter.build_command("Leggi", "gemini-4-neon", "high", ".", read_only=True)
    assert inv_ro.argv[-2:] == ["--mode", "plan"]

    assert adapter.can_handle("x" * 30000) is None
    reason = adapter.can_handle("x" * 30001)
    assert reason is not None
    assert "30000" in reason

    monkeypatch.setattr(shutil, "which", lambda _exe: "C:\\bin\\agy.cmd")
    cmd_reason = adapter.can_handle("prompt breve")
    assert cmd_reason is not None
    assert ".cmd" in cmd_reason


def test_antigravity_quota_buckets_and_single_fetch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda _exe: "C:\\bin\\agy.exe")
    calls = 0
    payload = {
        "command": {
            "data": {
                "groups": [
                    {
                        "buckets": [
                            {"id": "gemini-5h", "remaining_fraction": 0.01},
                            {"id": "gemini-weekly", "remaining_fraction": 0.50},
                            {"id": "3p-5h", "remaining_fraction": 0.90},
                            {"id": "3p-weekly", "remaining_fraction": 0.80},
                        ]
                    }
                ]
            }
        }
    }

    def fake_run(
        cmd: list[str],
        **_kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        nonlocal calls
        calls += 1
        assert cmd == ["C:\\bin\\agy.exe", "usage", "--output-format", "json"]
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=0,
            stdout=json.dumps(payload),
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    adapter = AntigravityAdapter(min_quota_fraction=0.02)

    assert adapter.is_quota_exhausted("gemini-helium") is True
    assert adapter.is_quota_exhausted("claude-sonnet-5-5") is False
    assert "gemini-5h=1%" in adapter.get_quota_status()
    assert calls == 1


def test_antigravity_quota_failure_or_timeout_remains_usable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda _exe: "C:\\bin\\agy.exe")

    def failing_run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(cmd="agy", timeout=20)

    monkeypatch.setattr(subprocess, "run", failing_run)
    adapter = AntigravityAdapter()
    assert adapter.is_quota_exhausted("gemini-helium") is False
    assert "sconosciuta" in adapter.get_quota_status()


def test_get_version_uses_resolved_executable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda _exe: "C:\\bin\\codex.CMD")
    seen_cmds: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        seen_cmds.append(cmd)
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="0.162.1\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    adapter = CodexAdapter()
    assert adapter.get_version() == "0.162.1"
    assert seen_cmds == [["C:\\bin\\codex.CMD", "--version"]]


@pytest.mark.parametrize(
    "adapter",
    [ClaudeCodeAdapter(), CodexAdapter(), AntigravityAdapter()],
)
def test_adapters_reject_empty_prompt_or_model(
    adapter: ClaudeCodeAdapter | CodexAdapter | AntigravityAdapter,
) -> None:
    with pytest.raises(ValueError):
        adapter.build_command(" ", "model-x", "low", ".")
    with pytest.raises(ValueError):
        adapter.build_command("Prompt valido", " ", "low", ".")


def test_antigravity_list_models_parses_catalog_and_passes_safe_flags(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda exe: "C:\\bin\\agy.exe" if exe == "agy" else None)
    seen_kwargs: dict[str, object] = {}
    sample_stdout = (
        "Fetching available models...\n"
        "gemini-4-neon-high\tGemini 4 Neon (High)\n"
        "gemini-4-neon-xhigh\tGemini 4 Neon (XHigh)\n"
        "gemini-helium-medium\tGemini Helium (Medium)\n"
        "gemini-pro-orchestrator\tOrchestrator\n"
    )

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen_kwargs["cmd"] = cmd
        seen_kwargs.update(kwargs)
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=0,
            stdout=sample_stdout,
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    adapter = AntigravityAdapter()
    models = adapter.list_models()
    assert models == ("gemini-4-neon", "gemini-helium", "gemini-pro-orchestrator")
    assert seen_kwargs["cmd"] == ["C:\\bin\\agy.exe", "models"]
    assert seen_kwargs["stdin"] == subprocess.DEVNULL
    assert seen_kwargs["timeout"] == 20
    env_passed = seen_kwargs["env"]
    assert isinstance(env_passed, dict)
    assert env_passed["AGY_CLI_DISABLE_AUTO_UPDATE"] == "true"


def test_antigravity_list_models_returns_none_on_error_nonzero_or_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda _exe: "C:\\bin\\agy.exe")
    adapter = AntigravityAdapter()

    def timeout_run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(cmd="agy", timeout=20)

    monkeypatch.setattr(subprocess, "run", timeout_run)
    assert adapter.list_models() is None

    def nonzero_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=cmd, returncode=1, stdout="", stderr="err")

    monkeypatch.setattr(subprocess, "run", nonzero_run)
    assert adapter.list_models() is None

    def empty_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=0,
            stdout="Fetching available models...\n",
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", empty_run)
    assert adapter.list_models() is None

    assert ClaudeCodeAdapter().list_models() is None
    assert CodexAdapter().list_models() is None


def test_normalize_effort_caps_claude_models_on_antigravity() -> None:
    agy = AntigravityAdapter()
    assert agy.normalize_effort("claude-opus-5-5", "xhigh") == "high"
    assert agy.normalize_effort("claude-sonnet-5-5", "max") == "high"
    assert agy.normalize_effort("claude-sonnet-5-5", "medium") == "medium"
    assert agy.normalize_effort("gemini-4-neon", "xhigh") == "xhigh"

    inv = agy.build_command("Analizza", "claude-opus-5-5", "xhigh", ".", read_only=True)
    effort_idx = inv.argv.index("--effort")
    assert inv.argv[effort_idx + 1] == "high"

    claude = ClaudeCodeAdapter()
    codex = CodexAdapter()
    assert claude.normalize_effort("claude-opus-5-5", "xhigh") == "xhigh"
    assert claude.normalize_effort("claude-sonnet-5-5", "max") == "max"
    assert codex.normalize_effort("gpt-6-luna", "xhigh") == "xhigh"
    assert codex.normalize_effort("gpt-6-luna", "max") == "max"
