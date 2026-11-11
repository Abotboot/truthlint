"""Machine-readable JSON report (stable schema, see ScanResult)."""

from __future__ import annotations

import json
from pathlib import Path

from ..fixes import finding_patches
from ..models import ScanResult

SCHEMA_VERSION = 1


def render_json(result: ScanResult, include_patches: bool = True) -> str:
    data = result.model_dump(mode="json")
    data["schema_version"] = SCHEMA_VERSION
    data["summary"] = {
        "truth_score": result.truth.score,
        "grade": result.truth.grade,
        "onboarding_score": result.onboarding.score,
        "findings": len(result.findings),
        "by_severity": {
            s: sum(1 for f in result.findings if f.severity.value == s)
            for s in ("critical", "high", "medium", "low", "info")
        },
        "auto_fixable": sum(1 for f in result.findings if f.fix.edits),
    }
    if include_patches:
        root = Path(result.root)
        for item, f in zip(data["findings"], result.findings, strict=True):
            if f.fix.edits:
                patches, errors = finding_patches(root, f)
                item["fix"]["patch"] = "".join(p.diff for p in patches) or None
                if errors:
                    item["fix"]["patch_errors"] = errors
    return json.dumps(data, indent=2, ensure_ascii=False)
