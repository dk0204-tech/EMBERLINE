"""Unified model status and operator inference verification records.

These states are deliberately separate:

DISCOVERED -> HOSTED_READY / CONFIGURATION_REQUIRED -> CONFIGURED_UNVERIFIED
-> MODEL_VERIFIED -> INFERENCE_VERIFIED, with UNAVAILABLE as a terminal failure.

A Hub or provider metadata answer can reach MODEL_VERIFIED. Only an explicit
operator verification run can reach INFERENCE_VERIFIED.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger("emberline.model_status")

STATUS_LABELS = {
    "DISCOVERED": "Discovered",
    "HOSTED_READY": "Hosted ready",
    "LOCAL_CANDIDATE": "Local candidate",
    "CONFIGURATION_REQUIRED": "Configuration required",
    "CONFIGURED_UNVERIFIED": "Configured, unverified",
    "MODEL_VERIFIED": "Model verified",
    "INFERENCE_VERIFIED": "Inference verified",
    "UNAVAILABLE": "Unavailable",
}

ATTEMPT_STATUSES = frozenset(
    {
        "success",
        "auth_failed",
        "insufficient_credits",
        "model_unavailable",
        "timeout",
        "rate_limited",
        "failed",
    }
)

MAX_RECORDS = 300
MAX_FILE_BYTES = 256_000
_CODE = re.compile(r"^[a-z0-9_]{1,64}$")
_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$")


def iso_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_ERROR_TO_ATTEMPT = {
    "provider_auth_failed": "auth_failed",
    "hf_insufficient_credits": "insufficient_credits",
    "model_not_available": "model_unavailable",
    "model_not_supported": "model_unavailable",
    "hf_model_gated": "model_unavailable",
    "hf_timeout": "timeout",
    "provider_timeout": "timeout",
    "provider_rate_limited": "rate_limited",
}


def attempt_status_for_code(code: str) -> str:
    """Map a provider error code to one recorded attempt category."""
    return _ERROR_TO_ATTEMPT.get(code, "failed")


def _valid_time(value: object) -> str | None:
    if not isinstance(value, str) or not _ISO.match(value):
        return None
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return value


def _safe_record(value: object) -> dict[str, Any] | None:
    """Copy only known fields. Never keep a prompt, response or header."""
    if not isinstance(value, dict):
        return None
    model_id = value.get("model_id")
    provider = value.get("provider")
    provider_model_id = value.get("provider_model_id")
    checked_at = _valid_time(value.get("checked_at"))
    status = value.get("status")
    if not isinstance(model_id, str) or not model_id or len(model_id) > 200:
        return None
    if not isinstance(provider, str) or not provider or len(provider) > 80:
        return None
    if (
        not isinstance(provider_model_id, str)
        or not provider_model_id
        or len(provider_model_id) > 200
    ):
        return None
    if checked_at is None or status not in ATTEMPT_STATUSES:
        return None
    response_status = value.get("response_status")
    if not isinstance(response_status, int) or not 100 <= response_status <= 599:
        response_status = None
    duration = value.get("duration_ms")
    if not isinstance(duration, int) or not 0 <= duration <= 600_000:
        duration = None
    error_code = value.get("error_code")
    if not isinstance(error_code, str) or not _CODE.match(error_code):
        error_code = None
    repo_id = value.get("repo_id")
    if not isinstance(repo_id, str) or len(repo_id) > 200:
        repo_id = None
    return {
        "model_id": model_id,
        "repo_id": repo_id,
        "provider": provider,
        "provider_model_id": provider_model_id,
        "checked_at": checked_at,
        "status": status,
        "response_status": response_status,
        "duration_ms": duration,
        "error_code": error_code,
    }


class InferenceVerificationStore:
    """Read an operator-owned JSON record. Missing or invalid files are empty."""

    def __init__(self, path: str = "") -> None:
        self.path = path.strip()
        self._records: dict[tuple[str, str, str], dict[str, Any]] = {}
        self._mtime: float | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.path)

    def refresh(self) -> None:
        if not self.path:
            self._records = {}
            self._mtime = None
            return
        try:
            stat = Path(self.path).stat()
        except OSError:
            self._records = {}
            self._mtime = None
            return
        if self._mtime is not None and stat.st_mtime == self._mtime:
            return
        if stat.st_size > MAX_FILE_BYTES:
            logger.warning("inference_verification_file_too_large")
            self._records = {}
            self._mtime = stat.st_mtime
            return
        try:
            payload = json.loads(Path(self.path).read_text(encoding="utf-8"))
            entries = payload.get("verifications") if isinstance(payload, dict) else payload
            if not isinstance(entries, list):
                entries = []
            records: dict[tuple[str, str, str], dict[str, Any]] = {}
            for entry in entries[-MAX_RECORDS:]:
                safe = _safe_record(entry)
                if safe is None:
                    continue
                key = (
                    safe["model_id"],
                    safe["provider"],
                    safe["provider_model_id"],
                )
                records[key] = safe
            self._records = records
            self._mtime = stat.st_mtime
        except (OSError, ValueError, UnicodeError):
            logger.warning("inference_verification_file_unreadable")
            self._records = {}
            self._mtime = stat.st_mtime

    def latest(
        self, model_id: str, provider: str, provider_model_id: str
    ) -> dict[str, Any] | None:
        self.refresh()
        record = self._records.get((model_id, provider, provider_model_id))
        return dict(record) if record else None

    def success(
        self, model_id: str, provider: str, provider_model_id: str
    ) -> dict[str, Any] | None:
        record = self.latest(model_id, provider, provider_model_id)
        if record and record.get("status") == "success":
            return record
        return None


def append_verification(path: str, record: dict[str, Any]) -> dict[str, Any]:
    """Append one sanitised attempt atomically. Never stores content or secrets."""
    safe = _safe_record(record)
    if safe is None:
        raise ValueError("invalid verification record")
    if not path.strip():
        raise ValueError("no verification record path")
    target = Path(path)
    entries: list[dict[str, Any]] = []
    if target.exists():
        try:
            payload = json.loads(target.read_text(encoding="utf-8"))
            existing = payload.get("verifications") if isinstance(payload, dict) else payload
            if isinstance(existing, list):
                entries = [
                    item
                    for item in (_safe_record(entry) for entry in existing[-MAX_RECORDS:])
                    if item is not None
                ]
        except (OSError, ValueError, UnicodeError):
            entries = []
    entries.append(safe)
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(
        prefix=".emberline-verification-", dir=str(target.parent)
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(
                {"version": 1, "verifications": entries[-MAX_RECORDS:]},
                stream,
                indent=2,
                sort_keys=True,
            )
            stream.write("\n")
        os.replace(temporary, target)
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return safe


def catalogue_state(
    verification: str, provider_available: bool | None, inference_verified: bool
) -> str:
    if provider_available is False or verification == "unavailable":
        return "UNAVAILABLE"
    if inference_verified:
        return "INFERENCE_VERIFIED"
    if verification == "verified":
        return "MODEL_VERIFIED"
    return "CONFIGURED_UNVERIFIED"


def hub_state(
    model: dict[str, Any],
    executable: dict[str, Any] | None,
    inference_verified: bool,
    hf_enabled: bool,
    hf_configured: bool,
) -> str:
    if executable is not None:
        return catalogue_state(
            str(executable.get("verification_status") or "unverified"),
            executable.get("provider_available"),  # type: ignore[arg-type]
            inference_verified,
        )
    compatibility = model.get("compatibility")
    if compatibility in {"GATED", "UNSUPPORTED"}:
        return "UNAVAILABLE"
    if model.get("hosted_ready"):
        # The metadata qualifies; operator configuration is the missing step.
        return "CONFIGURATION_REQUIRED" if (hf_enabled or hf_configured) else "HOSTED_READY"
    if model.get("local_candidate"):
        return "LOCAL_CANDIDATE"
    if compatibility == "UNKNOWN":
        return "DISCOVERED"
    return "DISCOVERED"


def readiness(
    model: dict[str, Any],
    executable: dict[str, Any] | None,
    inference: dict[str, Any] | None,
) -> dict[str, bool | None]:
    return {
        "discovery_confirmed": True,
        "provider_mapping_confirmed": bool(model.get("hosted_ready")),
        "provider_connectivity_confirmed": (
            executable.get("provider_available") if executable is not None else None
        ),
        "model_id_confirmed": bool(
            executable is not None and executable.get("verification_status") == "verified"
        ),
        "hosted_execution_configured": executable is not None,
        "inference_tested": bool(inference and inference.get("status") == "success"),
    }


def configuration_for(model: dict[str, Any]) -> dict[str, Any] | None:
    """Return an allowlist snippet. It never contains a token."""
    model_id = model.get("id")
    if not isinstance(model_id, str) or not model_id:
        return None
    providers = model.get("providers")
    pinned: str | None = None
    if isinstance(providers, list):
        for provider in providers:
            if isinstance(provider, dict) and provider.get("status") == "live":
                name = provider.get("name")
                if isinstance(name, str) and name:
                    pinned = f"{model_id}@{name}"
                    break
    lines = [
        "HF_HOSTED_ENABLED=true",
        f"HF_HOSTED_ALLOWED_MODELS={model_id}",
    ]
    return {
        "allowlist_entry": model_id,
        "optional_pinned_entry": pinned,
        "env": "\n".join(lines),
        "note": (
            "Add the entry to the backend environment, restart the service, then reload "
            "the model catalogue. This snippet contains no token."
        ),
    }


def status_payload(
    state: str,
    model: dict[str, Any],
    executable: dict[str, Any] | None,
    inference: dict[str, Any] | None,
    checked_at: str | None,
    provider_checked_at: str | None,
) -> dict[str, Any]:
    success = inference if inference and inference.get("status") == "success" else None
    reasons: list[str] = []
    if state == "CONFIGURATION_REQUIRED":
        reasons.append("The model is not enabled in HF_HOSTED_ALLOWED_MODELS on this server.")
    elif state == "HOSTED_READY":
        reasons.append("Hosted inference is not enabled on this server.")
    elif state == "CONFIGURED_UNVERIFIED":
        reasons.append("The model is configured, but model metadata verification is incomplete.")
    elif state == "UNAVAILABLE":
        if executable is not None and executable.get("unavailable_reason"):
            reasons.append(str(executable["unavailable_reason"]))
        else:
            reasons.append("No execution path supports this repository.")
    elif state == "INFERENCE_VERIFIED":
        reasons.append("An explicit operator inference check succeeded.")

    return {
        "state": state,
        "label": STATUS_LABELS.get(state, state),
        "reasons": reasons,
        "readiness": readiness(model, executable, inference),
        "timestamps": {
            "provider_mapping_checked_at": checked_at,
            "provider_connectivity_checked_at": provider_checked_at,
            "model_verified_at": (
                checked_at
                if executable is not None
                and executable.get("verification_status") == "verified"
                else None
            ),
            "inference_verified_at": success.get("checked_at") if success else None,
        },
        "last_inference_attempt": inference,
    }
