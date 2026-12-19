"""Funzioni pure per normalizzare e scomporre gli identificativi dei modelli AI."""

from __future__ import annotations

import re

_EFFORT_SUFFIX_RE = re.compile(r"-(?:low|medium|high|xhigh|max)$")
_MODEL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_VERSION_TOKEN_RE = re.compile(r"^\d+(?:\.\d+)*$")

__all__ = [
    "parse_model_catalog",
    "parse_model_id",
    "strip_effort_suffix",
]


def strip_effort_suffix(model_id: str) -> str:
    """Rimuove un eventuale suffisso effort finale (`-low|-medium|-high|-xhigh|-max`)."""
    return _EFFORT_SUFFIX_RE.sub("", model_id.strip())


def parse_model_catalog(raw_output: str) -> tuple[str, ...]:
    """Analizza l'output testuale `<id>\\t<nome>` estraendo gli id base senza duplicati."""
    seen: set[str] = set()
    ordered: list[str] = []
    for line in raw_output.splitlines():
        if "\t" not in line:
            continue
        raw_id = line.split("\t", 1)[0].strip()
        if not raw_id or not _MODEL_ID_RE.fullmatch(raw_id):
            continue
        base_id = strip_effort_suffix(raw_id)
        if not base_id or not _MODEL_ID_RE.fullmatch(base_id):
            continue
        if base_id not in seen:
            seen.add(base_id)
            ordered.append(base_id)
    return tuple(ordered)


def parse_model_id(model_id: str) -> tuple[str, tuple[int, ...]]:
    """Scompone un id modello base in `(famiglia, versione)`.

    Versione assente equivale a `()`, cioè la più bassa nel confronto tra tuple.
    """
    cleaned = model_id.strip().lower()
    if not cleaned:
        return "", ()

    body = cleaned.removeprefix("gemini-")
    tokens = [tok for tok in body.split("-") if tok]
    family_tokens: list[str] = []
    version_parts: list[int] = []
    for token in tokens:
        if _VERSION_TOKEN_RE.match(token):
            version_parts.extend(int(part) for part in token.split("."))
        else:
            family_tokens.append(token)

    if not family_tokens:
        return cleaned, ()
    return "-".join(family_tokens), tuple(version_parts)
