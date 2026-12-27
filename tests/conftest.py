"""Fixture condivise per i test di ai-router (senza eseguire CLI reali)."""

from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from pathlib import Path

import pytest

from ai_router.adapters.base import ALLOWED_EFFORTS, CliAdapter
from ai_router.config import AppConfig, load_config
from ai_router.process import Invocation
from ai_router.registry import AdapterRegistry


class FakeAdapter(CliAdapter):
    """Adattatore fittizio deterministico per i test del router e della CLI."""

    def __init__(
        self,
        cli_id: str,
        *,
        available: bool = True,
        quota_exhausted: bool = False,
        exhausted_models: Collection[str] = (),
        version: str | None = "2.0.0-test",
        supported_models: Sequence[str] = (),
        supported_efforts: Sequence[str] = ALLOWED_EFFORTS,
        extra_env: dict[str, str] | None = None,
        max_prompt_chars: int | None = None,
    ) -> None:
        self.id = cli_id
        self._available = available
        self._quota_exhausted = quota_exhausted
        self._exhausted_models = frozenset(exhausted_models)
        self._version = version
        self._extra_env = dict(extra_env or {})
        self._max_prompt_chars = max_prompt_chars
        super().__init__(
            executable=cli_id,
            supported_models=supported_models,
            supported_efforts=supported_efforts,
        )

    def is_available(self) -> bool:
        return self._available

    def can_handle(self, prompt: str) -> str | None:
        if self._max_prompt_chars is not None and len(prompt) > self._max_prompt_chars:
            return f"prompt oltre il limite ({len(prompt)} > {self._max_prompt_chars})"
        return None

    def is_quota_exhausted(self, model: str | None = None, effort: str | None = None) -> bool:
        _ = effort
        return self._quota_exhausted or (model is not None and model in self._exhausted_models)

    def get_version(self) -> str | None:
        return self._version if self._available else None

    def build_env(self) -> dict[str, str]:
        return dict(self._extra_env)

    def build_command(
        self,
        prompt: str,
        model: str,
        effort: str,
        cwd: str,
        *,
        read_only: bool = False,
    ) -> Invocation:
        _ = cwd
        mode = "plan" if read_only else "write"
        argv = [self.executable, "--model", model, "--mode", mode]
        if effort in self.supported_efforts:
            argv.extend(["--effort", effort])
        return Invocation(argv=argv, stdin=prompt)


class CatalogFakeAdapter(FakeAdapter):
    """Adattatore fittizio che espone `list_models()` e conta le chiamate."""

    def __init__(
        self,
        cli_id: str,
        *,
        catalog: Sequence[str] | None = None,
        catalog_fn: Callable[[], tuple[str, ...] | None] | None = None,
        available: bool = True,
        quota_exhausted: bool = False,
        exhausted_models: Collection[str] = (),
        version: str | None = "2.0.0-test",
        supported_models: Sequence[str] = (),
        supported_efforts: Sequence[str] = ALLOWED_EFFORTS,
        extra_env: dict[str, str] | None = None,
        max_prompt_chars: int | None = None,
    ) -> None:
        self._catalog: tuple[str, ...] | None = tuple(catalog) if catalog is not None else None
        self._catalog_fn = catalog_fn
        self.list_models_calls = 0
        super().__init__(
            cli_id,
            available=available,
            quota_exhausted=quota_exhausted,
            exhausted_models=exhausted_models,
            version=version,
            supported_models=supported_models,
            supported_efforts=supported_efforts,
            extra_env=extra_env,
            max_prompt_chars=max_prompt_chars,
        )

    def list_models(self) -> tuple[str, ...] | None:
        self.list_models_calls += 1
        if self._catalog_fn is not None:
            return self._catalog_fn()
        return self._catalog


@pytest.fixture(autouse=True)
def isolate_home(
    request: pytest.FixtureRequest,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Isola HOME/USERPROFILE per tutti i test ordinari evitando ~/.ai-router reale."""
    if request.node.get_closest_marker("live") is not None:
        return
    fake_home = tmp_path / "isolated_home"
    fake_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("USERPROFILE", str(fake_home))
    monkeypatch.setattr(Path, "home", lambda: fake_home)
    monkeypatch.delenv("AI_ROUTER_CONFIG", raising=False)


@pytest.fixture()
def temp_config_path(tmp_path: Path) -> Path:
    """Copia ai_router/default_config.toml in una cartella temporanea isolata."""
    pkg_default = Path(__file__).resolve().parent.parent / "ai_router" / "default_config.toml"
    target = tmp_path / "config.toml"
    target.write_bytes(pkg_default.read_bytes())
    return target


@pytest.fixture()
def app_config(temp_config_path: Path) -> AppConfig:
    """Carica AppConfig dalla copia temporanea."""
    return load_config(temp_config_path)


def make_fake_registry(
    *,
    available: dict[str, bool] | None = None,
    exhausted: dict[str, bool] | None = None,
    antigravity_max_prompt: int | None = 30000,
) -> AdapterRegistry:
    """Costruisce un AdapterRegistry con soli adattatori fittizi."""
    avail_map = available or {}
    exhausted_map = exhausted or {}
    registry = AdapterRegistry()
    registry.register(
        FakeAdapter(
            "claude-code",
            available=avail_map.get("claude-code", True),
            quota_exhausted=exhausted_map.get("claude-code", False),
            supported_models=("claude-haiku-5-5", "sonnet", "opus"),
        )
    )
    registry.register(
        FakeAdapter(
            "codex",
            available=avail_map.get("codex", True),
            quota_exhausted=exhausted_map.get("codex", False),
            supported_models=("gpt-6-luna",),
        )
    )
    registry.register(
        FakeAdapter(
            "antigravity",
            available=avail_map.get("antigravity", True),
            quota_exhausted=exhausted_map.get("antigravity", False),
            supported_models=("gemini-helium", "gemini-4-neon"),
            extra_env={"AGY_CLI_DISABLE_AUTO_UPDATE": "true"},
            max_prompt_chars=antigravity_max_prompt,
        )
    )
    return registry
