"""Test sui file pubblici di documentazione, licenza e regola per Claude Code."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from ai_router.cli import _build_parser

REPO_ROOT = Path(__file__).resolve().parent.parent
PUBLIC_FILES = (
    REPO_ROOT / "README.md",
    REPO_ROOT / "LICENSE",
    REPO_ROOT / "pyproject.toml",
    REPO_ROOT / "installa.cmd",
    REPO_ROOT / "docs" / "regola-claude.md",
)

_CMD_RE = re.compile(r"\bai-router\s+([a-z][a-z0-9-]*)")
_OPT_RE = re.compile(r"(?<![A-Za-z0-9-])(--[a-z][a-z0-9-]*)")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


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
                    subcommands[name] = options
    return subcommands


def test_license_exists_and_is_mit() -> None:
    license_path = REPO_ROOT / "LICENSE"
    assert license_path.is_file()
    content = license_path.read_text(encoding="utf-8")
    assert "MIT License" in content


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


def test_claude_rule_contains_loop_guard_marker() -> None:
    rule_path = REPO_ROOT / "docs" / "regola-claude.md"
    assert rule_path.is_file()
    assert "[ai-router]" in rule_path.read_text(encoding="utf-8")


def test_public_files_contain_no_email_addresses() -> None:
    for path in PUBLIC_FILES:
        assert path.is_file(), f"File pubblico mancante: {path}"
        content = path.read_text(encoding="utf-8")
        assert _EMAIL_RE.search(content) is None, f"Indirizzo email trovato in {path.name}"
