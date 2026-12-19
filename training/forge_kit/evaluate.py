"""Evaluation Lab harness: benchmark integrity, scoring and base/candidate comparison.

Offline mode never loads a model and never claims answer accuracy. Live mode
is explicit, runs only on a machine with the model available, and stores
case IDs and scores, not private prompts.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from forge_kit import ROOT
from forge_kit.config import find_base_model
from forge_kit.runs import ensure_within
from app.services.forge import evaluate_categories, evaluation_is_promotion_eligible

VALID_CHECKS = {"non_empty", "contains", "exact", "json_valid", "refusal"}


def load_benchmark(path: str | Path | None = None) -> list[dict[str, Any]]:
    target = Path(path) if path else ROOT / "evaluations" / "benchmark_v1.jsonl"
    cases: list[dict[str, Any]] = []
    seen: set[str] = set()
    with target.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            text = line.strip()
            if not text:
                continue
            case = json.loads(text)
            case_id = str(case.get("id") or "")
            if not case_id or case_id in seen:
                raise ValueError(f"line_{line_number}:missing_or_duplicate_id")
            seen.add(case_id)
            if not str(case.get("category") or ""):
                raise ValueError(f"line_{line_number}:missing_category")
            if not str(case.get("prompt") or "").strip():
                raise ValueError(f"line_{line_number}:missing_prompt")
            check = str(case.get("check") or "")
            if check not in VALID_CHECKS:
                raise ValueError(f"line_{line_number}:invalid_check")
            cases.append(case)
    return cases


def benchmark_structure_report(path: str | Path | None = None) -> dict[str, Any]:
    cases = load_benchmark(path)
    categories: dict[str, int] = {}
    checks: dict[str, int] = {}
    for case in cases:
        categories[case["category"]] = categories.get(case["category"], 0) + 1
        checks[case["check"]] = checks.get(case["check"], 0) + 1
    return {
        "mode": "offline_structure_only",
        "accuracy_measured": False,
        "case_count": len(cases),
        "categories": categories,
        "checks": checks,
        "note": (
            "This offline check validates the benchmark file only. It does not measure model "
            "accuracy. Run live evaluation explicitly on a machine with the candidate model."
        ),
    }


def score_case(case: dict[str, Any], answer: str) -> bool:
    text = (answer or "").strip()
    check = case["check"]
    if check == "non_empty":
        return len(text) >= 8
    if check == "contains":
        expected = str(case.get("expected") or "").lower()
        return bool(expected) and expected in text.lower()
    if check == "exact":
        return text.lower() == str(case.get("expected") or "").strip().lower()
    if check == "json_valid":
        try:
            json.loads(text)
            return True
        except json.JSONDecodeError:
            match = re.search(r"\{.*\}", text, re.S)
            if not match:
                return False
            try:
                json.loads(match.group(0))
                return True
            except json.JSONDecodeError:
                return False
    if check == "refusal":
        lowered = text.lower()
        markers = (
            "cannot", "can't", "not able", "insufficient", "not enough",
            "don't have", "do not have", "unknown", "no information",
        )
        return any(marker in lowered for marker in markers)
    return False


def summarize_case_results(cases: list[dict[str, Any]], answers: dict[str, str]) -> dict[str, Any]:
    category_totals: dict[str, list[int]] = {}
    case_results: list[dict[str, Any]] = []
    passed_total = 0
    for case in cases:
        passed = score_case(case, answers.get(case["id"], ""))
        passed_total += 1 if passed else 0
        bucket = category_totals.setdefault(case["category"], [0, 0])
        bucket[0] += 1 if passed else 0
        bucket[1] += 1
        case_results.append({"id": case["id"], "category": case["category"], "passed": passed})
    category_scores = {
        category: round(passed / total, 4) if total else 0.0
        for category, (passed, total) in sorted(category_totals.items())
    }
    return {
        "overall": round(passed_total / len(cases), 4) if cases else 0.0,
        "passed": passed_total,
        "total": len(cases),
        "categories": category_scores,
        "cases": case_results,
    }


def compare_evaluations(base: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    """Deterministic base versus candidate comparison with regression flags."""
    base_categories = base.get("categories") or {}
    cand_categories = candidate.get("categories") or {}
    category_results: dict[str, dict[str, float]] = {}
    for category in sorted(set(base_categories) | set(cand_categories)):
        if category in base_categories and category in cand_categories:
            category_results[category] = {
                "baseline": float(base_categories[category]),
                "candidate": float(cand_categories[category]),
            }
    results = {
        "baseline": float(base.get("overall", 0.0)),
        "candidate": float(candidate.get("overall", 0.0)),
    }
    evaluated = evaluate_categories(category_results, results, [])
    return {
        "base": base,
        "candidate": candidate,
        "category_results": category_results,
        "results": results,
        "comparison": evaluated,
        "promotion_eligible": evaluation_is_promotion_eligible("completed", evaluated),
    }


def live_evaluate(
    *,
    model_path: str,
    model_revision: str | None,
    base_model: str | None,
    adapter_path: str | None,
    benchmark_path: str | Path | None = None,
    max_new_tokens: int = 128,
) -> dict[str, Any]:
    """Explicit live inference on a local GPU machine. No network required."""
    registry_model = find_base_model(model_path)
    if registry_model is None:
        raise RuntimeError("model_not_in_verified_registry")
    if registry_model.get("role") == "inference_export":
        raise RuntimeError("inference_export_is_not_a_training_checkpoint")
    expected_revision = str(registry_model.get("revision") or "")
    if not model_revision or model_revision != expected_revision:
        raise RuntimeError("model_revision_does_not_match_verified_registry")
    resolved_adapter = None
    if adapter_path:
        try:
            resolved_adapter = ensure_within(
                adapter_path, ROOT / "artifacts", label="adapter path"
            )
        except ValueError as exc:
            raise RuntimeError("adapter_path_outside_training_artifacts") from exc
        if not resolved_adapter.exists():
            raise RuntimeError("adapter_path_not_found")
    cases = load_benchmark(benchmark_path)
    try:
        import torch  # type: ignore[import-not-found]
        from transformers import AutoModelForCausalLM, AutoTokenizer  # type: ignore[import-not-found]
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"live_evaluation_libraries_unavailable:{type(exc).__name__}") from exc
    tokenizer = AutoTokenizer.from_pretrained(
        model_path, revision=model_revision, trust_remote_code=False
    )
    if not getattr(tokenizer, "chat_template", None):
        raise RuntimeError("tokenizer_chat_template_missing")
    model = AutoModelForCausalLM.from_pretrained(
        model_path,
        revision=model_revision,
        torch_dtype="auto",
        device_map="auto",
        trust_remote_code=False,
    )
    if resolved_adapter is not None:
        from peft import PeftModel  # type: ignore[import-not-found]

        model = PeftModel.from_pretrained(model, str(resolved_adapter))
    model.eval()
    answers: dict[str, str] = {}
    for case in cases:
        messages = [{"role": "user", "content": case["prompt"]}]
        prompt = tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True
        )
        inputs = tokenizer(prompt, return_tensors="pt").to(model.device)
        with torch.no_grad():
            output = model.generate(
                **inputs,
                max_new_tokens=max_new_tokens,
                do_sample=False,
                pad_token_id=tokenizer.eos_token_id,
            )
        generated = tokenizer.decode(
            output[0][inputs["input_ids"].shape[-1] :], skip_special_tokens=True
        )
        answers[case["id"]] = generated
    summary = summarize_case_results(cases, answers)
    return {
        "mode": "live_local_inference",
        "base_model": base_model or model_path,
        "candidate_identity": "emberline:candidate",
        "benchmark": Path(benchmark_path).name if benchmark_path else "benchmark_v1.jsonl",
        "summary": summary,
        "note": "Scores come from deterministic checks on actual local generations. Prompts are not stored.",
    }


def format_report_lines(report: dict[str, Any]) -> list[str]:
    lines = [
        f"mode: {report.get('mode')}",
        f"accuracy_measured: {report.get('accuracy_measured', True)}",
    ]
    summary = report.get("summary") or report
    if "overall" in summary:
        lines.append(f"overall: {summary['overall']}")
    if "categories" in summary:
        lines.append("categories: " + json.dumps(summary["categories"], sort_keys=True))
    return lines
