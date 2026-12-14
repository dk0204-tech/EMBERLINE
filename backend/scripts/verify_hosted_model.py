"""Explicit, opt-in hosted inference verification.

This script is never imported by the application and never runs during startup,
model discovery, model listing, tests or CI. It makes exactly one non-streaming
request to a hosted model that is already allowlisted on the server. It does not
retry. Output records contain no prompt, response text, token or headers.

Usage (from ``backend/``):

    python scripts/verify_hosted_model.py \
        --model meta-llama/Llama-3.1-8B-Instruct \
        --confirm-paid-request

Set ``HF_INFERENCE_VERIFICATION_FILE`` to a writable path so the result appears
in the Model Hub. A request may incur provider charges.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings
from app.core.errors import AppError, ProviderError
from app.providers.base import ChatTurn
from app.providers.huggingface import HuggingFaceProvider
from app.services.model_status import (
    append_verification,
    attempt_status_for_code,
    iso_now,
)

PROMPT = "Reply with the single word: verified"


def _attempt_status(code: str) -> str:
    return attempt_status_for_code(code)


async def verify(
    model_id: str,
    provider_hint: str | None,
    record_path: str,
) -> tuple[dict[str, object], int]:
    settings = get_settings()
    # Keep the paid request short. This process is isolated from the server.
    settings.hf_hosted_max_output_tokens = min(settings.hf_hosted_max_output_tokens, 16)
    if not settings.hf_hosted_configured:
        return (
            {
                "error": "Hosted inference is not configured. Set HF_TOKEN, "
                "HF_HOSTED_ENABLED=true and HF_HOSTED_ALLOWED_MODELS.",
                "status": "failed",
            },
            2,
        )
    provider = HuggingFaceProvider(settings)
    try:
        discovery = await provider.discover()
        hosted = next(
            (item for item in discovery.models if item.hf_model_id == model_id), None
        )
        if hosted is None:
            return (
                {
                    "error": "The model is not allowlisted or did not pass provider mapping validation.",
                    "status": "model_unavailable",
                    "details": discovery.errors,
                },
                2,
            )
        if provider_hint and hosted.provider != provider_hint:
            return (
                {
                    "error": "The requested provider does not match the pinned allowed provider.",
                    "status": "model_unavailable",
                },
                2,
            )

        started = time.monotonic()
        record: dict[str, object] = {
            "model_id": hosted.public_id,
            "repo_id": hosted.hf_model_id,
            "provider": hosted.provider,
            "provider_model_id": hosted.provider_model_id,
            "checked_at": iso_now(),
            "status": "failed",
            "response_status": None,
            "duration_ms": None,
            "error_code": None,
        }
        try:
            await provider.generate_response(
                [ChatTurn(role="user", content=PROMPT)],
                hosted.routing_model,
            )
        except ProviderError as exc:
            record.update(
                status=_attempt_status(exc.code),
                response_status=exc.status_code,
                error_code=exc.code,
            )
        except AppError as exc:
            record.update(
                status=_attempt_status(exc.code),
                response_status=exc.status_code,
                error_code=exc.code,
            )
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - do not leak upstream detail
            record.update(status="failed", error_code="unexpected_error")
        else:
            record.update(status="success", response_status=200)
        record["duration_ms"] = int((time.monotonic() - started) * 1000)

        recorded: str | None = None
        if record_path.strip():
            append_verification(record_path, record)
            recorded = record_path
        result = dict(record)
        result["recorded"] = recorded
        result["note"] = (
            "No prompt or response text was stored. A failed record never marks "
            "the model inference-verified."
        )
        return result, 0 if record["status"] == "success" else 1
    finally:
        await provider.aclose()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Make one explicitly approved hosted inference check."
    )
    parser.add_argument("--model", required=True, help="Allowlisted org/model id")
    parser.add_argument("--provider", default=None, help="Optional pinned provider id")
    parser.add_argument(
        "--record",
        default="",
        help="JSON record path (defaults to HF_INFERENCE_VERIFICATION_FILE)",
    )
    parser.add_argument(
        "--confirm-paid-request",
        action="store_true",
        help="Required acknowledgement that this request may incur charges",
    )
    args = parser.parse_args()
    if not args.confirm_paid_request:
        print(
            "Refusing to run: add --confirm-paid-request. This makes one paid "
            "provider request and never retries it.",
            file=sys.stderr,
        )
        return 2
    settings = get_settings()
    record_path = args.record or settings.hf_inference_verification_file
    print(
        "One inference request will be sent. It may incur provider charges.",
        file=sys.stderr,
    )
    result, code = asyncio.run(verify(args.model, args.provider, record_path))
    print(json.dumps(result, indent=2, sort_keys=True))
    if not record_path.strip():
        print(
            "No record path was set; set HF_INFERENCE_VERIFICATION_FILE or --record "
            "for the result to appear in the Model Hub.",
            file=sys.stderr,
        )
    return code


if __name__ == "__main__":
    raise SystemExit(main())
