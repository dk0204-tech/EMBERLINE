"""Safe prompt variable substitution. No code execution, no template engine."""

from __future__ import annotations

import re

VARIABLE_PATTERN = re.compile(r"\{\{\s*([a-zA-Z][a-zA-Z0-9_.-]{0,39})\s*\}\}")
MAX_VALUE_LENGTH = 4000


def extract_variables(body: str) -> list[str]:
    seen: list[str] = []
    for match in VARIABLE_PATTERN.finditer(body or ""):
        name = match.group(1)
        if name not in seen:
            seen.append(name)
    return seen


def render_prompt(body: str, values: dict[str, object] | None = None) -> dict[str, object]:
    """Replace ``{{name}}`` variables with string values only.

    Unknown placeholders are left visible and reported. Values are converted
    to strings and length-capped; no expression or code is evaluated.
    Missing variables are reported and not silently blanked.
    """
    supplied = values or {}
    used: list[str] = []
    missing: list[str] = []

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in supplied or supplied[name] is None:
            if name not in missing:
                missing.append(name)
            return match.group(0)
        value = str(supplied[name])
        if len(value) > MAX_VALUE_LENGTH:
            value = value[:MAX_VALUE_LENGTH]
        if name not in used:
            used.append(name)
        return value

    rendered = VARIABLE_PATTERN.sub(replace, body or "")
    declared = extract_variables(body or "")
    unknown = [name for name in supplied if name not in declared]
    return {
        "rendered": rendered,
        "used_variables": used,
        "missing_variables": missing,
        "unknown_variables": unknown,
    }
