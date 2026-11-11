"""Explainable Repository Truth Score (0-100).

Each finding deducts ``severity weight x confidence multiplier``. Repeated
findings of the same rule have diminishing weight (each one counts half as
much as the previous) and every rule is capped, so one noisy category can't
dominate. Points map to a score with ``100 * exp(-points / 90)``. The full deduction list is part of the report.
"""

from __future__ import annotations

import math
from collections import defaultdict

from .models import Confidence, Deduction, Finding, Severity, TruthScore

SEVERITY_WEIGHT = {
    Severity.CRITICAL: 20.0,
    Severity.HIGH: 10.0,
    Severity.MEDIUM: 5.0,
    Severity.LOW: 1.5,
    Severity.INFO: 0.0,
}
CONFIDENCE_MULT = {Confidence.HIGH: 1.0, Confidence.MEDIUM: 0.7, Confidence.LOW: 0.4}
RULE_CAP = 25.0
# score = 100 * e^(-points / SCORE_SCALE): small issues cost ~1 point each,
# and badly drifted repositories still get a meaningful (non-zero) number.
SCORE_SCALE = 90.0


def grade_for(score: int) -> str:
    if score >= 90:
        return "A"
    if score >= 80:
        return "B"
    if score >= 70:
        return "C"
    if score >= 60:
        return "D"
    return "F"


def compute_truth_score(findings: list[Finding]) -> TruthScore:
    by_rule: dict[str, list[Finding]] = defaultdict(list)
    for f in findings:
        by_rule[f.rule_id].append(f)
    deductions: list[Deduction] = []
    by_category: dict[str, float] = defaultdict(float)
    total = 0.0
    for rule_id, items in sorted(by_rule.items()):
        items.sort(key=lambda f: (-f.severity.rank, f.confidence != Confidence.HIGH))
        rule_total = 0.0
        for i, f in enumerate(items):
            base = SEVERITY_WEIGHT[f.severity] * CONFIDENCE_MULT[f.confidence]
            pts = base * (0.5**i)
            if rule_total + pts > RULE_CAP:
                pts = max(0.0, RULE_CAP - rule_total)
            if pts <= 0:
                continue
            rule_total += pts
            by_category[f.category.value] += pts
            reason = f"{f.severity.value} x {f.confidence.value} confidence"
            if i:
                reason += f" (repeat #{i + 1} of {rule_id}, weight x{0.5**i:g})"
            deductions.append(
                Deduction(finding_id=f.id, rule_id=rule_id, points=round(pts, 2), reason=reason)
            )
        total += rule_total
    score = max(0, min(100, round(100 * math.exp(-total / SCORE_SCALE))))
    if not findings:
        explanation = "No contradictions were found by the checks that ran."
    else:
        top = sorted(by_category.items(), key=lambda kv: -kv[1])[:3]
        explanation = (
            f"{len(findings)} finding(s) add up to {round(total, 1)} penalty points. "
            f"Largest impact: {', '.join(f'{k} (-{v:.1f})' for k, v in top)}."
        )
    return TruthScore(
        score=score,
        grade=grade_for(score),
        deductions=sorted(deductions, key=lambda d: -d.points),
        by_category={k: round(v, 2) for k, v in by_category.items()},
        explanation=explanation,
    )
