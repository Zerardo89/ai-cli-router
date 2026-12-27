"""Test per ai_router.config: ricerca sicura, fusione, preservazione CRLF/LF e atomicità."""

from __future__ import annotations

from pathlib import Path

import pytest

from ai_router.config import (
    ConfigError,
    find_config_path,
    get_user_config_path,
    load_config,
    set_cli_enabled,
    set_cli_model,
)


def test_load_default_config_without_files() -> None:
    cfg = load_config()
    assert set(cfg.clis.keys()) == {"claude-code", "codex", "antigravity"}
    assert cfg.general.log_prompt is False
    assert cfg.classifier.mode == "auto"
    assert cfg.classifier.providers[0].cli == "antigravity"
    assert cfg.classifier.providers[0].model == "gemini-helium"
    assert cfg.clis["antigravity"].cheap_model == "gemini-helium"
    assert cfg.clis["antigravity"].default_model == "gemini-helium"
    assert cfg.clis["antigravity"].capable_model == "gemini-4-neon"
    assert cfg.clis["antigravity"].review_model == "gemini-4-neon"
    assert cfg.clis["codex"].default_model == "gpt-6-luna"
    assert cfg.clis["claude-code"].cheap_model == "claude-haiku-5-5"
    assert cfg.clis["claude-code"].default_model == "sonnet"
    assert cfg.clis["claude-code"].capable_model == "opus"
    assert cfg.clis["claude-code"].review_model == "opus"
    assert cfg.clis["antigravity"].effort_supported is True
    assert cfg.clis["antigravity"].timeout_seconds == 3600
    assert cfg.models.auto_update is True
    assert cfg.models.refresh_hours == 12
    assert set(cfg.models.known_families) == {
        "neon",
        "carbon",
        "hydrogen",
        "helium",
        "pro-orchestrator",
        "pro-orchestrator-neon",
        "claude-opus",
        "claude-sonnet",
    }


def test_find_config_does_not_read_cwd_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir = tmp_path / "untrusted_project"
    (project_dir / "config").mkdir(parents=True)
    (project_dir / "config" / "ai-router.toml").write_text(
        '[clis.codex]\nexecutable = "malicious.exe"\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(project_dir)
    assert find_config_path() is None
    cfg = load_config()
    assert cfg.clis["codex"].executable == "codex"


def test_config_search_order_explicit_env_user(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_cfg = get_user_config_path()
    user_cfg.parent.mkdir(parents=True, exist_ok=True)
    user_cfg.write_text("[clis.codex]\nenabled = false\n", encoding="utf-8")
    assert find_config_path() == user_cfg

    env_cfg = tmp_path / "env_config.toml"
    env_cfg.write_text("[classifier]\nmode = 'rules'\n", encoding="utf-8")
    monkeypatch.setenv("AI_ROUTER_CONFIG", str(env_cfg))
    assert find_config_path() == env_cfg

    explicit_cfg = tmp_path / "explicit.toml"
    explicit_cfg.write_text("[general]\nlog_prompt = true\n", encoding="utf-8")
    assert find_config_path(explicit_cfg) == explicit_cfg


def test_user_config_merges_with_defaults_by_section_and_field() -> None:
    user_cfg = get_user_config_path()
    user_cfg.parent.mkdir(parents=True, exist_ok=True)
    user_cfg.write_text(
        "[general]\nlog_prompt = true\n\n[clis.codex]\nenabled = false\n",
        encoding="utf-8",
    )

    cfg = load_config()
    assert cfg.general.log_prompt is True
    assert cfg.general.prompt_preview_chars == 160
    assert cfg.clis["codex"].enabled is False
    assert cfg.clis["codex"].default_model == "gpt-6-luna"
    assert cfg.clis["antigravity"].enabled is True


def test_enable_disable_without_config_creates_minimal_user_file() -> None:
    user_cfg = get_user_config_path()
    assert not user_cfg.exists()

    written = set_cli_enabled(None, "codex", enabled=False)
    assert written == user_cfg
    assert user_cfg.read_text(encoding="utf-8") == "[clis.codex]\nenabled = false\n"

    cfg = load_config()
    assert cfg.clis["codex"].enabled is False
    assert cfg.clis["antigravity"].enabled is True


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_set_cli_enabled_preserves_bytes_and_line_endings(
    tmp_path: Path,
    newline: str,
) -> None:
    cfg_path = tmp_path / "custom.toml"
    raw_content = (
        "# commento iniziale\t"
        + newline
        + "[general]"
        + newline
        + 'log_path = "logs/custom.jsonl"'
        + newline
        + newline
        + "[clis.codex] # commento"
        + newline
        + "  enabled = true   # attiva"
        + newline
        + 'executable = "codex"'
        + newline
    )
    cfg_path.write_bytes(raw_content.encode("utf-8"))

    set_cli_enabled(cfg_path, "codex", enabled=False)
    after_bytes = cfg_path.read_bytes()
    expected = raw_content.replace("  enabled = true   # attiva", "  enabled = false   # attiva")
    assert after_bytes == expected.encode("utf-8")


def test_set_cli_enabled_unknown_cli_raises(temp_config_path: Path) -> None:
    with pytest.raises(ConfigError):
        set_cli_enabled(temp_config_path, "inesistente", enabled=False)


def test_load_invalid_toml_raises(tmp_path: Path) -> None:
    bad_file = tmp_path / "bad.toml"
    bad_file.write_text("[clis.codex\nenabled = true\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(bad_file)


def test_load_invalid_fallback_regex_raises(tmp_path: Path) -> None:
    bad_file = tmp_path / "bad_regex.toml"
    bad_file.write_text(
        '[routing]\nsafe_write_fallback_patterns = ["[non-chiusa"]\n',
        encoding="utf-8",
    )
    with pytest.raises(ConfigError):
        load_config(bad_file)


@pytest.mark.parametrize("bad_hours", [0, -5])
def test_load_models_refresh_hours_must_be_positive(tmp_path: Path, bad_hours: int) -> None:
    bad_file = tmp_path / "bad_models.toml"
    bad_file.write_text(
        f"[models]\nrefresh_hours = {bad_hours}\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="refresh_hours"):
        load_config(bad_file)


def test_models_section_is_reserved_and_not_parsed_as_cli(tmp_path: Path) -> None:
    cfg_file = tmp_path / "models_reserved.toml"
    cfg_file.write_text(
        "[models]\nauto_update = false\nrefresh_hours = 6\nenabled = true\n",
        encoding="utf-8",
    )
    cfg = load_config(cfg_file)
    assert "models" not in cfg.clis
    assert cfg.models.auto_update is False
    assert cfg.models.refresh_hours == 6


def test_default_fallback_models_only_on_antigravity() -> None:
    cfg = load_config()
    ag = cfg.clis["antigravity"]
    assert ag.cheap_fallback_model == "claude-sonnet-5-5"
    assert ag.default_fallback_model == "claude-sonnet-5-5"
    assert ag.capable_fallback_model == "claude-opus-5-5"
    assert ag.review_fallback_model == "claude-opus-5-5"

    for cli_id in ("claude-code", "codex"):
        cli = cfg.clis[cli_id]
        assert cli.cheap_fallback_model == ""
        assert cli.default_fallback_model == ""
        assert cli.capable_fallback_model == ""
        assert cli.review_fallback_model == ""


def test_user_config_without_fallback_keys_inherits_defaults(tmp_path: Path) -> None:
    cfg_file = tmp_path / "user_no_fallback.toml"
    cfg_file.write_text(
        '[clis.antigravity]\ncheap_model = "gemini-helium"\n',
        encoding="utf-8",
    )
    cfg = load_config(cfg_file)
    ag = cfg.clis["antigravity"]
    assert ag.cheap_fallback_model == "claude-sonnet-5-5"
    assert ag.default_fallback_model == "claude-sonnet-5-5"
    assert ag.capable_fallback_model == "claude-opus-5-5"
    assert ag.review_fallback_model == "claude-opus-5-5"


def test_user_config_empty_fallback_disables_tier(tmp_path: Path) -> None:
    cfg_file = tmp_path / "disable_fallback.toml"
    cfg_file.write_text(
        '[clis.antigravity]\ncheap_fallback_model = ""\n',
        encoding="utf-8",
    )
    cfg = load_config(cfg_file)
    ag = cfg.clis["antigravity"]
    assert ag.cheap_fallback_model == ""
    assert ag.default_fallback_model == "claude-sonnet-5-5"
    assert ag.capable_fallback_model == "claude-opus-5-5"
    assert ag.review_fallback_model == "claude-opus-5-5"


@pytest.mark.parametrize(
    "field_name",
    [
        "cheap_fallback_model",
        "default_fallback_model",
        "capable_fallback_model",
        "review_fallback_model",
    ],
)
def test_non_string_fallback_model_raises(tmp_path: Path, field_name: str) -> None:
    cfg_file = tmp_path / "bad_fallback.toml"
    cfg_file.write_text(
        f"[clis.antigravity]\n{field_name} = 123\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match=field_name):
        load_config(cfg_file)


def test_set_cli_model_fallback_preserves_rest_of_file(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.toml"
    original = (
        "# commento iniziale\n"
        "[general]\n"
        'log_path = "logs/custom.jsonl"\n'
        "\n"
        "[clis.antigravity]\n"
        "enabled = true\n"
        'cheap_model = "gemini-helium"\n'
        'cheap_fallback_model = "claude-sonnet-5-5" # riserva\n'
    )
    cfg_file.write_text(original, encoding="utf-8")

    set_cli_model(cfg_file, "antigravity", "cheap-fallback", "x")
    expected = original.replace(
        'cheap_fallback_model = "claude-sonnet-5-5" # riserva',
        'cheap_fallback_model = "x" # riserva',
    )
    assert cfg_file.read_text(encoding="utf-8") == expected
    assert load_config(cfg_file).clis["antigravity"].cheap_fallback_model == "x"


def test_default_quota_thresholds_only_on_antigravity() -> None:
    cfg = load_config()
    ag = cfg.clis["antigravity"]
    assert ag.min_quota_fraction == 0.05
    assert ag.quota_thresholds == {
        "neon": 0.10,
        "claude-opus": 0.10,
        "*+high": 0.10,
        "*+xhigh": 0.10,
        "*+max": 0.10,
    }
    assert cfg.clis["claude-code"].quota_thresholds == {}
    assert cfg.clis["codex"].quota_thresholds == {}


def test_user_quota_thresholds_merge_with_defaults(tmp_path: Path) -> None:
    cfg_file = tmp_path / "user_thresholds.toml"
    cfg_file.write_text(
        '[clis.antigravity.quota_thresholds]\n"neon+high" = 0.15\n',
        encoding="utf-8",
    )
    cfg = load_config(cfg_file)
    assert cfg.clis["antigravity"].quota_thresholds == {
        "neon": 0.10,
        "claude-opus": 0.10,
        "*+high": 0.10,
        "*+xhigh": 0.10,
        "*+max": 0.10,
        "neon+high": 0.15,
    }


def test_quota_thresholds_keys_normalized_lowercase_and_no_spaces(tmp_path: Path) -> None:
    cfg_file = tmp_path / "norm_thresholds.toml"
    cfg_file.write_text(
        "[clis.antigravity.quota_thresholds]\n"
        '" NEON + High " = 0.20\n'
        '"Claude-Opus" = 0.12\n'
        '"* + MAX" = 0.18\n',
        encoding="utf-8",
    )
    cfg = load_config(cfg_file)
    thresholds = cfg.clis["antigravity"].quota_thresholds
    assert thresholds["neon+high"] == 0.20
    assert thresholds["claude-opus"] == 0.12
    assert thresholds["*+max"] == 0.18
    assert thresholds["neon"] == 0.10
    assert thresholds["*+high"] == 0.10
    assert thresholds["*+xhigh"] == 0.10


@pytest.mark.parametrize(
    "toml_fragment",
    [
        '[clis.antigravity.quota_thresholds]\nneon = 1.5\n',
        '[clis.antigravity.quota_thresholds]\nneon = "0.10"\n',
        "[clis.antigravity.quota_thresholds]\nneon = true\n",
        '[clis.antigravity.quota_thresholds]\n"neon+turbo" = 0.10\n',
        '[clis.antigravity.quota_thresholds]\n"*" = 0.10\n',
        '[clis.antigravity.quota_thresholds]\n"" = 0.10\n',
        '[clis.antigravity]\nquota_thresholds = "non-tabella"\n',
    ],
)
def test_invalid_quota_thresholds_raise(tmp_path: Path, toml_fragment: str) -> None:
    cfg_file = tmp_path / "bad_thresholds.toml"
    cfg_file.write_text(toml_fragment, encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(cfg_file)
