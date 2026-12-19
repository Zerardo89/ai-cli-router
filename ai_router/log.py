"""Registro JSONL delle decisioni di routing senza credenziali o variabili d'ambiente."""

from __future__ import annotations

import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, TextIO

if TYPE_CHECKING:
    from ai_router.router import Route

_SECRET_REPLACEMENTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"
            r"(?:.*?-----END [A-Z0-9 ]*PRIVATE KEY-----|.*$)",
            re.DOTALL,
        ),
        "[REDACTED]",
    ),
    (
        re.compile(r"\beyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\b"),
        "[REDACTED]",
    ),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{8,}\b"), "[REDACTED]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{8,}\b"), "[REDACTED]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{8,}\b"), "[REDACTED]"),
    (re.compile(r"\bsbp_[A-Za-z0-9_-]{8,}\b"), "[REDACTED]"),
    (re.compile(r"\bsb_secret_[A-Za-z0-9_-]{8,}\b"), "[REDACTED]"),
    (re.compile(r"\bAKIA[0-9A-Z]{12,}\b"), "[REDACTED]"),
    (re.compile(r"\bAIza[A-Za-z0-9_-]{12,}\b"), "[REDACTED]"),
    (re.compile(r"\bBearer\s+[A-Za-z0-9._-]{8,}\b", re.IGNORECASE), "[REDACTED]"),
    (
        re.compile(r"\b([a-zA-Z][a-zA-Z0-9+.-]*://[^\s:/@]+:)([^\s/@]+)(@)"),
        r"\1[REDACTED]\3",
    ),
    (
        re.compile(
            r"\b(?:api[_-]?key|token|secret|password|passphrase)\s*"
            r"(?:[:=]|\b(?:è|e'|is)(?=\s))\s*['\"]?[^\s'\"]{3,}['\"]?",
            re.IGNORECASE,
        ),
        "[REDACTED]",
    ),
)


def sanitize_text(text: str, max_chars: int | None = None) -> str:
    """Normalizza gli spazi, oscura eventuali pattern segreti e tronca il testo."""
    collapsed = " ".join(text.split())
    sanitized = collapsed
    for pattern, replacement in _SECRET_REPLACEMENTS:
        sanitized = pattern.sub(replacement, sanitized)
    if max_chars is not None and max_chars > 0 and len(sanitized) > max_chars:
        if max_chars <= 3:
            return sanitized[:max_chars]
        return f"{sanitized[: max_chars - 3]}..."
    return sanitized


def log_decision(
    log_path: str | Path,
    prompt: str,
    route: Route,
    *,
    mode: str = "route",
    max_prompt_chars: int = 160,
    log_prompt: bool = False,
) -> Path:
    """Appende una riga JSONL con la decisione di routing al file indicato."""
    target = Path(log_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    record: dict[str, object] = {
        "timestamp": datetime.now(tz=UTC).isoformat(timespec="seconds"),
        "mode": mode,
        "prompt_length": len(prompt),
        "cli": route.cli,
        "model": route.model,
        "effort": route.effort,
        "motivo": sanitize_text(route.motivo),
        "read_only": route.read_only,
        "fallback_used": route.fallback_used,
    }
    if log_prompt:
        record["prompt_preview"] = sanitize_text(prompt, max_chars=max_prompt_chars)

    line = json.dumps(record, ensure_ascii=False)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(f"{line}\n")
    return target


def try_log_decision(
    log_path: str | Path,
    prompt: str,
    route: Route,
    *,
    mode: str = "route",
    max_prompt_chars: int = 160,
    log_prompt: bool = False,
    warning_stream: TextIO | None = None,
) -> Path | None:
    """Scrive il registro producendo un avviso su stderr se la scrittura fallisce."""
    try:
        return log_decision(
            log_path,
            prompt,
            route,
            mode=mode,
            max_prompt_chars=max_prompt_chars,
            log_prompt=log_prompt,
        )
    except OSError as exc:
        target_err = warning_stream if warning_stream is not None else sys.stderr
        print(f"Avviso: impossibile scrivere il registro '{log_path}': {exc}", file=target_err)
        return None
