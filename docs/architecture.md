# Architecture

truthlint is a pipeline of pure functions over an immutable snapshot of a repository.

```text
discover files ─▶ RepoContext ─▶ profile ─▶ checks ─▶ onboarding ─▶ filter/suppress ─▶ score ─▶ render
```

## 1. Discovery (`src/truthlint/context.py`, `src/truthlint/ignore.py`)

- Walks the tree with `os.walk(followlinks=False)`; symlinks that resolve outside the root are skipped.
- `.gitignore` files (nested, with negation and `**`) and `.git/info/exclude` are honoured by truthlint's own matcher.
  truthlint **does not run `git`**: a repository's `.git/config` can configure commands that git executes
  (e.g. `core.fsmonitor`), and truthlint guarantees it never executes anything from the inspected repository.
- `node_modules`, virtualenvs, caches and VCS directories are always skipped.
- Files larger than `max_file_size` (1 MB by default) and binary files are never parsed; this is recorded as a note.
- Existence checks are **case-exact** even on case-insensitive filesystems, so results match Linux/GitHub.

## 2. RepoContext

The single object every rule reads from. Each artefact is parsed lazily, at most once (`functools.cached_property`):

| Property | Parser |
|---|---|
| `docs`, `readme` | `parsers/markdown.py` — headings + GitHub slugs, fenced blocks with start lines, inline code, links |
| `python` | `parsers/python_meta.py` — pyproject (PEP 621, Poetry, PDM, uv, dependency-groups), setup.cfg, static read of setup.py, Pipfile, requirements files |
| `node` | `parsers/node_meta.py` — every package.json + lockfiles |
| `dockerfiles` | `parsers/dockerfile.py` — continuation lines, heredocs, `ARG`/`ENV` resolution, stages |
| `compose_files` | `parsers/compose.py` — services, build contexts, env files, `${VAR}` interpolation |
| `ci` | `parsers/ci.py` — GitHub Actions (matrix resolution) and GitLab CI |
| `makefiles` | `parsers/makefile.py` — targets, `.PHONY`, recipes, includes, pattern rules |
| `env_examples` | `parsers/envfile.py` |
| `python_files`, `js_files`, `env_refs` | `parsers/source.py` — Python via `ast`, JS/TS and other languages via conservative regexes |

YAML is loaded with a `SafeLoader` subclass that records the line of every mapping value, so CI and compose
findings can point at exact lines.

## 3. Checks (`src/truthlint/rules/`)

A check is a class with a `rules` tuple of `RuleInfo` and a `run(ctx)` generator yielding `Finding`s.
Findings must be built with `rules.base.finding()`, which **refuses to create a finding without evidence**.

The command verifier in `rules/commands.py` is shared by four checks (docs, CI, npm scripts, Makefile recipes,
and Docker `CMD`). It simulates just enough shell state to avoid false positives:

- `cd` changes the working directory (unknown/placeholder directories make later checks *unverified*),
- `cp`, `mv`, `mkdir`, `touch`, `python -m venv`, `uv venv`, `git clone` record created paths,
- placeholders (`<your-repo>`, `${{ matrix.x }}`, `$(cmd)`) are masked and never verified.

Each command yields a `Verdict`: `verified`, `broken` (with a `Problem`), or `unverified`.

## 4. Onboarding (`src/truthlint/onboarding.py`)

Uses the verdicts recorded for documentation commands that live in setup-like sections
(Install, Getting started, Development …) of README / CONTRIBUTING / docs, plus prerequisite and environment
checks, to compute the Onboarding Reliability Score.

## 5. Filtering, suppression, scoring

`engine.scan()` drops disabled rules, deep-only rules (unless `--deep`), findings below `min_severity`, and findings
suppressed with `truthlint-ignore` comments; deduplicates by ID; sorts by severity; computes the Truth Score
(`scoring.py`). Every check runs inside a guard: an internal error becomes a note, never a crash.

## 6. Finding IDs

`TL201-3FA2C1` = rule ID + first 6 hex chars of `sha1(rule_id | fingerprint)`. Fingerprints are built from
stable facts (file, command, key), not line numbers, so IDs survive unrelated edits. This lets `truthlint explain`
and `truthlint fix --only` re-scan instead of storing state in your repository.

## 7. Fixes (`src/truthlint/fixes.py`)

`TextEdit`s are small, verifiable operations (`replace` text on a line, `append` a line, `create` a file).
Before applying, each edit is re-validated against the current file; if the expected text is gone, the edit is
refused rather than guessed. Edits outside the repository root are rejected. Line endings are preserved.
Files are only written by `truthlint fix --interactive` after a per-fix confirmation.

## Writing a new rule

1. Pick the next free ID in the right family (`TL1xx` runtime, `TL2xx` commands, `TL3xx` docs, `TL4xx` env,
   `TL5xx` dependencies, `TL6xx` containers, `TL7xx` CI, `TL8xx` build, `TL9xx` onboarding).
2. Register it:

   ```python
   TL999 = register(RuleInfo(
       "TL999", "Short title", Category.BUILD, Severity.MEDIUM,
       "What the rule detects.",
       "Why it matters to a developer.",
   ))
   ```

3. Yield findings from a `Check.run()` using `finding(...)` with evidence for **every** side of the
   contradiction, an honest confidence level and a concrete fix (plus `TextEdit`s if the fix is mechanical).
4. Add the check to `default_checks()` in `rules/__init__.py`; if it is heuristic, add the ID to `DEEP_ONLY`.
5. Add a positive **and** a negative test in `tests/test_rules.py`, and make sure
   `examples/healthy-library` still scores 100.
