"""Evaluation comparison and model promotion gate for Model Forge."""

from __future__ import annotations

from typing import Any

from app.services.forge_datasets import model_card_sections_ok

REGRESSION_TOLERANCE = 0.05
CRITICAL_REGRESSION = 0.15


def evaluate_categories(
    category_results: dict[str, Any],
    results: dict[str, Any] | None = None,
    client_flags: list[str] | None = None,
) -> dict[str, Any]:
    """Compare base and candidate metrics. Higher is better for each metric."""
    flags: list[str] = list(client_flags or [])
    comparisons: dict[str, dict[str, float | None]] = {}
    for category, value in (category_results or {}).items():
        if not isinstance(value, dict):
            continue
        baseline = value.get("baseline")
        candidate = value.get("candidate")
        if not isinstance(baseline, (int, float)) or not isinstance(candidate, (int, float)):
            continue
        delta = round(float(candidate) - float(baseline), 4)
        comparisons[str(category)] = {
            "baseline": float(baseline),
            "candidate": float(candidate),
            "delta": delta,
        }
        if delta <= -CRITICAL_REGRESSION:
            flag = f"critical:regression:{category}"
        elif delta <= -REGRESSION_TOLERANCE:
            flag = f"regression:{category}"
        elif delta >= REGRESSION_TOLERANCE:
            flag = f"improvement:{category}"
        else:
            continue
        if flag not in flags:
            flags.append(flag)

    overall = None
    if isinstance(results, dict):
        base = results.get("baseline")
        cand = results.get("candidate")
        if isinstance(base, (int, float)) and isinstance(cand, (int, float)):
            delta = round(float(cand) - float(base), 4)
            overall = {"baseline": float(base), "candidate": float(cand), "delta": delta}
            if delta <= -CRITICAL_REGRESSION:
                if "critical:regression:overall" not in flags:
                    flags.append("critical:regression:overall")
            elif delta <= -REGRESSION_TOLERANCE:
                if "regression:overall" not in flags:
                    flags.append("regression:overall")
            elif delta >= REGRESSION_TOLERANCE:
                if "improvement:overall" not in flags:
                    flags.append("improvement:overall")
    has_critical = any(flag.startswith("critical:") for flag in flags)
    return {
        "comparisons": comparisons,
        "overall": overall,
        "regression_flags": flags,
        "has_critical_regression": has_critical,
        "has_comparison": bool(comparisons) or overall is not None,
    }


def evaluation_is_promotion_eligible(status: str, evaluated: dict[str, Any]) -> bool:
    return status == "completed" and bool(evaluated["has_comparison"]) and not evaluated["has_critical_regression"]


def promotion_gate(artifact: Any, evaluation: Any | None) -> list[str]:
    """Return the list of unmet promotion criteria. Empty means eligible."""
    missing: list[str] = []
    # 1. Artifacts are valid.
    checksum = str(getattr(artifact, "checksum_sha256", "") or "")
    if (
        len(checksum) != 64
        or any(ch not in "0123456789abcdef" for ch in checksum)
        or not str(getattr(artifact, "artifact_uri", "") or "").strip()
        or getattr(artifact, "validation_state", "") != "validated"
        or getattr(artifact, "kind", "") not in {"adapter", "merged", "quantized", "onnx", "gguf"}
    ):
        missing.append("artifact_valid")
    # 2. Licence is verified.
    if not getattr(artifact, "license_verified", False) or not str(getattr(artifact, "license", "") or "").strip():
        missing.append("license_verified")
    # 3. Lineage is complete.
    lineage = getattr(artifact, "lineage", None) or {}
    required_lineage = ("base_model", "base_revision", "training_method", "run_id", "dataset_hash")
    if not isinstance(lineage, dict) or any(not str(lineage.get(key, "") or "").strip() for key in required_lineage):
        missing.append("lineage_complete")
    # 4. Evaluation is complete and eligible.
    if evaluation is None:
        missing.append("evaluation_complete")
    else:
        if getattr(evaluation, "status", "") != "completed":
            missing.append("evaluation_complete")
        if not bool(getattr(evaluation, "promotion_eligible", False)):
            missing.append("evaluation_eligible")
    # 5. No critical regressions.
    flags = list(getattr(evaluation, "regression_flags", None) or []) if evaluation is not None else []
    if any(str(flag).startswith("critical:") for flag in flags):
        missing.append("no_critical_regressions")
    # 6. Inference format compatible.
    if not bool(getattr(artifact, "runtime_compatible", False)) or getattr(artifact, "inference_format", "unknown") == "unknown":
        missing.append("inference_format_compatible")
    # 7. Complete model card.
    card_ok, _ = model_card_sections_ok(str(getattr(artifact, "model_card", "") or ""))
    if not card_ok:
        missing.append("model_card_complete")
    # 8. Human approval is checked by the route (confirm + approved_by).
    return missing
