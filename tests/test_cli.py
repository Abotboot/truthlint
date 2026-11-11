import json

from typer.testing import CliRunner

from truthlint.cli import app

runner = CliRunner()

REPO = {
    "Makefile": "test:\n\tpytest\n",
    ".env.example": "A=\n",
    "app.py": "import os\nos.environ['A']\nos.environ['B']\n",
    "README.md": "# Demo\n\n## Setup\n\n```bash\nmake test\nmake lint\n```\n",
}


def test_scan_terminal(make_repo):
    root = make_repo(REPO)
    res = runner.invoke(app, ["scan", str(root)])
    assert res.exit_code == 0, res.output
    assert "Truth Score" in res.output and "TL202" in res.output


def test_scan_json_is_valid_and_complete(make_repo):
    root = make_repo(REPO)
    res = runner.invoke(app, ["scan", str(root), "--format", "json"])
    data = json.loads(res.stdout)
    assert data["schema_version"] == 1
    assert {f["rule_id"] for f in data["findings"]} >= {"TL202", "TL401"}
    f = next(f for f in data["findings"] if f["rule_id"] == "TL401")
    assert f["evidence"][0]["location"]["line"] == 3
    assert "+B=" in f["fix"]["patch"]


def test_report_markdown_to_file(make_repo, tmp_path):
    root = make_repo(REPO)
    out = tmp_path / "report.md"
    res = runner.invoke(app, ["report", str(root), "--format", "markdown", "-o", str(out)])
    assert res.exit_code == 0
    text = out.read_text(encoding="utf-8")
    assert "# truthlint Repository Consistency Report" in text and "```diff" in text


def test_fail_gates(make_repo):
    root = make_repo(REPO)
    assert runner.invoke(app, ["scan", str(root), "--fail-under", "100"]).exit_code == 1
    assert runner.invoke(app, ["scan", str(root), "--fail-on", "high"]).exit_code == 1
    assert runner.invoke(app, ["scan", str(root), "--fail-on", "critical"]).exit_code == 0


def test_explain_rule_and_finding(make_repo):
    root = make_repo(REPO)
    res = runner.invoke(app, ["explain", "TL202"])
    assert res.exit_code == 0 and "make target" in res.output
    data = json.loads(runner.invoke(app, ["scan", str(root), "-f", "json"]).stdout)
    fid = next(f["id"] for f in data["findings"] if f["rule_id"] == "TL202")
    res = runner.invoke(app, ["explain", fid[:9], str(root)])
    assert res.exit_code == 0 and "Evidence" in res.output and "make lint" in res.output
    assert runner.invoke(app, ["explain", "TL999-FFFFFF", str(root)]).exit_code == 2


def test_fix_is_dry_run_by_default_and_exports_patch(make_repo, tmp_path):
    root = make_repo(REPO)
    before = (root / ".env.example").read_text()
    res = runner.invoke(app, ["fix", str(root)])
    assert res.exit_code == 0 and "dry run" in res.output
    assert (root / ".env.example").read_text() == before
    patch = tmp_path / "fixes.patch"
    res = runner.invoke(app, ["fix", str(root), "-o", str(patch)])
    assert res.exit_code == 0 and "+B=" in patch.read_text()
    assert (root / ".env.example").read_text() == before


def test_interactive_fix_requires_consent(make_repo, monkeypatch):
    import truthlint.cli as cli

    root = make_repo(REPO)
    before = (root / ".env.example").read_text()
    # without a terminal, --interactive refuses instead of guessing consent
    assert runner.invoke(app, ["fix", str(root), "--interactive"]).exit_code == 2
    monkeypatch.setattr(cli, "_stdin_is_tty", lambda: True)
    res = runner.invoke(app, ["fix", str(root), "--interactive"], input="n\n")
    assert res.exit_code == 0 and "0 applied" in res.output
    assert (root / ".env.example").read_text() == before
    res = runner.invoke(app, ["fix", str(root), "--interactive"], input="y\n")
    assert "1 applied" in res.output
    assert (root / ".env.example").read_text() == before + "B=\n"


def test_rules_and_inspect(make_repo):
    assert "TL601" in runner.invoke(app, ["rules"]).output
    root = make_repo(REPO)
    res = runner.invoke(app, ["inspect", str(root)])
    assert res.exit_code == 0 and "Python" in res.output


def test_bad_path():
    assert runner.invoke(app, ["scan", "/definitely/not/here"]).exit_code == 2
