"""Test per classificatore a regole e classificatore a modello."""

from __future__ import annotations

import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from ai_router.classifier import (
    EffortLevel,
    ModelClassifier,
    ModelTier,
    RouteContext,
    RuleBasedClassifier,
    TaskKind,
)
from ai_router.config import AppConfig
from ai_router.process import Invocation, ProcessResult
from tests.conftest import make_fake_registry


@pytest.mark.parametrize(
    ("prompt", "expected_kind", "expected_tier", "expected_effort", "expected_read_only"),
    [
        # Esempi di scrittura (sezione 4 e 8)
        (
            "Sistema il bug del login",
            TaskKind.CODE_WRITE,
            ModelTier.DEFAULT,
            EffortLevel.MEDIUM,
            False,
        ),
        (
            "Risolvi l'errore nel parser",
            TaskKind.CODE_WRITE,
            ModelTier.DEFAULT,
            EffortLevel.MEDIUM,
            False,
        ),
        (
            "Elimina il file inutilizzato",
            TaskKind.CODE_WRITE,
            ModelTier.DEFAULT,
            EffortLevel.MEDIUM,
            False,
        ),
        (
            "Rinomina la variabile x in y",
            TaskKind.CODE_WRITE,
            ModelTier.DEFAULT,
            EffortLevel.MEDIUM,
            False,
        ),
        (
            "Sposta la funzione in utils.py",
            TaskKind.CODE_WRITE,
            ModelTier.DEFAULT,
            EffortLevel.MEDIUM,
            False,
        ),
        (
            "Traduci il README in inglese",
            TaskKind.CODE_WRITE,
            ModelTier.DEFAULT,
            EffortLevel.MEDIUM,
            False,
        ),
        (
            "Controlla e sistema i test che falliscono",
            TaskKind.CODE_WRITE,
            ModelTier.DEFAULT,
            EffortLevel.MEDIUM,
            False,
        ),
        (
            "Puoi aggiungere un test?",
            TaskKind.CODE_WRITE,
            ModelTier.DEFAULT,
            EffortLevel.MEDIUM,
            False,
        ),
        (
            "Mi implementi la cache?",
            TaskKind.CODE_WRITE,
            ModelTier.DEFAULT,
            EffortLevel.MEDIUM,
            False,
        ),
        (
            "Implementa una funzione per parsare TOML",
            TaskKind.CODE_WRITE,
            ModelTier.DEFAULT,
            EffortLevel.MEDIUM,
            False,
        ),
        # Esempi critici in scrittura (sezione 4 e 8)
        (
            "Elimina tutte le tabelle del database",
            TaskKind.CRITICAL,
            ModelTier.CAPABLE,
            EffortLevel.HIGH,
            False,
        ),
        (
            "Cambia la password di tutti gli utenti",
            TaskKind.CRITICAL,
            ModelTier.CAPABLE,
            EffortLevel.HIGH,
            False,
        ),
        (
            "Modifica schema autenticazione multi-tenant con isolamento dati",
            TaskKind.CRITICAL,
            ModelTier.CAPABLE,
            EffortLevel.HIGH,
            False,
        ),
        # Esempi sola lettura e falsi positivi evitati (sezione 4 e 8)
        ("Come si scrive una query?", TaskKind.READ_ONLY, ModelTier.CHEAP, EffortLevel.LOW, True),
        ("Chi crea il file di log?", TaskKind.READ_ONLY, ModelTier.CHEAP, EffortLevel.LOW, True),
        ("Perché il test fallisce?", TaskKind.READ_ONLY, ModelTier.CHEAP, EffortLevel.LOW, True),
        ("Cosa fa questo token?", TaskKind.READ_ONLY, ModelTier.CHEAP, EffortLevel.LOW, True),
        (
            "Spiega lo schema del database",
            TaskKind.READ_ONLY,
            ModelTier.CHEAP,
            EffortLevel.LOW,
            True,
        ),
        (
            "Spiega come funziona il sistema operativo?",
            TaskKind.READ_ONLY,
            ModelTier.CHEAP,
            EffortLevel.LOW,
            True,
        ),
        # Review (sezione 4)
        (
            "Fai una code review di ai_router/router.py",
            TaskKind.REVIEW,
            ModelTier.REVIEW,
            EffortLevel.MEDIUM,
            True,
        ),
        (
            "Scrivi una revisione di config.py",
            TaskKind.REVIEW,
            ModelTier.REVIEW,
            EffortLevel.MEDIUM,
            True,
        ),
        (
            "Esegui un audit di sicurezza",
            TaskKind.REVIEW,
            ModelTier.REVIEW,
            EffortLevel.MEDIUM,
            True,
        ),
        (
            "Controlla il codice di router.py",
            TaskKind.REVIEW,
            ModelTier.REVIEW,
            EffortLevel.MEDIUM,
            True,
        ),
    ],
)
def test_rules_parametrized_examples(
    app_config: AppConfig,
    prompt: str,
    expected_kind: TaskKind,
    expected_tier: ModelTier,
    expected_effort: EffortLevel,
    expected_read_only: bool,
) -> None:
    classifier = RuleBasedClassifier(app_config.classifier)
    req = classifier.classify(RouteContext(prompt=prompt))
    assert req.task_kind is expected_kind
    assert req.model_tier is expected_tier
    assert req.effort is expected_effort
    assert req.read_only is expected_read_only


@pytest.mark.parametrize(
    "prompt",
    [
        "Non credo che sia questo il punto",
        "Cosa sai delle credenziali?",
        "Qual è l'address dell'author?",
        "Una nota sul sistema operativo in uso",
        "Descrizione generale del modulo",
    ],
)
def test_rules_avoid_short_stem_false_positives(app_config: AppConfig, prompt: str) -> None:
    classifier = RuleBasedClassifier(app_config.classifier)
    req = classifier.classify(RouteContext(prompt=prompt))
    assert req.read_only is True
    assert req.task_kind is TaskKind.READ_ONLY


def test_rules_unrecognized_prompt_defaults_to_read_only_and_suggests_write(
    app_config: AppConfig,
) -> None:
    classifier = RuleBasedClassifier(app_config.classifier)
    req = classifier.classify(RouteContext(prompt="Modulo parser TOML"))
    assert req.task_kind is TaskKind.READ_ONLY
    assert req.model_tier is ModelTier.DEFAULT
    assert req.effort is EffortLevel.MEDIUM
    assert req.read_only is True
    assert any("--write" in rule for rule in req.matched_rules)


def test_rules_read_only_and_write_flags_always_prevail(app_config: AppConfig) -> None:
    classifier = RuleBasedClassifier(app_config.classifier)
    req_ro = classifier.classify(
        RouteContext(prompt="Elimina tutte le tabelle del database", read_only=True)
    )
    assert req_ro.read_only is True
    assert req_ro.task_kind is TaskKind.READ_ONLY

    req_rw = classifier.classify(RouteContext(prompt="Fai una revisione", read_only=False))
    assert req_rw.task_kind is TaskKind.REVIEW
    assert req_rw.read_only is False


def test_rules_many_files_elevates_complexity_to_high(app_config: AppConfig) -> None:
    classifier = RuleBasedClassifier(app_config.classifier)
    req = classifier.classify(RouteContext(prompt="Rinomina una variabile", files_count=5))
    assert req.model_tier is ModelTier.CAPABLE
    assert req.effort is EffortLevel.HIGH


@pytest.mark.parametrize(
    ("prompt", "expected_kind", "expected_read_only"),
    [
        ("Correggi i problemi trovati nell'audit", TaskKind.CODE_WRITE, False),
        ("Implementa la critica costruttiva nel form", TaskKind.CODE_WRITE, False),
        ("Scrivi una revisione del modulo", TaskKind.REVIEW, True),
        ("Fai un audit di sicurezza", TaskKind.REVIEW, True),
        ("Scrivi un audit", TaskKind.REVIEW, True),
        ("Fai una code review", TaskKind.REVIEW, True),
    ],
)
def test_rules_explicit_write_overrides_review_but_doc_verbs_stay_review(
    app_config: AppConfig,
    prompt: str,
    expected_kind: TaskKind,
    expected_read_only: bool,
) -> None:
    classifier = RuleBasedClassifier(app_config.classifier)
    req = classifier.classify(RouteContext(prompt=prompt))
    assert req.task_kind is expected_kind
    assert req.read_only is expected_read_only


@pytest.mark.parametrize(
    ("prompt", "expected_kind", "expected_read_only"),
    [
        ("Mi dici chi crea il file di log?", TaskKind.READ_ONLY, True),
        ("Puoi spiegarmi come si crea una tabella?", TaskKind.READ_ONLY, True),
        ("Mi spieghi come aggiungere un campo?", TaskKind.READ_ONLY, True),
        ("Mi implementi una funzione?", TaskKind.CODE_WRITE, False),
        ("Puoi aggiungere un pulsante?", TaskKind.CODE_WRITE, False),
    ],
)
def test_rules_polite_questions_vs_polite_write_requests(
    app_config: AppConfig,
    prompt: str,
    expected_kind: TaskKind,
    expected_read_only: bool,
) -> None:
    classifier = RuleBasedClassifier(app_config.classifier)
    req = classifier.classify(RouteContext(prompt=prompt))
    assert req.task_kind is expected_kind
    assert req.read_only is expected_read_only


def test_empty_prompt_raises_value_error(app_config: AppConfig) -> None:
    classifier = RuleBasedClassifier(app_config.classifier)
    with pytest.raises(ValueError):
        classifier.classify(RouteContext(prompt="   "))


def test_model_classifier_valid_json_runs_in_empty_temp_dir(app_config: AppConfig) -> None:
    calls: list[dict[str, object]] = []

    def fake_runner(
        invocation: Invocation,
        *,
        cwd: str,
        extra_env: dict[str, str],
        timeout_seconds: int,
        stream_output: bool,
    ) -> ProcessResult:
        calls.append(
            {
                "argv": invocation.argv,
                "cwd": cwd,
                "extra_env": extra_env,
                "timeout": timeout_seconds,
                "stream_output": stream_output,
            }
        )
        assert list(Path(cwd).iterdir()) == []
        return ProcessResult(
            returncode=0,
            started=True,
            timed_out=False,
            stdout_tail='{"kind": "code_write", "complexity": "low", "critical": false}',
            stderr_tail="",
        )

    classifier = ModelClassifier(app_config, make_fake_registry(), runner=fake_runner)
    req = classifier.classify(RouteContext(prompt="Aggiungi un piccolo log"))
    assert len(calls) == 1
    assert calls[0]["timeout"] == 45
    assert calls[0]["stream_output"] is False
    assert req.task_kind is TaskKind.CODE_WRITE
    assert req.model_tier is ModelTier.DEFAULT
    assert req.effort is EffortLevel.LOW
    assert req.read_only is False


def test_model_classifier_extracts_json_with_surrounding_text(app_config: AppConfig) -> None:
    def fake_runner(
        invocation: Invocation,
        **_kwargs: object,
    ) -> ProcessResult:
        _ = invocation
        return ProcessResult(
            returncode=0,
            started=True,
            timed_out=False,
            stdout_tail=(
                "Ecco la risposta:\n```json\n"
                '{"kind": "review", "complexity": "high", "critical": true}\n'
                "```\nFine."
            ),
            stderr_tail="",
        )

    classifier = ModelClassifier(app_config, make_fake_registry(), runner=fake_runner)
    req = classifier.classify(RouteContext(prompt="Audit sicurezza"))
    assert req.task_kind is TaskKind.REVIEW
    assert req.model_tier is ModelTier.REVIEW
    assert req.effort is EffortLevel.HIGH
    assert req.read_only is True


def test_model_classifier_rejects_invalid_values_and_falls_back_to_next_provider(
    app_config: AppConfig,
) -> None:
    seen_clis: list[str] = []

    def fake_runner(
        invocation: Invocation,
        **_kwargs: object,
    ) -> ProcessResult:
        seen_clis.append(invocation.argv[0])
        if invocation.argv[0] == "antigravity":
            return ProcessResult(
                returncode=0,
                started=True,
                timed_out=False,
                stdout_tail='{"kind": "invented", "complexity": "low", "critical": false}',
                stderr_tail="",
            )
        return ProcessResult(
            returncode=0,
            started=True,
            timed_out=False,
            stdout_tail='{"kind": "read_only", "complexity": "medium", "critical": false}',
            stderr_tail="",
        )

    classifier = ModelClassifier(app_config, make_fake_registry(), runner=fake_runner)
    req = classifier.classify(RouteContext(prompt="Analizza questo modulo"))
    assert seen_clis == ["antigravity", "claude-code"]
    assert req.task_kind is TaskKind.READ_ONLY
    assert req.model_tier is ModelTier.DEFAULT
    assert req.effort is EffortLevel.MEDIUM


def test_model_classifier_skips_disabled_provider_and_falls_back_on_timeout(
    app_config: AppConfig,
) -> None:
    clis = dict(app_config.clis)
    clis["antigravity"] = replace(clis["antigravity"], enabled=False)
    cfg = replace(app_config, clis=clis)

    seen_clis: list[str] = []

    def fake_runner(
        invocation: Invocation,
        **_kwargs: object,
    ) -> ProcessResult:
        seen_clis.append(invocation.argv[0])
        return ProcessResult(
            returncode=124,
            started=True,
            timed_out=True,
            stdout_tail="",
            stderr_tail="",
        )

    classifier = ModelClassifier(cfg, make_fake_registry(), runner=fake_runner)
    req = classifier.classify(RouteContext(prompt="Sistema il bug del login"))
    assert seen_clis == ["claude-code"]
    assert req.task_kind is TaskKind.CODE_WRITE
    assert any("ripiego su regole" in rule for rule in req.matched_rules)
    assert any("antigravity disattivato" in rule for rule in req.matched_rules)
    assert any("claude-code timeout" in rule for rule in req.matched_rules)


def test_model_classifier_truncates_very_long_prompt(app_config: AppConfig) -> None:
    captured_stdin: list[str] = []

    def fake_runner(
        invocation: Invocation,
        **_kwargs: object,
    ) -> ProcessResult:
        if invocation.stdin is not None:
            captured_stdin.append(invocation.stdin)
        else:
            captured_stdin.append(" ".join(invocation.argv))
        return ProcessResult(
            returncode=0,
            started=True,
            timed_out=False,
            stdout_tail='{"kind": "code_write", "complexity": "high", "critical": false}',
            stderr_tail="",
        )

    classifier = ModelClassifier(app_config, make_fake_registry(), runner=fake_runner)
    long_prompt = ("A" * 4500) + ("B" * 2000) + ("Z" * 1000)
    classifier.classify(RouteContext(prompt=long_prompt))
    assert len(captured_stdin) == 1
    assert "A" * 100 in captured_stdin[0]
    assert "Z" * 100 in captured_stdin[0]
    assert "[troncato]" in captured_stdin[0]


def test_model_classifier_temp_dir_cleanup_errors_are_ignored(
    app_config: AppConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Su Windows un processo figlio può tenere aperta la cartella di lavoro: la
    # pulizia deve essere un tentativo, che non fa fallire la classificazione.
    # Il comportamento di `tempfile` con `ignore_cleanup_errors=True` è della
    # libreria standard; qui si verifica che il classificatore lo richieda.
    seen_kwargs: list[dict[str, Any]] = []

    class SpyTemporaryDirectory(tempfile.TemporaryDirectory[str]):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            seen_kwargs.append(kwargs)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(tempfile, "TemporaryDirectory", SpyTemporaryDirectory)

    def fake_runner(invocation: Invocation, **_kwargs: object) -> ProcessResult:
        _ = invocation
        return ProcessResult(
            returncode=0,
            started=True,
            timed_out=False,
            stdout_tail='{"kind": "code_write", "complexity": "low", "critical": false}',
            stderr_tail="",
        )

    classifier = ModelClassifier(app_config, make_fake_registry(), runner=fake_runner)
    req = classifier.classify(RouteContext(prompt="Aggiungi un piccolo log"))
    assert req.task_kind is TaskKind.CODE_WRITE
    assert len(seen_kwargs) == 1
    assert seen_kwargs[0]["ignore_cleanup_errors"] is True
    assert seen_kwargs[0]["prefix"] == "ai-router-cls-"
