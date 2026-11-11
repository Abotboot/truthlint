"""Developer onboarding audit: could a newcomer follow the documented setup?"""

from __future__ import annotations

import re

from .context import RepoContext
from .models import (
    Category,
    Confidence,
    Finding,
    Location,
    OnboardingReport,
    OnboardingStep,
    Severity,
)
from .parsers.markdown import MarkdownDoc
from .rules.base import RuleInfo, ev, finding, register
from .rules.commands import StepRecord
from .scoring import grade_for

TL901 = register(
    RuleInfo(
        "TL901",
        "No setup instructions",
        Category.ONBOARDING,
        Severity.MEDIUM,
        "The README (and CONTRIBUTING/docs) contain no runnable setup or installation commands.",
        "Contributors must reverse-engineer how to install, run and test the project.",
    )
)
TL902 = register(
    RuleInfo(
        "TL902",
        "Required tool is never mentioned in the docs",
        Category.ONBOARDING,
        Severity.LOW,
        "The repository needs a runtime or package manager (from its manifests/lockfiles) that the setup docs never mention.",
        "Newcomers discover prerequisites through failures instead of a checklist.",
    )
)
TL903 = register(
    RuleInfo(
        "TL903",
        "Docs never explain environment configuration",
        Category.ONBOARDING,
        Severity.LOW,
        "The code needs environment variables and an example file exists, but the setup docs never mention it.",
        "The app starts misconfigured or crashes on the first run.",
    )
)

SETUP_HEADING = re.compile(
    r"(install|setup|set up|getting started|get started|quick ?start|development|developing|contribut|running|run locally|local|build|usage|prerequisite|requirement|test)",
    re.I,
)
SETUP_FILE = re.compile(
    r"(readme|contributing|install|setup|getting|develop|quickstart|hacking)", re.I
)


def _setup_docs(ctx: RepoContext) -> list[MarkdownDoc]:
    return [
        d
        for d in ctx.docs
        if SETUP_FILE.search(d.path.rsplit("/", 1)[-1]) and d.path.count("/") <= 1
    ]


def _in_setup_section(doc: MarkdownDoc, line: int) -> bool:
    return any(SETUP_HEADING.search(h) for h in doc.section_path(line))


def _required_tools(ctx: RepoContext) -> dict[str, tuple[str, int | None, list[str]]]:
    """tool -> (evidence path, line, accepted spellings)."""
    req: dict[str, tuple[str, int | None, list[str]]] = {}
    if ctx.python.manifests:
        src = ctx.python.manifests[0]
        req["Python"] = (src, None, ["python", "python3", "pip", "uv", "poetry", "pipx", "conda"])
        if ctx.python.uses_poetry and not any("requirements" in m for m in ctx.python.manifests):
            req["Poetry"] = (src, None, ["poetry"])
        if ctx.by_basename("uv.lock") and not any(
            "requirements" in m for m in ctx.python.manifests
        ):
            req["uv"] = (ctx.by_basename("uv.lock")[0], None, ["uv "])
        if ctx.by_basename("Pipfile"):
            req["Pipenv"] = (ctx.by_basename("Pipfile")[0], None, ["pipenv"])
    if ctx.node.packages:
        root = ctx.node.root_package or ctx.node.packages[0]
        req["Node.js"] = (root.path, None, ["node", "npm", "yarn", "pnpm", "bun", "nvm"])
        for mgr, locks in ctx.node.lockfiles.items():
            if mgr != "npm" and any(lk.count("/") == 0 for lk in locks):
                req[mgr] = (locks[0], None, [mgr])
    return req


def audit_onboarding(
    ctx: RepoContext, steps: list[StepRecord]
) -> tuple[OnboardingReport, list[Finding]]:
    findings: list[Finding] = []
    docs = _setup_docs(ctx)
    doc_by_path = {d.path: d for d in docs}
    relevant = []
    for s in steps:
        doc = doc_by_path.get(s.path)
        if doc is None:
            continue
        if _in_setup_section(doc, s.line) or not any(
            SETUP_HEADING.search(h.text) for h in doc.headings
        ):
            relevant.append(s)
    # Fall back to every README command if no setup section exists
    if not relevant:
        relevant = [s for s in steps if s.path in doc_by_path]

    report_steps = [
        OnboardingStep(
            location=Location(path=s.path, line=s.line),
            command=s.raw,
            status=s.verdict.status,
            reason=s.verdict.reason,
            finding_id=s.finding_id,
        )
        for s in relevant
    ]
    deductions: list[str] = []
    score = 100.0

    is_project = bool(ctx.python.manifests or ctx.node.packages or ctx.makefiles or ctx.dockerfiles)
    if not relevant and is_project:
        score -= 40
        deductions.append("-40: no runnable setup commands found in README/CONTRIBUTING/docs")
        target = ctx.readme.path if ctx.readme else (docs[0].path if docs else None)
        evidence_path = target or (
            ctx.python.manifests[0]
            if ctx.python.manifests
            else ctx.node.packages[0].path
            if ctx.node.packages
            else ctx.files[0]
        )
        findings.append(
            finding(
                TL901,
                fingerprint="none",
                message=(
                    "`" + target + "` contains no setup commands"
                    if target
                    else "The repository has no README"
                )
                + "; nothing tells a newcomer how to install, run or test the project.",
                evidence=[ev(ctx, evidence_path, None, "no install/setup code blocks found")],
                fix="Add a 'Getting started' section with copy-pasteable install, run and test commands.",
            )
        )

    broken = [s for s in report_steps if s.status == "broken"]
    if broken:
        penalty = min(60, 15 * len(broken))
        score -= penalty
        deductions.append(f"-{penalty}: {len(broken)} documented step(s) fail static verification")

    text_blob = "\n".join("\n".join(d.lines) for d in docs).lower()
    required = _required_tools(ctx)
    documented: list[str] = []
    for tool, (path, line, spellings) in required.items():
        if any(
            sp.strip()
            and re.search(r"(?<![\w-])" + re.escape(sp.strip()) + r"(?![\w-])", text_blob)
            for sp in spellings
        ):
            documented.append(tool)
            continue
        if not docs:
            continue
        score -= 8
        deductions.append(f"-8: required tool {tool} is never mentioned")
        findings.append(
            finding(
                TL902,
                fingerprint=tool,
                message=f"The project needs {tool} (see `{path}`), but the setup docs never mention it.",
                evidence=[
                    ev(ctx, path, line, f"implies {tool} is required"),
                    ev(ctx, docs[0].path, None, f"never mentions {tool}"),
                ],
                confidence=Confidence.HIGH,
                fix=f"List {tool} (and the required version) under a Prerequisites heading.",
            )
        )

    needs_env = [r for r in ctx.env_refs if (r.required or not r.has_default)]
    if docs and ctx.env_examples and needs_env:
        ex = ctx.env_examples[0]
        name = ex.path.rsplit("/", 1)[-1].lower()
        if (
            name not in text_blob
            and ".env" not in text_blob
            and "environment variable" not in text_blob
        ):
            score -= 5
            deductions.append("-5: setup docs never mention environment configuration")
            findings.append(
                finding(
                    TL903,
                    fingerprint=ex.path,
                    message=f"The code reads environment variables and `{ex.path}` exists, but the setup docs never tell people to create a .env from it.",
                    evidence=[
                        ev(ctx, ex.path, None, "example environment file"),
                        ev(ctx, needs_env[0].path, needs_env[0].line, f"reads {needs_env[0].name}"),
                    ],
                    fix=f"Add a step such as `cp {ex.path} .env` and explain the important variables.",
                )
            )

    score_i = max(0, min(100, round(score)))
    return (
        OnboardingReport(
            score=score_i,
            grade=grade_for(score_i),
            setup_docs=[d.path for d in docs],
            steps=report_steps,
            prerequisites_required=sorted(required),
            prerequisites_documented=sorted(documented),
            deductions=deductions,
        ),
        findings,
    )
