# Contributing to truthlint

Thanks for helping make repositories more honest! This guide gets you from clone to pull request.

## Development setup

You need Python 3.11+.

```bash
git clone https://github.com/harshith7002/truthlint.git
cd truthlint
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

Run the checks the CI runs:

```bash
pytest
ruff check src tests
ruff format --check src tests
truthlint scan . --fail-on medium
```

## What to work on

- **False positives** are the most valuable bug reports. Please use the *False positive* issue template and
  include the smallest snippet that reproduces it.
- **New rules**: open a *Feature request* first describing the contradiction, a real-world example and how it
  can be verified statically. See [docs/architecture.md](docs/architecture.md#writing-a-new-rule).
- **New ecosystems**: parsers for Go modules, Cargo, Gradle/Maven, Gemfile, etc.

## Ground rules for rules

truthlint is used as a CI gate, so precision beats recall:

1. **Never execute repository content.** Parsers read files; they never import, `eval`, shell out or call `git`.
2. **Every finding needs evidence** — file and line for each side of the contradiction.
3. **Pick an honest confidence.** If a check relies on heuristics (name mapping, implicit framework behaviour),
   use `Confidence.MEDIUM` or `LOW` and consider making the rule `--deep` only.
4. **When unsure, say "unverified"**, not "broken".
5. **Tests**: add a positive and a negative case to `tests/test_rules.py`. `examples/healthy-library` must keep
   scoring 100 with zero findings.

## Pull requests

- Keep PRs focused; describe the user-visible behaviour change.
- Update `CHANGELOG.md` under *Unreleased*.
- If you add a rule, regenerate the rule reference:

  ```bash
  python scripts/gen_rules_doc.py
  ```

## Code style

`ruff` handles linting and formatting (config in `pyproject.toml`). Type hints are expected on public
functions. Prefer small, pure functions over shared mutable state.

## Code of conduct

This project follows the [Code of Conduct](CODE_OF_CONDUCT.md). Be kind and assume good intent.
