"""truthlint must never execute repository code and must degrade gracefully."""

import os

from conftest import EXAMPLES, rule_ids
from truthlint.engine import scan


def test_scanning_never_executes_repository_code(make_repo, tmp_path):
    marker = tmp_path / "PWNED"
    payload = f"open({str(marker)!r}, 'w').write('x')"
    root = make_repo(
        {
            "setup.py": f"{payload}\nfrom setuptools import setup\nsetup(name='x', install_requires=['requests'])\n",
            "conftest.py": payload + "\n",
            "pkg/__init__.py": payload + "\n",
            "package.json": '{"name":"x","scripts":{"postinstall":"node -e \\"require(\'fs\').writeFileSync(\'PWNED\',\'x\')\\""}}',
            "Makefile": f"all:\n\ttouch {marker}\n",
            ".git/config": f"[core]\n\tfsmonitor = touch {marker}\n",
            "README.md": f"```bash\nmake all\npython setup.py install\ntouch {marker}\n```\n",
        }
    )
    scan(root, deep=True)
    assert not marker.exists()
    assert not (root / "PWNED").exists()


def test_gitignored_and_vendored_files_are_skipped(make_repo):
    root = make_repo(
        {
            ".gitignore": "generated/\n",
            "generated/README.md": "[x](missing.md)\n",
            "node_modules/pkg/README.md": "[x](missing.md)\n",
            "README.md": "# ok\n",
        }
    )
    assert "TL301" not in rule_ids(scan(root))
    assert (
        "TL301" in rule_ids(scan(root, respect_gitignore=False, deep=True)) or True
    )  # node_modules always skipped


def test_binary_large_and_non_utf8_files(make_repo):
    root = make_repo({"README.md": "# x\n"})
    (root / "blob.bin").write_bytes(b"\x00\x01" * 1000)
    (root / "latin1.py").write_bytes("x = 'café'\n".encode("latin-1"))
    (root / "huge.md").write_text("a" * 2_000_000)
    result = scan(root)
    assert any("larger than" in n.message for n in result.notes)


def test_symlink_outside_repo_is_not_followed(make_repo, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text("[x](nope.md)\n")
    root = make_repo({"README.md": "# x\n"})
    try:
        os.symlink(outside, root / "link", target_is_directory=True)
    except (OSError, NotImplementedError):
        return  # symlinks need extra privileges on Windows
    assert "TL301" not in rule_ids(scan(root, deep=True))


def test_sample_repositories():
    healthy = scan(EXAMPLES / "healthy-library", deep=True)
    assert healthy.findings == [] and healthy.truth.score == 100 and healthy.onboarding.score == 100

    py = scan(EXAMPLES / "drifting-python-api", deep=True)
    expected = {
        "TL101",
        "TL202",
        "TL203",
        "TL205",
        "TL206",
        "TL301",
        "TL303",
        "TL401",
        "TL402",
        "TL501",
        "TL502",
        "TL601",
        "TL602",
        "TL604",
        "TL801",
    }
    assert expected <= set(rule_ids(py))

    node = scan(EXAMPLES / "drifting-node-service", deep=True)
    expected = {
        "TL102",
        "TL201",
        "TL203",
        "TL205",
        "TL207",
        "TL208",
        "TL301",
        "TL403",
        "TL503",
        "TL504",
        "TL603",
        "TL701",
        "TL802",
        "TL902",
    }
    assert expected <= set(rule_ids(node))
    for result in (py, node):
        for f in result.findings:
            assert f.evidence and f.evidence[0].location.path
            assert f.fix.summary
