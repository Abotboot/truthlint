"""Repository intelligence: what is this project made of?"""

from __future__ import annotations

from collections import Counter

from .context import RepoContext
from .models import RepoProfile
from .parsers.python_meta import normalize_name

LANGUAGE_EXT = {
    ".py": "Python",
    ".pyi": "Python",
    ".js": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".jsx": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".mts": "TypeScript",
    ".go": "Go",
    ".rs": "Rust",
    ".rb": "Ruby",
    ".java": "Java",
    ".kt": "Kotlin",
    ".kts": "Kotlin",
    ".scala": "Scala",
    ".php": "PHP",
    ".cs": "C#",
    ".fs": "F#",
    ".swift": "Swift",
    ".c": "C",
    ".h": "C",
    ".cpp": "C++",
    ".cc": "C++",
    ".hpp": "C++",
    ".ex": "Elixir",
    ".exs": "Elixir",
    ".dart": "Dart",
    ".lua": "Lua",
    ".sh": "Shell",
    ".bash": "Shell",
    ".vue": "Vue",
    ".svelte": "Svelte",
    ".r": "R",
    ".jl": "Julia",
    ".zig": "Zig",
}

PY_FRAMEWORKS = {
    "django": "Django",
    "flask": "Flask",
    "fastapi": "FastAPI",
    "starlette": "Starlette",
    "streamlit": "Streamlit",
    "celery": "Celery",
    "sqlalchemy": "SQLAlchemy",
    "pydantic": "Pydantic",
    "typer": "Typer",
    "click": "Click",
    "pytest": "pytest",
    "torch": "PyTorch",
    "tensorflow": "TensorFlow",
    "scrapy": "Scrapy",
    "aiohttp": "aiohttp",
    "tornado": "Tornado",
    "langchain": "LangChain",
}
JS_FRAMEWORKS = {
    "react": "React",
    "next": "Next.js",
    "vue": "Vue",
    "nuxt": "Nuxt",
    "svelte": "Svelte",
    "@sveltejs/kit": "SvelteKit",
    "express": "Express",
    "fastify": "Fastify",
    "@nestjs/core": "NestJS",
    "@angular/core": "Angular",
    "vite": "Vite",
    "electron": "Electron",
    "astro": "Astro",
    "@remix-run/react": "Remix",
    "koa": "Koa",
    "hono": "Hono",
    "jest": "Jest",
    "vitest": "Vitest",
    "prisma": "Prisma",
    "tailwindcss": "Tailwind CSS",
}

KEY_FILE_GROUPS = {
    "documentation": lambda f: (
        f.lower().endswith((".md", ".rst", ".mdx"))
        and ("/" not in f or f.lower().startswith(("docs/", "doc/")))
    ),
    "manifests": lambda f: (
        f.rsplit("/", 1)[-1]
        in (
            "pyproject.toml",
            "setup.py",
            "setup.cfg",
            "Pipfile",
            "package.json",
            "go.mod",
            "Cargo.toml",
            "Gemfile",
            "composer.json",
            "pom.xml",
            "build.gradle",
            "build.gradle.kts",
        )
        or f.rsplit("/", 1)[-1].startswith("requirements")
    ),
    "runtime pins": lambda f: (
        f.rsplit("/", 1)[-1]
        in (
            ".python-version",
            ".nvmrc",
            ".node-version",
            ".tool-versions",
            "runtime.txt",
            ".ruby-version",
            "rust-toolchain.toml",
        )
    ),
    "containers": lambda f: (
        f.rsplit("/", 1)[-1].lower().startswith(("dockerfile", "docker-compose", "compose."))
    ),
    "ci": lambda f: (
        f.startswith(".github/workflows/")
        or f in (".gitlab-ci.yml", ".circleci/config.yml", "azure-pipelines.yml", "Jenkinsfile")
    ),
    "environment": lambda f: (
        (".env" in f.rsplit("/", 1)[-1].lower() and "example" in f.lower())
        or f.endswith(".env.sample")
    ),
    "build": lambda f: (
        f.rsplit("/", 1)[-1] in ("Makefile", "justfile", "Taskfile.yml", "noxfile.py", "tox.ini")
    ),
}


def build_profile(ctx: RepoContext) -> RepoProfile:
    langs: Counter[str] = Counter()
    for f in ctx.files:
        dot = f.rfind(".")
        if dot > f.rfind("/"):
            lang = LANGUAGE_EXT.get(f[dot:].lower())
            if lang:
                langs[lang] += 1

    frameworks: list[str] = []
    py_deps = {r.normalized for r in ctx.python.requirements}
    for key, label in PY_FRAMEWORKS.items():
        if normalize_name(key) in py_deps:
            frameworks.append(label)
    js_deps: set[str] = set()
    for pkg in ctx.node.packages:
        js_deps |= set(pkg.deps())
    for key, label in JS_FRAMEWORKS.items():
        if key in js_deps:
            frameworks.append(label)

    pms: list[str] = []
    if ctx.python.manifests:
        if ctx.python.uses_poetry:
            pms.append("poetry")
        if ctx.by_basename("uv.lock"):
            pms.append("uv")
        if ctx.by_basename("Pipfile"):
            pms.append("pipenv")
        if (
            any(m.rsplit("/", 1)[-1].startswith("requirements") for m in ctx.python.manifests)
            or not pms
        ):
            pms.append("pip")
    if ctx.node.packages:
        managers = sorted(ctx.node.lockfiles) or ["npm"]
        pm_field = {p.package_manager for p in ctx.node.packages if p.package_manager}
        pms.extend(sorted(set(managers) | pm_field))
    for marker, pm in (
        ("go.mod", "go modules"),
        ("Cargo.toml", "cargo"),
        ("Gemfile", "bundler"),
        ("composer.json", "composer"),
    ):
        if ctx.by_basename(marker):
            pms.append(pm)

    builds: list[str] = []
    if ctx.makefiles:
        builds.append("make")
    if any(p.scripts for p in ctx.node.packages):
        builds.append("npm scripts")
    if ctx.python.manifests and any(f.endswith("pyproject.toml") for f in ctx.files):
        builds.append("pyproject")
    for marker, label in (
        ("justfile", "just"),
        ("Taskfile.yml", "task"),
        ("tox.ini", "tox"),
        ("noxfile.py", "nox"),
        ("build.gradle", "gradle"),
        ("pom.xml", "maven"),
    ):
        if ctx.by_basename(marker):
            builds.append(label)

    ci = sorted({c.system for c in ctx.ci})
    if ctx.by_basename("Jenkinsfile"):
        ci.append("jenkins")
    if ctx.exists(".circleci/config.yml"):
        ci.append("circleci")

    containers = []
    if ctx.dockerfiles:
        containers.append("docker")
    if ctx.compose_files:
        containers.append("docker compose")

    key_files: dict[str, list[str]] = {}
    for group, pred in KEY_FILE_GROUPS.items():
        matched = [f for f in ctx.files if pred(f)]
        if matched:
            key_files[group] = matched[:25]

    return RepoProfile(
        root=str(ctx.root),
        file_count=len(ctx.files),
        languages=dict(langs.most_common()),
        frameworks=frameworks,
        package_managers=list(dict.fromkeys(pms)),
        build_systems=builds,
        ci_systems=ci,
        containers=containers,
        key_files=key_files,
    )
