## What does this change?

<!-- User-visible behaviour, new rules, fixed false positives... -->

## Checklist

- [ ] Tests added (positive **and** negative case for rule changes)
- [ ] `pytest`, `ruff check src tests` and `ruff format --check src tests` pass
- [ ] `truthlint scan examples/healthy-library` still reports zero findings
- [ ] `CHANGELOG.md` updated under *Unreleased*
- [ ] `python scripts/gen_rules_doc.py` re-run if rules changed
