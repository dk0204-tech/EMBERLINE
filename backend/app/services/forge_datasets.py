"""Pure dataset validation for Model Forge.

No training dependencies. Used by the backend Dataset Studio API and by the
isolated training CLI. Every dataset must declare a known source and a
confirmed licence. Validation never logs dataset contents.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from typing import Any

ALLOWED_ROLES = {"system", "user", "assistant"}
KNOWN_LICENSES = {
    "apache-2.0",
    "mit",
    "bsd-2-clause",
    "bsd-3-clause",
    "cc-by-4.0",
    "cc-by-sa-4.0",
    "cc0-1.0",
    "qwen-research",
    "llama3.1",
    "llama3.2",
    "gemma",
    "openrail",
}
LICENSE_ALIASES = {
    "apache 2.0": "apache-2.0",
    "apache2": "apache-2.0",
    "apache-2": "apache-2.0",
    "apache-2.0": "apache-2.0",
    "mit": "mit",
    "cc-by-4.0": "cc-by-4.0",
    "cc-by-sa-4.0": "cc-by-sa-4.0",
    "cc0-1.0": "cc0-1.0",
    "qwen-research": "qwen-research",
    "qwen research license": "qwen-research",
}
MAX_ENTRY_CHARS = 100_000
MAX_MESSAGES_PER_ENTRY = 60
NEAR_DUPLICATE_THRESHOLD = 0.85
MIN_SPLIT_ROWS = 5

PII_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    (
        "phone",
        re.compile(r"(?<!\w)(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{3}\)?[\s.-]?)\d{3}[\s.-]?\d{4}(?!\w)"),
        "[REDACTED_PHONE]",
    ),
    ("ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED_SSN]"),
    ("credit_card", re.compile(r"\b(?:\d[ -]*?){13,16}\b"), "[REDACTED_CARD]"),
    ("ipv4", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "[REDACTED_IP]"),
]
SCRIPT_PATTERNS = {
    "latin": re.compile(r"[A-Za-z]"),
    "cjk": re.compile(r"[\u3400-\u9fff]"),
    "cyrillic": re.compile(r"[\u0400-\u04ff]"),
    "arabic": re.compile(r"[\u0600-\u06ff]"),
    "devanagari": re.compile(r"[\u0900-\u097f]"),
}
REQUIRED_CARD_SECTIONS = (
    "identity",
    "base model",
    "license",
    "training method",
    "evaluation",
    "limitations",
)


def normalize_license(value: str | None) -> str:
    raw = (value or "").strip().lower()
    if not raw:
        return ""
    return LICENSE_ALIASES.get(raw, raw)


def license_is_acceptable(
    license_value: str | None, license_url: str | None, license_confirmed: bool
) -> tuple[bool, str | None]:
    normalized = normalize_license(license_value)
    if not normalized or normalized in {"unknown", "unlicensed", "none", "other"}:
        return False, "license_unknown"
    if normalized in KNOWN_LICENSES:
        return True, None
    # A custom licence is accepted only with an explicit URL and confirmation.
    if license_confirmed and license_url and license_url.startswith(("https://", "http://")):
        return True, None
    return False, "license_not_confirmed"


def _canonical_entry(entry: dict[str, Any]) -> dict[str, Any]:
    messages = entry.get("messages")
    if not isinstance(messages, list):
        messages = []
    cleaned = []
    for item in messages:
        if isinstance(item, dict):
            cleaned.append(
                {
                    "role": str(item.get("role", "")),
                    "content": str(item.get("content", "")),
                }
            )
        else:
            cleaned.append({"role": "", "content": ""})
    return {"messages": cleaned}


def validate_entries(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Validate structure, roles, chat template shape, duplicates and PII."""
    errors: list[str] = []
    warnings: list[str] = []
    normalized: list[dict[str, Any]] = []
    pii_counts: Counter[str] = Counter()
    script_counts: Counter[str] = Counter()

    if not entries:
        errors.append("empty_dataset")

    for index, raw in enumerate(entries):
        if not isinstance(raw, dict):
            errors.append(f"row_{index}:not_an_object")
            continue
        messages = raw.get("messages")
        if not isinstance(messages, list) or not messages:
            errors.append(f"row_{index}:messages_missing")
            continue
        if len(messages) > MAX_MESSAGES_PER_ENTRY:
            errors.append(f"row_{index}:too_many_messages")
            continue
        cleaned_messages: list[dict[str, str]] = []
        row_ok = True
        for message_index, message in enumerate(messages):
            if not isinstance(message, dict):
                errors.append(f"row_{index}.message_{message_index}:not_an_object")
                row_ok = False
                break
            role = message.get("role")
            content = message.get("content")
            if role not in ALLOWED_ROLES:
                errors.append(f"row_{index}.message_{message_index}:invalid_role")
                row_ok = False
                break
            if not isinstance(content, str) or not content.strip():
                errors.append(f"row_{index}.message_{message_index}:empty_content")
                row_ok = False
                break
            if len(content) > MAX_ENTRY_CHARS:
                errors.append(f"row_{index}.message_{message_index}:too_long")
                row_ok = False
                break
            cleaned_messages.append({"role": str(role), "content": content})
        if not row_ok:
            continue
        roles = [m["role"] for m in cleaned_messages]
        if "user" not in roles or "assistant" not in roles:
            errors.append(f"row_{index}:conversation_needs_user_and_assistant")
            continue
        if roles[-1] != "assistant":
            errors.append(f"row_{index}:conversation_must_end_with_assistant")
            continue
        # Chat template sanity: system only first; no consecutive assistant turns.
        if "system" in roles[1:]:
            errors.append(f"row_{index}:system_must_be_first")
            continue
        if any(roles[i] == "assistant" and roles[i + 1] == "assistant" for i in range(len(roles) - 1)):
            errors.append(f"row_{index}:consecutive_assistant_turns")
            continue
        normalized.append(
            {
                "messages": cleaned_messages,
                **({"metadata": raw["metadata"]} if isinstance(raw.get("metadata"), dict) else {}),
            }
        )
        text = "\n".join(m["content"] for m in cleaned_messages)
        for label, pattern, _ in PII_PATTERNS:
            found = len(pattern.findall(text))
            if found:
                pii_counts[label] += found
        for label, pattern in SCRIPT_PATTERNS.items():
            count = len(pattern.findall(text))
            if count:
                script_counts[label] += count

    # Exact and near duplicates. Near duplicates use token Jaccard.
    exact_hashes: dict[str, int] = {}
    duplicate_rows: list[int] = []
    near_duplicates: list[list[int]] = []
    canonical_texts: list[str] = []
    token_sets: list[set[str]] = []
    for index, entry in enumerate(normalized):
        text = "\n".join(f"{m['role']}:{m['content']}" for m in entry["messages"])
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if digest in exact_hashes:
            duplicate_rows.append(index)
        else:
            exact_hashes[digest] = index
        tokens = set(re.findall(r"[a-z0-9]{3,}", text.lower()))
        token_sets.append(tokens)
        for previous_index, previous_tokens in enumerate(token_sets[:-1]):
            if previous_index in duplicate_rows:
                continue
            if not tokens or not previous_tokens:
                continue
            union = tokens | previous_tokens
            similarity = len(tokens & previous_tokens) / len(union) if union else 0.0
            if similarity >= NEAR_DUPLICATE_THRESHOLD:
                near_duplicates.append([previous_index, index])
        canonical_texts.append(text)

    # Deterministic group-aware split: identical conversation hashes stay together.
    splits: dict[str, list[int]] = {"train": [], "validation": [], "test": []}
    if normalized:
        groups: dict[str, list[int]] = {}
        for index, entry in enumerate(normalized):
            text = canonical_texts[index]
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            groups.setdefault(digest, []).append(index)
        ordered = sorted(groups.items(), key=lambda item: hashlib.sha256(item[0].encode()).hexdigest())
        if len(normalized) < MIN_SPLIT_ROWS:
            for _, members in ordered:
                splits["train"].extend(members)
            warnings.append("small_dataset_all_rows_in_train")
        else:
            total = len(normalized)
            val_target = max(1, total // 10)
            test_target = max(1, total // 10)
            train_target = max(1, total - val_target - test_target)
            assigned = 0
            for _, members in ordered:
                bucket = (
                    "train"
                    if assigned < train_target
                    else "validation"
                    if assigned < train_target + val_target
                    else "test"
                )
                splits[bucket].extend(members)
                assigned += len(members)
    leakage = [row for bucket in splits.values() for row in bucket]
    split_integrity = len(leakage) == len(normalized) and len(set(leakage)) == len(leakage)
    if not split_integrity:
        errors.append("split_integrity_failed")

    total_rows = len(normalized)
    total_scripts = sum(script_counts.values())
    script_summary = {
        label: round(count / total_scripts, 3) if total_scripts else 0.0
        for label, count in sorted(script_counts.items())
    }
    pii_findings = {label: count for label, count in sorted(pii_counts.items())}
    if duplicate_rows:
        warnings.append(f"{len(duplicate_rows)}_exact_duplicate_rows")
    if near_duplicates:
        warnings.append(f"{len(near_duplicates)}_near_duplicate_pairs")
    if pii_findings:
        warnings.append("pii_detected")

    return {
        "valid": not errors,
        "errors": errors[:100],
        "warnings": warnings,
        "row_count": total_rows,
        "splits": {key: len(value) for key, value in splits.items()},
        "split_indices": splits,
        "split_integrity": split_integrity,
        "duplicate_rows": duplicate_rows[:200],
        "near_duplicate_pairs": near_duplicates[:200],
        "pii_findings": pii_findings,
        "script_estimate": script_summary,
        "normalized_entries": normalized,
    }


def redact_entries(entries: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Redact detected PII from message content. Returns new entries and counts."""
    counts: Counter[str] = Counter()
    redacted: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            redacted.append(entry)
            continue
        messages = entry.get("messages")
        if not isinstance(messages, list):
            redacted.append(entry)
            continue
        new_messages = []
        for message in messages:
            if not isinstance(message, dict) or not isinstance(message.get("content"), str):
                new_messages.append(message)
                continue
            content = message["content"]
            for label, pattern, replacement in PII_PATTERNS:
                content, replaced = pattern.subn(replacement, content)
                if replaced:
                    counts[label] += replaced
            new_messages.append({**message, "content": content})
        redacted.append({**entry, "messages": new_messages})
    return redacted, dict(counts)


def dataset_hash(entries: list[dict[str, Any]]) -> str:
    canonical = json.dumps(entries, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_quality_report(
    entries: list[dict[str, Any]],
    *,
    license_value: str | None,
    license_url: str | None,
    license_confirmed: bool,
    source: str | None,
    redact: bool = False,
) -> dict[str, Any]:
    """Full quality report. When redact=True, entries are redacted first."""
    license_ok, license_error = license_is_acceptable(license_value, license_url, license_confirmed)
    working = entries
    redaction: dict[str, int] = {}
    if redact:
        working, redaction = redact_entries(entries)
    report = validate_entries(working)
    errors = list(report["errors"])
    if not source or not str(source).strip():
        errors.append("source_required")
    if not license_ok:
        errors.append(license_error or "license_invalid")
    if redaction:
        report["redacted_pii"] = redaction
    report["entries"] = working
    report["errors"] = errors[:100]
    report["valid"] = not errors
    report["license"] = normalize_license(license_value)
    report["license_accepted"] = license_ok
    report["content_hash"] = dataset_hash(working)
    return report


def model_card_sections_ok(card: str) -> tuple[bool, list[str]]:
    lowered = (card or "").lower()
    missing = [section for section in REQUIRED_CARD_SECTIONS if section not in lowered]
    return not missing, missing
