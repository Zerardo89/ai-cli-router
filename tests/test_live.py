"""Test dal vivo con le CLI reali installate (eseguire con `pytest -m live`)."""

from __future__ import annotations

from pathlib import Path

import pytest

from ai_router import cli
from ai_router.config import load_config
from ai_router.registry import create_default_registry


def _skip_unless_available(cli_id: str) -> None:
    cfg = load_config()
    registry = create_default_registry(cfg)
    adapter = registry.get(cli_id)
    if adapter is None or not adapter.is_available():
        pytest.skip(f"CLI '{cli_id}' non installata sulla macchina.")


@pytest.mark.live
@pytest.mark.parametrize("cli_id", ["antigravity", "claude-code", "codex"])
def test_live_read_only_request(cli_id: str, tmp_path: Path) -> None:
    _skip_unless_available(cli_id)
    cfg = load_config()
    other_clis = [cid for cid in cfg.clis if cid != cli_id]
    cfg_file = tmp_path / "live.toml"
    lines = ["[classifier]", 'mode = "rules"', ""]
    for cid in other_clis:
        lines.extend([f"[clis.{cid}]", "enabled = false", ""])
    lines.extend([f"[clis.{cli_id}]", "enabled = true", ""])
    cfg_file.write_text("\n".join(lines), encoding="utf-8")

    rc = cli.main(
        [
            "run",
            "--rules",
            "--read-only",
            "--no-log",
            "--config",
            str(cfg_file),
            "--cwd",
            str(tmp_path),
            "Rispondi solo con la parola OK.",
        ]
    )
    assert rc == 0


@pytest.mark.live
@pytest.mark.parametrize("cli_id", ["antigravity", "claude-code", "codex"])
def test_live_create_file_in_tmp_path(cli_id: str, tmp_path: Path) -> None:
    _skip_unless_available(cli_id)
    cfg = load_config()
    other_clis = [cid for cid in cfg.clis if cid != cli_id]
    cfg_file = tmp_path / "live.toml"
    lines = ["[classifier]", 'mode = "rules"', ""]
    for cid in other_clis:
        lines.extend([f"[clis.{cid}]", "enabled = false", ""])
    lines.extend([f"[clis.{cli_id}]", "enabled = true", ""])
    cfg_file.write_text("\n".join(lines), encoding="utf-8")

    target = tmp_path / f"hello_{cli_id.replace('-', '_')}.txt"
    rc = cli.main(
        [
            "run",
            "--rules",
            "--write",
            "--no-log",
            "--config",
            str(cfg_file),
            "--cwd",
            str(tmp_path),
            f"Crea il file {target.name} nella cartella corrente contenente solo: CIAO",
        ]
    )
    assert rc == 0
    assert target.is_file()


@pytest.mark.live
def test_live_antigravity_list_models() -> None:
    _skip_unless_available("antigravity")
    cfg = load_config()
    registry = create_default_registry(cfg)
    adapter = registry.get("antigravity")
    assert adapter is not None
    models = adapter.list_models()
    assert models is not None
    assert len(models) > 0
    assert all(
        not model.endswith(("-low", "-medium", "-high", "-xhigh", "-max"))
        for model in models
    )
