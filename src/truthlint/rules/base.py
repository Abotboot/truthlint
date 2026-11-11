"""Rule framework: metadata, registry and a finding builder that enforces evidence."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from ..context import RepoContext
from ..models import (
    Category,
    Confidence,
    Evidence,
    Finding,
    FixSuggestion,
    Location,
    Severity,
    TextEdit,
)
from ..parsers.lines import excerpt


@dataclass(frozen=True)
class RuleInfo:
    id: str
    title: str
    category: Category
    default_severity: Severity
    description: str
    rationale: str
    deep_only: bool = False


RULES: dict[str, RuleInfo] = {}


def register(info: RuleInfo) -> RuleInfo:
    RULES[info.id] = info
    return info


def ev(ctx: RepoContext, path: str, line: int | None, claim: str) -> Evidence:
    """Evidence with an excerpt pulled from the actual file content."""
    return Evidence(
        location=Location(path=path, line=line), claim=claim, excerpt=excerpt(ctx.read(path), line)
    )


def finding(
    rule: RuleInfo,
    *,
    fingerprint: str,
    message: str,
    evidence: list[Evidence],
    fix: str,
    fix_details: str | None = None,
    edits: Iterable[TextEdit] = (),
    severity: Severity | None = None,
    confidence: Confidence = Confidence.HIGH,
    category: Category | None = None,
    title: str | None = None,
    verification: str = "Static analysis of the files cited as evidence; nothing was executed.",
) -> Finding:
    if not evidence:
        raise ValueError(f"{rule.id}: a finding must cite evidence")
    return Finding(
        id=Finding.make_id(rule.id, fingerprint),
        rule_id=rule.id,
        title=title or rule.title,
        message=message,
        category=category or rule.category,
        severity=severity or rule.default_severity,
        confidence=confidence,
        evidence=evidence,
        verification=verification,
        fix=FixSuggestion(summary=fix, details=fix_details, edits=list(edits)),
    )


class Check:
    """A unit of analysis. ``rules`` lists every RuleInfo it may emit."""

    rules: tuple[RuleInfo, ...] = ()

    def run(self, ctx: RepoContext) -> Iterator[Finding]:  # pragma: no cover - interface
        raise NotImplementedError
