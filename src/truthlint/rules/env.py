"""Environment variables: code vs .env examples, compose and Docker."""

from __future__ import annotations

import re
from collections.abc import Iterator

from ..context import RepoContext
from ..models import Category, Confidence, Finding, Severity, TextEdit
from ..parsers.source import EnvRef, is_aux_path, is_test_path
from .base import Check, RuleInfo, ev, finding, register

TL401 = register(
    RuleInfo(
        "TL401",
        "Environment variable used in code but not documented",
        Category.CONFIGURATION,
        Severity.MEDIUM,
        "Source code reads an environment variable that is missing from the project's .env example file.",
        "New contributors copy the example file and still get crashes or silent misconfiguration.",
    )
)
TL402 = register(
    RuleInfo(
        "TL402",
        "Documented environment variable is never used",
        Category.CONFIGURATION,
        Severity.LOW,
        "A variable in the .env example is not referenced by any code, compose file, Dockerfile, workflow or script.",
        "Dead configuration makes people hunt for values that do nothing.",
    )
)
TL403 = register(
    RuleInfo(
        "TL403",
        "Code reads environment variables but no example file exists",
        Category.CONFIGURATION,
        Severity.MEDIUM,
        "The project requires environment variables, but ships no .env.example (or similar) documenting them.",
        "Contributors have to read the source to discover the configuration they need.",
    )
)

# Variables provided by the OS, CI providers or runtimes - never expected in an example file.
STANDARD_VARS = {
    "PATH",
    "HOME",
    "USER",
    "USERNAME",
    "SHELL",
    "PWD",
    "OLDPWD",
    "TERM",
    "LANG",
    "LANGUAGE",
    "LC_ALL",
    "TZ",
    "TMPDIR",
    "TEMP",
    "TMP",
    "HOSTNAME",
    "CI",
    "NODE_ENV",
    "PYTHONPATH",
    "PYTHONUNBUFFERED",
    "PYTHONDONTWRITEBYTECODE",
    "PYTHONHASHSEED",
    "VIRTUAL_ENV",
    "NO_COLOR",
    "FORCE_COLOR",
    "TERM_PROGRAM",
    "APPDATA",
    "LOCALAPPDATA",
    "USERPROFILE",
    "PROGRAMFILES",
    "SYSTEMROOT",
    "COMSPEC",
    "WINDIR",
    "EDITOR",
    "VISUAL",
    "PAGER",
    "COLUMNS",
    "LINES",
    "DISPLAY",
    "SSH_AUTH_SOCK",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_CACHE_HOME",
    "XDG_RUNTIME_DIR",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "no_proxy",
    "PYTEST_CURRENT_TEST",
    "PYTEST_XDIST_WORKER",
    "KUBERNETES_SERVICE_HOST",
    "LAMBDA_TASK_ROOT",
    "DYNO",
    "VERCEL",
    "NETLIFY",
    "RENDER",
    "JPY_PARENT_PID",
    "COLAB_GPU",
    "CONDA_PREFIX",
    "CONDA_DEFAULT_ENV",
    "WSL_DISTRO_NAME",
    "SHLVL",
    "LOGNAME",
    "MAIL",
    "INIT_CWD",
    "BASE_URL",
    "MODE",
    "DEV",
    "PROD",
    "SSR",
}
STANDARD_PREFIXES = (
    "GITHUB_",
    "RUNNER_",
    "npm_",
    "INPUT_",
    "ACTIONS_",
    "GITLAB_",
    "CI_",
    "BUILDKITE",
    "CIRCLE",
    "TRAVIS",
    "VERCEL_",
    "NETLIFY_",
    "RAILWAY_",
    "RENDER_",
    "FLY_",
    "HEROKU_",
    "AWS_LAMBDA_",
    "COV_",
    "COVERAGE_",
    "PYTEST_",
    "TEST_",
    "JEST_",
    "VITEST",
)
# Variables commonly consumed implicitly by SDKs and frameworks (documented-but-unused is fine)
IMPLICIT_CONSUMERS = {
    "DATABASE_URL",
    "PORT",
    "HOST",
    "DEBUG",
    "LOG_LEVEL",
    "SENTRY_DSN",
    "SENTRY_ENVIRONMENT",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "DJANGO_SETTINGS_MODULE",
    "FLASK_APP",
    "FLASK_ENV",
    "FLASK_DEBUG",
    "NEXT_TELEMETRY_DISABLED",
    "REDIS_URL",
    "CELERY_BROKER_URL",
    "TZ",
    "NODE_OPTIONS",
    "UV_INDEX_URL",
    "PIP_INDEX_URL",
    "COMPOSE_PROJECT_NAME",
    "DOCKER_HOST",
    "WEB_CONCURRENCY",
    "GUNICORN_CMD_ARGS",
    "UVICORN_HOST",
    "UVICORN_PORT",
    "PGHOST",
    "PGPORT",
    "PGUSER",
    "PGPASSWORD",
    "PGDATABASE",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "POSTGRES_DB",
    "MYSQL_ROOT_PASSWORD",
    "MYSQL_DATABASE",
    "MYSQL_USER",
    "MYSQL_PASSWORD",
    "HF_TOKEN",
    "HUGGINGFACE_HUB_TOKEN",
}
IMPLICIT_PREFIXES = (
    "AWS_",
    "AZURE_",
    "GCP_",
    "GOOGLE_",
    "NEXT_PUBLIC_",
    "VITE_",
    "REACT_APP_",
    "PUBLIC_",
    "EXPO_PUBLIC_",
    "NUXT_",
    "OTEL_",
    "DD_",
    "NEW_RELIC_",
    "SENTRY_",
    "LANGCHAIN_",
    "LANGSMITH_",
    "UV_",
    "PIP_",
    "POETRY_",
    "DOCKER_",
    "COMPOSE_",
    "POSTGRES_",
    "MYSQL_",
    "MONGO_INITDB_",
    "REDIS_",
    "RABBITMQ_",
)


def is_standard(name: str, extra: set[str]) -> bool:
    return (
        name in STANDARD_VARS
        or name in extra
        or name.startswith(STANDARD_PREFIXES)
        or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name)
    )


class EnvVarCheck(Check):
    rules = (TL401, TL402, TL403)

    def run(self, ctx: RepoContext) -> Iterator[Finding]:
        ignore = set(ctx.config.ignore_env)
        refs = [r for r in ctx.env_refs if not is_standard(r.name, ignore)]
        examples = ctx.env_examples
        documented: dict[str, tuple[str, int]] = {}
        for ex in examples:
            for k, line in {**ex.commented_keys, **ex.keys}.items():
                documented.setdefault(k, (ex.path, line))

        # Configuration that also *provides* a value counts as documentation.
        provided: set[str] = set()
        for cf in ctx.compose_files:
            for svc in cf.services.values():
                provided |= set(svc.environment)
        for df in ctx.dockerfiles:
            for ins in df.of("ENV", "ARG"):
                for tok in re.findall(r"([A-Za-z_][A-Za-z0-9_]*)\s*[= ]", ins.args + " "):
                    provided.add(tok)

        by_name: dict[str, list[EnvRef]] = {}
        for r in refs:
            by_name.setdefault(r.name, []).append(r)

        if not examples:
            hard = {
                n: rs
                for n, rs in by_name.items()
                if n not in provided
                and not all(is_test_path(r.path) or is_aux_path(r.path) for r in rs)
            }
            if len(hard) >= 2:
                names = sorted(hard)
                evidence = [
                    ev(ctx, hard[n][0].path, hard[n][0].line, f"reads {n}") for n in names[:6]
                ]
                yield finding(
                    TL403,
                    fingerprint="no-example",
                    message=f"The code reads {len(names)} environment variables ({', '.join(names[:8])}{'…' if len(names) > 8 else ''}) but the repository has no .env.example documenting them.",
                    evidence=evidence,
                    confidence=Confidence.HIGH,
                    fix="Add a `.env.example` listing every variable (with safe placeholder values).",
                    edits=[
                        TextEdit(
                            path=".env.example",
                            kind="create",
                            new="".join(f"{n}=\n" for n in names),
                        )
                    ],
                )
            return

        primary = examples[0].path
        for name, rs in sorted(by_name.items()):
            if name in documented or name in provided:
                continue
            prod = [r for r in rs if not (is_test_path(r.path) or is_aux_path(r.path))]
            if not prod:
                continue
            required = any(r.required or not r.has_default for r in prod)
            ref = next((r for r in prod if r.required), prod[0])
            sev = Severity.MEDIUM if required else Severity.LOW
            yield finding(
                TL401,
                fingerprint=name,
                message=(
                    f"`{name}` is read in {ref.path}:{ref.line}"
                    + (
                        f" (and {len(prod) - 1} other place{'s' if len(prod) > 2 else ''})"
                        if len(prod) > 1
                        else ""
                    )
                    + f" but is missing from `{primary}`."
                    + (
                        " The code has no fallback value."
                        if required
                        else " The code falls back to a default."
                    )
                ),
                evidence=[
                    ev(ctx, ref.path, ref.line, f"reads {name}"),
                    ev(ctx, primary, None, f"does not list {name}"),
                ],
                severity=sev,
                confidence=Confidence.HIGH if ref.required else Confidence.MEDIUM,
                fix=f"Add `{name}=` to `{primary}` with a safe example value and a short comment.",
                edits=[TextEdit(path=primary, kind="append", new=f"{name}=")],
            )

        consumers = self._all_consumers(ctx)
        for ex in examples:
            for key, line in ex.keys.items():
                if (
                    key in by_name
                    or key in consumers
                    or key in IMPLICIT_CONSUMERS
                    or key.startswith(IMPLICIT_PREFIXES)
                ):
                    continue
                if is_standard(key, ignore):
                    continue
                yield finding(
                    TL402,
                    fingerprint=f"{ex.path}|{key}",
                    message=f"`{key}` is listed in `{ex.path}` but nothing in the repository reads it.",
                    evidence=[ev(ctx, ex.path, line, f"documents {key}")],
                    confidence=Confidence.MEDIUM,
                    fix=f"Remove `{key}` from `{ex.path}` if it is obsolete, or document which tool consumes it.",
                    verification="Searched code (Python AST, JS/TS and other languages), compose, Dockerfiles, workflows, Makefiles and shell scripts; frameworks that read variables implicitly may still use it.",
                )

    def _all_consumers(self, ctx: RepoContext) -> set[str]:
        names: set[str] = set()
        for cf in ctx.compose_files:
            names |= {v for v, _, _ in cf.interpolations}
            for svc in cf.services.values():
                names |= set(svc.environment)
        texts = []
        for f in ctx.files:
            low = f.lower()
            name = low.rsplit("/", 1)[-1]
            if (
                (
                    name.startswith("dockerfile")
                    or name.endswith(
                        (
                            ".sh",
                            ".yml",
                            ".yaml",
                            ".toml",
                            ".ini",
                            ".cfg",
                            ".json",
                            ".tf",
                            ".conf",
                            ".mk",
                            ".env.j2",
                        )
                    )
                    or name in ("makefile", "procfile", "justfile")
                )
                and "example" not in name
                and not name.startswith(".env")
            ):
                t = ctx.read(f)
                if t:
                    texts.append(t)
        blob = "\n".join(texts)
        for m in re.finditer(r"\b([A-Z][A-Z0-9_]{2,})\b", blob):
            names.add(m.group(1))
        return names
