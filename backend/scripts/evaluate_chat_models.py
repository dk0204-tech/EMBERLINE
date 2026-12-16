"""Manual chat-model evaluation command. Never run automatically or in CI.

Examples:
  python scripts/evaluate_chat_models.py --mode offline
  python scripts/evaluate_chat_models.py --mode mocked
  python scripts/evaluate_chat_models.py --mode live --confirm-live \
      --models dk_alpha,dk_beta --cases factual-001 --report evaluations/reports/live.json

LIVE MODE MAKES PROVIDER API REQUESTS THAT MAY INCUR CHARGES. It is disabled
unless --confirm-live is passed explicitly and only runs for providers whose
API keys are configured in this process. It never stores API secrets or input
prompts. dk_delta is browser-local and is reported as unavailable to this CLI.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

# Allow running from the backend directory: python scripts/evaluate_chat_models.py
BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.errors import AppError  # noqa: E402
from app.services.chat_evaluation import (  # noqa: E402
    DATASET_VERSION,
    load_cases,
    run_live_evaluation,
    run_mocked_evaluation,
    run_offline_evaluation,
    write_report,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Emberline chat evaluation harness (manual; never CI/automatic)."
    )
    parser.add_argument("--mode", choices=["offline", "mocked", "live"], default="offline")
    parser.add_argument("--dataset", type=Path, default=None, help="Path to JSONL dataset")
    parser.add_argument(
        "--models",
        default="",
        help="Comma-separated curated identities for live mode (default: all).",
    )
    parser.add_argument(
        "--cases",
        default="",
        help="Comma-separated case ids for live mode (default: all cases).",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=None,
        help="Optional JSON report output path.",
    )
    parser.add_argument(
        "--confirm-live",
        action="store_true",
        help="Required for live mode. Confirms provider calls may incur charges.",
    )
    parser.add_argument("--mode-settings", dest="response_mode", default="balanced")
    parser.add_argument("--length", dest="response_length", default="standard")
    return parser.parse_args()


async def main_async() -> int:
    args = parse_args()
    cases = load_cases(args.dataset) if args.dataset else load_cases()
    print(f"Emberline chat evaluation · dataset {DATASET_VERSION} · {len(cases)} cases")
    if args.mode == "live":
        print(
            "WARNING: LIVE MODE makes real provider API requests. They may incur charges. "
            "Do not run this in CI. Only configured providers are used.",
            file=sys.stderr,
        )
        if not args.confirm_live:
            print(
                "Live mode was not started. Re-run with --confirm-live after reviewing the selection.",
                file=sys.stderr,
            )
            return 2
        models = [item.strip() for item in args.models.split(",") if item.strip()] or None
        case_ids = [item.strip() for item in args.cases.split(",") if item.strip()] or None
        try:
            report = await run_live_evaluation(
                models=models,
                case_ids=case_ids,
                cases=cases,
                confirm_live=True,
                mode=args.response_mode,
                length=args.response_length,
            )
        except AppError as exc:
            print(f"Evaluation refused ({exc.code}): {exc.message}", file=sys.stderr)
            return 1
    elif args.mode == "mocked":
        print("Mocked mode checks payload/stream parsing only. It does not measure model accuracy.")
        report = await run_mocked_evaluation()
    else:
        print("Offline mode validates payload, context and routing construction only.")
        report = run_offline_evaluation(cases=cases)
    saved = write_report(report, args.report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if saved:
        print(f"Report saved to {saved}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main_async()))
