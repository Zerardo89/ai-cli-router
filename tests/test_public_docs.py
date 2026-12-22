"""Test sui file pubblici di documentazione, licenza e regola per Claude Code."""

from __future__ import annotations

import argparse
import re
import tomllib
from pathlib import Path

from ai_router.cli import _build_parser

REPO_ROOT = Path(__file__).resolve().parent.parent
PUBLIC_FILES = (
    REPO_ROOT / "README.md",
    REPO_ROOT / "README.en.md",
    REPO_ROOT / "LICENSE",
    REPO_ROOT / "pyproject.toml",
    REPO_ROOT / "installa.cmd",
    REPO_ROOT / "docs" / "regola-claude.md",
)

_CMD_RE = re.compile(r"\bai-router\s+([a-z][a-z0-9-]*)")
_OPT_RE = re.compile(r"(?<![A-Za-z0-9-])(--[a-z][a-z0-9-]*)")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_CODE_BLOCK_RE = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)
_QUOTED_RE = re.compile(r'"[^"]*"|\'[^\']*\'')


def _collect_subcommand_options() -> dict[str, set[str]]:
    parser = _build_parser()
    subcommands: dict[str, set[str]] = {}
    for action in parser._actions:
        if isinstance(action.choices, dict):
            for name, subparser in action.choices.items():
                if isinstance(name, str) and isinstance(subparser, argparse.ArgumentParser):
                    options: set[str] = set()
                    for sub_action in subparser._actions:
                        options.update(sub_action.option_strings)
                        if isinstance(sub_action.choices, dict):
                            for nested in sub_action.choices.values():
                                if isinstance(nested, argparse.ArgumentParser):
                                    for nested_action in nested._actions:
                                        options.update(nested_action.option_strings)
                    subcommands[name] = options
    return subcommands


def _iter_code_block_commands(markdown_text: str) -> list[str]:
    """Estrae righe di comando dai blocchi di codice unendo le continuazioni PowerShell."""
    commands: list[str] = []
    for block_match in _CODE_BLOCK_RE.finditer(markdown_text):
        logical_lines: list[str] = []
        buffer = ""
        for raw_line in block_match.group(1).splitlines():
            stripped = raw_line.strip()
            if not buffer and (not stripped or stripped.startswith("#")):
                continue
            if stripped.endswith("`"):
                buffer = f"{buffer} {stripped[:-1].rstrip()}".strip()
                continue
            full_line = f"{buffer} {stripped}".strip() if buffer else stripped
            buffer = ""
            if full_line and not full_line.startswith("#"):
                logical_lines.append(full_line)
        if buffer:
            logical_lines.append(buffer)
        commands.extend(logical_lines)
    return commands


def test_license_exists_and_is_mit() -> None:
    license_path = REPO_ROOT / "LICENSE"
    assert license_path.is_file()
    content = license_path.read_text(encoding="utf-8")
    assert "MIT License" in content


def test_readmes_link_to_each_other() -> None:
    readme_it = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    readme_en = (REPO_ROOT / "README.en.md").read_text(encoding="utf-8")
    assert "(README.en.md)" in readme_it
    assert "(README.md)" in readme_en


def test_claude_rule_commands_and_options_exist_in_parser() -> None:
    rule_path = REPO_ROOT / "docs" / "regola-claude.md"
    assert rule_path.is_file()
    subcommands = _collect_subcommand_options()
    found_commands: list[str] = []

    for line_no, line in enumerate(rule_path.read_text(encoding="utf-8").splitlines(), start=1):
        matches = [match.group(1) for match in _CMD_RE.finditer(line)]
        if not matches:
            continue
        options_on_line = [match.group(1) for match in _OPT_RE.finditer(line)]
        for subcommand in matches:
            found_commands.append(subcommand)
            assert subcommand in subcommands, (
                f"Riga {line_no}: sottocomando sconosciuto '{subcommand}'"
            )
            for option in options_on_line:
                assert option in subcommands[subcommand], (
                    f"Riga {line_no}: opzione '{option}' non valida per '{subcommand}'"
                )

    assert found_commands


def test_readmes_code_block_commands_and_options_exist_in_parser() -> None:
    subcommands = _collect_subcommand_options()
    for readme_name in ("README.md", "README.en.md"):
        readme_text = (REPO_ROOT / readme_name).read_text(encoding="utf-8")
        found_commands: list[str] = []
        for line in _iter_code_block_commands(readme_text):
            sanitized = _QUOTED_RE.sub("", line)
            matches = list(_CMD_RE.finditer(sanitized))
            if not matches:
                continue
            for idx, match in enumerate(matches):
                subcommand = match.group(1)
                found_commands.append(subcommand)
                assert subcommand in subcommands, (
                    f"{readme_name}: sottocomando sconosciuto '{subcommand}' in '{line}'"
                )
                segment_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(sanitized)
                segment = sanitized[match.end() : segment_end]
                for opt_match in _OPT_RE.finditer(segment):
                    option = opt_match.group(1)
                    assert option in subcommands[subcommand], (
                        f"{readme_name}: opzione '{option}' non valida per "
                        f"'{subcommand}' in '{line}'"
                    )
        assert found_commands, f"{readme_name}: nessun comando ai-router trovato nei blocchi"


def test_readmes_model_tables_contain_default_config_models() -> None:
    raw_config = (REPO_ROOT / "ai_router" / "default_config.toml").read_text(encoding="utf-8")
    data = tomllib.loads(raw_config)
    expected_models: set[str] = set()
    for cli_cfg in data["clis"].values():
        for key in ("cheap_model", "default_model", "capable_model", "review_model"):
            expected_models.add(cli_cfg[key])
        for key in (
            "cheap_fallback_model",
            "default_fallback_model",
            "capable_fallback_model",
            "review_fallback_model",
        ):
            fallback_model = cli_cfg.get(key)
            if isinstance(fallback_model, str) and fallback_model.strip():
                expected_models.add(fallback_model.strip())
    for provider in data["classifier"]["providers"]:
        expected_models.add(provider["model"])

    assert expected_models
    for readme_name in ("README.md", "README.en.md"):
        readme_text = (REPO_ROOT / readme_name).read_text(encoding="utf-8")
        table_text = "\n".join(
            line for line in readme_text.splitlines() if line.lstrip().startswith("|")
        )
        for model in sorted(expected_models):
            assert model in table_text, (
                f"{readme_name}: modello '{model}' mancante nelle tabelle modelli"
            )


def test_claude_rule_contains_loop_guard_marker() -> None:
    rule_path = REPO_ROOT / "docs" / "regola-claude.md"
    assert rule_path.is_file()
    assert "[ai-router]" in rule_path.read_text(encoding="utf-8")


def test_public_files_contain_no_email_addresses() -> None:
    for path in PUBLIC_FILES:
        assert path.is_file(), f"File pubblico mancante: {path}"
        content = path.read_text(encoding="utf-8")
        assert _EMAIL_RE.search(content) is None, f"Indirizzo email trovato in {path.name}"
