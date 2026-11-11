from __future__ import annotations

import textwrap
from collections.abc import Callable
from pathlib import Path

import pytest

from truthlint.engine import scan
from truthlint.models import ScanResult

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"

RepoFactory = Callable[[dict[str, str]], Path]


@pytest.fixture
def make_repo(tmp_path: Path) -> RepoFactory:
    """Create a repository from {relative_path: content} (content is dedented)."""

    def _make(files: dict[str, str]) -> Path:
        root = tmp_path / "repo"
        root.mkdir(exist_ok=True)
        for rel, content in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(textwrap.dedent(content).lstrip("\n"), encoding="utf-8")
        return root

    return _make


def rule_ids(result: ScanResult) -> list[str]:
    return [f.rule_id for f in result.findings]


def findings_for(result: ScanResult, rule_id: str):
    return [f for f in result.findings if f.rule_id == rule_id]


@pytest.fixture
def run_scan() -> Callable[..., ScanResult]:
    def _run(root: Path, deep: bool = True, **kw) -> ScanResult:
        return scan(root, deep=deep, **kw)

    return _run
