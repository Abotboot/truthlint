import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from conftest import EXAMPLES
from truthlint.cli import app
from truthlint.engine import scan
from truthlint.render.sarif import render_sarif

runner = CliRunner()
SCHEMA = Path(__file__).parent / "data" / "sarif-schema-2.1.0.json"

REPO = {
    "Makefile": "test:\n\tpytest\n",
    ".env.example": "A=\n",
    "app.py": "import os\nos.environ['A']\nos.environ['B']\n",
    "README.md": "# Demo\n\n## Setup\n\n```bash\nmake test\nmake lint\n```\n",
    "docs/my guide.md": "See [setup](missing.md).\n",
}


def _sarif(root: Path, *, deep: bool = False) -> dict:
    return json.loads(render_sarif(scan(root, deep=deep)))


@pytest.mark.parametrize(
    "example", ["drifting-python-api", "drifting-node-service", "healthy-library"]
)
def test_sarif_validates_against_official_schema(example):
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    doc = _sarif(EXAMPLES / example, deep=True)
    jsonschema.Draft4Validator(schema).validate(doc)
    assert doc["version"] == "2.1.0"


def test_every_finding_becomes_a_result_with_both_sides(make_repo):
    root = make_repo(REPO)
    result = scan(root)
    run = json.loads(render_sarif(result))["runs"][0]
    assert len(run["results"]) == len(result.findings) > 0

    rules = run["tool"]["driver"]["rules"]
    for res, f in zip(run["results"], result.findings, strict=True):
        assert res["ruleId"] == f.rule_id
        assert rules[res["ruleIndex"]]["id"] == f.rule_id
        assert res["partialFingerprints"]["truthlintFindingId/v1"] == f.id
        # primary location + one related location per extra piece of evidence
        assert len(res.get("relatedLocations", [])) == len(f.evidence) - 1
        assert f.fix.summary in res["message"]["text"]

    env = next(r for r in run["results"] if r["ruleId"] == "TL401")
    loc = env["locations"][0]["physicalLocation"]
    assert loc["artifactLocation"] == {"uri": "app.py", "uriBaseId": "%SRCROOT%"}
    assert loc["region"] == {"startLine": 3}


def test_severity_maps_to_sarif_levels(make_repo):
    root = make_repo(REPO)
    result = scan(root)
    levels = {
        "critical": "error",
        "high": "error",
        "medium": "warning",
        "low": "note",
        "info": "note",
    }
    run = json.loads(render_sarif(result))["runs"][0]
    for res, f in zip(run["results"], result.findings, strict=True):
        assert res["level"] == levels[f.severity.value]


def test_paths_are_relative_and_uri_encoded(make_repo):
    root = make_repo(REPO)
    text = render_sarif(scan(root, deep=True))  # --deep reads nested docs
    # the local absolute path of the scan never leaks into the report
    assert str(root) not in text and root.as_posix() not in text
    uris = {
        loc["physicalLocation"]["artifactLocation"]["uri"]
        for r in json.loads(text)["runs"][0]["results"]
        for loc in r["locations"] + r.get("relatedLocations", [])
    }
    assert all(not u.startswith("/") and " " not in u for u in uris)
    assert "docs/my%20guide.md" in uris


def test_healthy_repo_has_no_results_but_describes_rules():
    run = _sarif(EXAMPLES / "healthy-library")["runs"][0]
    assert run["results"] == []
    assert len(run["tool"]["driver"]["rules"]) > 0
    assert run["properties"]["truthScore"] == 100


def test_cli_scan_and_report_emit_sarif(make_repo, tmp_path):
    root = make_repo(REPO)
    res = runner.invoke(app, ["scan", str(root), "--format", "sarif"])
    assert res.exit_code == 0, res.output
    assert json.loads(res.stdout)["version"] == "2.1.0"

    out = tmp_path / "truthlint.sarif"
    res = runner.invoke(app, ["report", str(root), "-f", "sarif", "-o", str(out)])
    assert res.exit_code == 0, res.output
    assert json.loads(out.read_text(encoding="utf-8"))["runs"][0]["results"]
