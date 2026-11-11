from pathlib import Path

import pytest

from truthlint.fixes import EditConflict, apply_edit, apply_finding, build_patches
from truthlint.models import TextEdit


def test_replace_append_create():
    assert (
        apply_edit(
            "a\nPython 3.8+\n", TextEdit(path="x", kind="replace", line=2, old="3.8", new="3.10")
        )
        == "a\nPython 3.10+\n"
    )
    assert apply_edit("A=1\n", TextEdit(path="x", kind="append", new="B=")) == "A=1\nB=\n"
    assert (
        apply_edit("A=1\nB=\n", TextEdit(path="x", kind="append", new="B=")) == "A=1\nB=\n"
    )  # idempotent
    assert apply_edit(None, TextEdit(path="x", kind="create", new="X=")) == "X=\n"


def test_replace_relocates_when_lines_shift():
    text = "new line\nfoo\nPython 3.8+\n"
    assert "3.10" in apply_edit(
        text, TextEdit(path="x", kind="replace", line=2, old="Python 3.8+", new="Python 3.10+")
    )


def test_conflicts_are_refused_not_guessed():
    with pytest.raises(EditConflict):
        apply_edit(
            "nothing here\n", TextEdit(path="x", kind="replace", line=1, old="3.8", new="3.10")
        )
    with pytest.raises(EditConflict):
        apply_edit("x", TextEdit(path="x", kind="create", new="y"))


def test_delete_line_and_crlf_preserved():
    out = apply_edit(
        "a\r\nrequests\r\nb\r\n", TextEdit(path="r", kind="replace", line=2, old="requests", new="")
    )
    assert out == "a\r\nb\r\n"


def test_end_to_end_patch_and_apply(make_repo, run_scan):
    root = make_repo(
        {
            ".env.example": "A=\n",
            "app.py": "import os\nos.environ['A']\nos.environ['SECRET_TOKEN']\n",
        }
    )
    result = run_scan(root)
    fixable = [f for f in result.findings if f.fix.edits]
    patches, errors = build_patches(Path(result.root), fixable)
    assert not errors
    diff = "".join(p.diff for p in patches)
    assert "+SECRET_TOKEN=" in diff and diff.startswith("--- a/.env.example")
    # building a patch never touches the disk
    assert (root / ".env.example").read_text() == "A=\n"
    changed = apply_finding(Path(result.root), fixable[0])
    assert changed == [".env.example"]
    assert "SECRET_TOKEN=" in (root / ".env.example").read_text()
    assert "TL401" not in [f.rule_id for f in run_scan(root).findings]


def test_edits_cannot_escape_repository(tmp_path):
    from truthlint.models import (
        Category,
        Confidence,
        Evidence,
        Finding,
        FixSuggestion,
        Location,
        Severity,
    )

    f = Finding(
        id="X",
        rule_id="TL000",
        title="t",
        message="m",
        category=Category.BUILD,
        severity=Severity.LOW,
        confidence=Confidence.HIGH,
        evidence=[Evidence(location=Location(path="a"), claim="c")],
        verification="v",
        fix=FixSuggestion(
            summary="s", edits=[TextEdit(path="../outside.txt", kind="create", new="pwned")]
        ),
    )
    patches, errors = build_patches(tmp_path, [f])
    assert not patches and errors
    assert not (tmp_path.parent / "outside.txt").exists()
