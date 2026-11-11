"""Python packaging metadata: pyproject.toml, requirements files, setup.cfg/py, Pipfile."""

from __future__ import annotations

import configparser
import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field

from .lines import find_line, toml_key_line, toml_value_line

DEV_GROUP_NAMES = {
    "dev",
    "develop",
    "development",
    "test",
    "tests",
    "testing",
    "lint",
    "linting",
    "docs",
    "doc",
    "typing",
    "types",
    "qa",
    "check",
    "ci",
    "style",
    "format",
    "build",
    "release",
}

_REQ = re.compile(r"^\s*([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)\s*(\[[^\]]*\])?\s*(.*)$")


def normalize_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


@dataclass
class Requirement:
    name: str
    extras: list[str]
    spec: str
    path: str
    line: int | None
    group: str  # "main", "dev" or "extra:<name>"

    @property
    def normalized(self) -> str:
        return normalize_name(self.name)

    @property
    def pinned(self) -> str | None:
        m = re.fullmatch(r"\s*===?\s*([^,;\s]+)\s*", self.spec)
        return m.group(1) if m else None

    @property
    def is_dev(self) -> bool:
        return self.group == "dev"


@dataclass
class EntryPoint:
    name: str
    target: str  # "pkg.module:func"
    path: str
    line: int | None


@dataclass
class PythonMeta:
    requirements: list[Requirement] = field(default_factory=list)
    dynamic_dependencies: bool = False
    manifests: list[str] = field(default_factory=list)
    requires_python: tuple[str, str, int | None] | None = None  # (spec, path, line)
    project_name: str | None = None
    scripts: list[EntryPoint] = field(default_factory=list)
    extras: dict[str, tuple[str, int | None]] = field(default_factory=dict)
    readme: tuple[str, str, int | None] | None = None  # (file, pyproject path, line)
    license_files: list[tuple[str, str, int | None]] = field(default_factory=list)
    classifier_versions: list[tuple[tuple[int, int], str, int | None]] = field(default_factory=list)
    tool_targets: list[tuple[str, tuple[int, int], str, int | None]] = field(default_factory=list)
    package_dirs: dict[str, str] = field(default_factory=dict)
    uses_poetry: bool = False
    errors: list[tuple[str, str]] = field(default_factory=list)

    @property
    def has_dependency_manifest(self) -> bool:
        return bool(self.manifests)


def parse_requirement_string(
    text: str, path: str, line: int | None, group: str
) -> Requirement | None:
    s = text.strip()
    if not s or s.startswith(("#", "-")):
        return None
    s = s.split(" #", 1)[0].strip()
    egg = re.search(r"#egg=([A-Za-z0-9._-]+)", s)
    if egg:
        return Requirement(egg.group(1), [], "", path, line, group)
    if "://" in s and " @ " not in s:
        return None
    s = s.split(";", 1)[0].strip()
    if " @ " in s:
        s = s.split(" @ ", 1)[0].strip()
    m = _REQ.match(s)
    if not m:
        return None
    extras = [e.strip() for e in (m.group(2) or "").strip("[]").split(",") if e.strip()]
    return Requirement(m.group(1), extras, m.group(3).strip(), path, line, group)


def requirements_group_for(path: str) -> str:
    name = path.rsplit("/", 1)[-1].lower()
    stem = re.sub(r"\.(txt|in)$", "", name)
    tokens = set(re.split(r"[-_.]", stem))
    parent = path.rsplit("/", 2)[-2].lower() if "/" in path else ""
    if tokens & DEV_GROUP_NAMES or (parent == "requirements" and stem in DEV_GROUP_NAMES):
        return "dev"
    return "main"


def parse_requirements_file(
    text: str, path: str, group: str | None = None
) -> tuple[list[Requirement], list[str]]:
    """Returns (requirements, included files)."""
    group = group or requirements_group_for(path)
    reqs: list[Requirement] = []
    includes: list[str] = []
    for i, raw in enumerate(text.splitlines(), start=1):
        s = raw.strip()
        m = re.match(r"^(?:-r|--requirement|-c|--constraint)\s*=?\s*(\S+)", s)
        if m:
            includes.append(m.group(1))
            continue
        m = re.match(r"^(?:-e|--editable)\s+(\S+)", s)
        if m:
            req = parse_requirement_string(m.group(1), path, i, group)
            if req and "#egg=" in m.group(1):
                reqs.append(req)
            continue
        req = parse_requirement_string(s, path, i, group)
        if req:
            reqs.append(req)
    return reqs, includes


def _poetry_dep_requirements(
    deps: dict, text: str, path: str, section: str, group: str
) -> list[Requirement]:
    out = []
    for name, value in deps.items():
        if name.lower() == "python":
            continue
        spec = (
            value
            if isinstance(value, str)
            else (value.get("version", "") if isinstance(value, dict) else "")
        )
        line = toml_key_line(text, section, name)
        out.append(Requirement(name, [], str(spec), path, line, group))
    return out


def parse_pyproject(text: str, path: str, meta: PythonMeta) -> None:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        meta.errors.append((path, f"invalid TOML: {exc}"))
        return
    project = data.get("project") or {}
    tool = data.get("tool") or {}
    poetry = tool.get("poetry") or {}
    meta.project_name = meta.project_name or project.get("name") or poetry.get("name")
    meta.uses_poetry = (
        meta.uses_poetry
        or bool(poetry)
        or "poetry" in str((data.get("build-system") or {}).get("build-backend", ""))
    )

    if "dependencies" in project:
        meta.manifests.append(path)
        for dep in project.get("dependencies") or []:
            if isinstance(dep, str):
                line = toml_value_line(
                    text, "project", "dependencies", dep.split(";")[0].strip()[:40]
                )
                req = parse_requirement_string(dep, path, line, "main")
                if req:
                    meta.requirements.append(req)
    if "dependencies" in (project.get("dynamic") or []):
        meta.dynamic_dependencies = True
        meta.manifests.append(path)
    for extra, deps in (project.get("optional-dependencies") or {}).items():
        group = "dev" if extra.lower() in DEV_GROUP_NAMES else f"extra:{extra}"
        meta.extras[extra] = (path, toml_key_line(text, "project.optional-dependencies", extra))
        for dep in deps or []:
            if isinstance(dep, str):
                req = parse_requirement_string(
                    dep, path, toml_key_line(text, "project.optional-dependencies", extra), group
                )
                if req:
                    meta.requirements.append(req)
    for grp, deps in (data.get("dependency-groups") or {}).items():
        for dep in deps or []:
            if isinstance(dep, str):
                req = parse_requirement_string(
                    dep, path, toml_key_line(text, "dependency-groups", grp), "dev"
                )
                if req:
                    meta.requirements.append(req)

    if poetry:
        pdeps = poetry.get("dependencies") or {}
        if pdeps:
            meta.manifests.append(path)
            meta.requirements += _poetry_dep_requirements(
                pdeps, text, path, "tool.poetry.dependencies", "main"
            )
            if "python" in pdeps and meta.requires_python is None:
                py = pdeps["python"]
                if isinstance(py, str):
                    meta.requires_python = (
                        py,
                        path,
                        toml_key_line(text, "tool.poetry.dependencies", "python"),
                    )
        meta.requirements += _poetry_dep_requirements(
            poetry.get("dev-dependencies") or {}, text, path, "tool.poetry.dev-dependencies", "dev"
        )
        for gname, gdata in (poetry.get("group") or {}).items():
            section = f"tool.poetry.group.{gname}.dependencies"
            meta.requirements += _poetry_dep_requirements(
                (gdata or {}).get("dependencies") or {}, text, path, section, "dev"
            )
        for extra in poetry.get("extras") or {}:
            meta.extras.setdefault(extra, (path, toml_key_line(text, "tool.poetry.extras", extra)))
        for name, target in (poetry.get("scripts") or {}).items():
            if isinstance(target, str):
                meta.scripts.append(
                    EntryPoint(name, target, path, toml_key_line(text, "tool.poetry.scripts", name))
                )
        if poetry.get("readme") and isinstance(poetry["readme"], str) and meta.readme is None:
            meta.readme = (poetry["readme"], path, toml_key_line(text, "tool.poetry", "readme"))

    for dev_key, section in (("pdm", "dev-dependencies"), ("uv", "dev-dependencies")):
        groups = (tool.get(dev_key) or {}).get(section) or {}
        items = groups.items() if isinstance(groups, dict) else [("dev", groups)]
        for _, deps in items:
            for dep in deps or []:
                if isinstance(dep, str):
                    req = parse_requirement_string(
                        dep, path, toml_key_line(text, f"tool.{dev_key}", section), "dev"
                    )
                    if req:
                        meta.requirements.append(req)

    rp = project.get("requires-python")
    if isinstance(rp, str):
        meta.requires_python = (rp, path, toml_key_line(text, "project", "requires-python"))

    for section_name in ("scripts", "gui-scripts"):
        for name, target in (project.get(section_name) or {}).items():
            if isinstance(target, str):
                meta.scripts.append(
                    EntryPoint(
                        name, target, path, toml_key_line(text, f"project.{section_name}", name)
                    )
                )

    readme = project.get("readme")
    rline = toml_key_line(text, "project", "readme")
    if isinstance(readme, str):
        meta.readme = (readme, path, rline)
    elif isinstance(readme, dict) and isinstance(readme.get("file"), str):
        meta.readme = (readme["file"], path, rline)

    lic = project.get("license")
    if isinstance(lic, dict) and isinstance(lic.get("file"), str):
        meta.license_files.append((lic["file"], path, toml_key_line(text, "project", "license")))

    for classifier in project.get("classifiers") or poetry.get("classifiers") or []:
        m = re.fullmatch(r"Programming Language :: Python :: (\d+)\.(\d+)", str(classifier).strip())
        if m:
            line = find_line(text, re.escape(str(classifier)))
            meta.classifier_versions.append(((int(m.group(1)), int(m.group(2))), path, line))

    ruff_target = (tool.get("ruff") or {}).get("target-version")
    if isinstance(ruff_target, str):
        m = re.fullmatch(r"py(\d)(\d+)", ruff_target)
        if m:
            meta.tool_targets.append(
                (
                    "ruff target-version",
                    (int(m.group(1)), int(m.group(2))),
                    path,
                    toml_key_line(text, "tool.ruff", "target-version"),
                )
            )
    mypy_v = (tool.get("mypy") or {}).get("python_version")
    if isinstance(mypy_v, str | float):
        m = re.fullmatch(r"(\d+)\.(\d+)", str(mypy_v))
        if m:
            meta.tool_targets.append(
                (
                    "mypy python_version",
                    (int(m.group(1)), int(m.group(2))),
                    path,
                    toml_key_line(text, "tool.mypy", "python_version"),
                )
            )
    black_t = (tool.get("black") or {}).get("target-version")
    if isinstance(black_t, list) and black_t:
        mins = []
        for t in black_t:
            m = re.fullmatch(r"py(\d)(\d+)", str(t))
            if m:
                mins.append((int(m.group(1)), int(m.group(2))))
        if mins:
            meta.tool_targets.append(
                (
                    "black target-version",
                    min(mins),
                    path,
                    toml_key_line(text, "tool.black", "target-version"),
                )
            )

    setuptools_cfg = tool.get("setuptools") or {}
    pkg_dir = setuptools_cfg.get("package-dir")
    if isinstance(pkg_dir, dict):
        meta.package_dirs.update({str(k): str(v) for k, v in pkg_dir.items()})


def parse_setup_cfg(text: str, path: str, meta: PythonMeta) -> None:
    cp = configparser.ConfigParser(interpolation=None)
    try:
        cp.read_string(text)
    except configparser.Error as exc:
        meta.errors.append((path, f"invalid setup.cfg: {exc}"))
        return
    if cp.has_option("options", "install_requires"):
        meta.manifests.append(path)
        for dep in cp.get("options", "install_requires").splitlines():
            line = find_line(text, re.escape(dep.strip())) if dep.strip() else None
            req = parse_requirement_string(dep, path, line, "main")
            if req:
                meta.requirements.append(req)
    if cp.has_option("options", "python_requires") and meta.requires_python is None:
        meta.requires_python = (
            cp.get("options", "python_requires"),
            path,
            find_line(text, r"^\s*python_requires\s*="),
        )
    if cp.has_section("options.extras_require"):
        for extra in cp.options("options.extras_require"):
            meta.extras.setdefault(
                extra, (path, find_line(text, r"^\s*" + re.escape(extra) + r"\s*="))
            )
    if cp.has_section("options.entry_points") and cp.has_option(
        "options.entry_points", "console_scripts"
    ):
        for row in cp.get("options.entry_points", "console_scripts").splitlines():
            if "=" in row:
                name, target = (x.strip() for x in row.split("=", 1))
                meta.scripts.append(
                    EntryPoint(name, target, path, find_line(text, re.escape(row.strip())))
                )
    if cp.has_option("metadata", "name") and not meta.project_name:
        meta.project_name = cp.get("metadata", "name")


def parse_setup_py(text: str, path: str, meta: PythonMeta) -> None:
    """Best-effort *static* read of setup.py. It is never executed."""
    m = re.search(r"install_requires\s*=\s*\[(.*?)\]", text, re.S)
    if m:
        meta.manifests.append(path)
        for sm in re.finditer(r"[\"']([^\"']+)[\"']", m.group(1)):
            line = find_line(text, re.escape(sm.group(1)))
            req = parse_requirement_string(sm.group(1), path, line, "main")
            if req:
                meta.requirements.append(req)
    elif "install_requires" in text:
        meta.dynamic_dependencies = True
        meta.manifests.append(path)
    pr = re.search(r"python_requires\s*=\s*[\"']([^\"']+)[\"']", text)
    if pr and meta.requires_python is None:
        meta.requires_python = (pr.group(1), path, find_line(text, r"python_requires\s*="))
    nm = re.search(r"\bname\s*=\s*[\"']([^\"']+)[\"']", text)
    if nm and not meta.project_name:
        meta.project_name = nm.group(1)
    em = re.search(r"extras_require\s*=\s*\{(.*?)\}", text, re.S)
    if em:
        for km in re.finditer(r"[\"']([A-Za-z0-9_.-]+)[\"']\s*:", em.group(1)):
            meta.extras.setdefault(km.group(1), (path, find_line(text, re.escape(km.group(0)))))
    for cm in re.finditer(
        r"[\"']([A-Za-z0-9_.-]+)\s*=\s*([A-Za-z0-9_.]+:[A-Za-z0-9_.]+)[\"']", text
    ):
        meta.scripts.append(
            EntryPoint(cm.group(1), cm.group(2), path, find_line(text, re.escape(cm.group(0))))
        )


def parse_pipfile(text: str, path: str, meta: PythonMeta) -> None:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        meta.errors.append((path, f"invalid TOML: {exc}"))
        return
    meta.manifests.append(path)
    for section, group in (("packages", "main"), ("dev-packages", "dev")):
        for name in data.get(section) or {}:
            meta.requirements.append(
                Requirement(name, [], "", path, toml_key_line(text, section, name), group)
            )
    rv = (data.get("requires") or {}).get("python_version")
    if isinstance(rv, str) and meta.requires_python is None:
        meta.requires_python = (
            f"=={rv}.*",
            path,
            toml_key_line(text, "requires", "python_version"),
        )


def build_python_meta(files: list[str], read: Callable[[str], str | None]) -> PythonMeta:
    meta = PythonMeta()
    by_depth = sorted(files, key=lambda p: (p.count("/"), p))
    for path in by_depth:
        name = path.rsplit("/", 1)[-1]
        if name == "pyproject.toml":
            text = read(path)
            if text is not None:
                parse_pyproject(text, path, meta)
    for path in by_depth:
        name = path.rsplit("/", 1)[-1]
        text = None
        if name == "setup.cfg" or name == "setup.py" or name == "Pipfile":
            text = read(path)
        if text is None:
            continue
        if name == "setup.cfg":
            parse_setup_cfg(text, path, meta)
        elif name == "setup.py":
            parse_setup_py(text, path, meta)
        elif name == "Pipfile":
            parse_pipfile(text, path, meta)
    for path in by_depth:
        if is_requirements_file(path):
            text = read(path)
            if text is None:
                continue
            reqs, _ = parse_requirements_file(text, path)
            meta.requirements.extend(reqs)
            meta.manifests.append(path)
    return meta


def is_requirements_file(path: str) -> bool:
    name = path.rsplit("/", 1)[-1].lower()
    if name.endswith((".txt", ".in")) and name.startswith("requirements"):
        return True
    parent = path.rsplit("/", 2)[-2].lower() if path.count("/") >= 1 else ""
    return parent == "requirements" and name.endswith((".txt", ".in"))
