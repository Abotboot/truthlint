"""docker-compose / compose.yaml parsing."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import yamlx

_INTERP = re.compile(r"(?<!\$)\$\{([A-Za-z_][A-Za-z0-9_]*)(?:(:?[-?+=])([^}]*))?\}")


@dataclass
class ComposeService:
    name: str
    line: int | None
    build_context: str | None = None
    build_dockerfile: str | None = None
    build_line: int | None = None
    env_files: list[tuple[str, int | None]] = field(default_factory=list)
    depends_on: list[tuple[str, int | None]] = field(default_factory=list)
    image: str | None = None
    environment: list[str] = field(default_factory=list)


@dataclass
class ComposeFile:
    path: str
    services: dict[str, ComposeService] = field(default_factory=dict)
    interpolations: list[tuple[str, bool, int]] = field(
        default_factory=list
    )  # (var, has_default, line)
    error: str | None = None

    @property
    def dir(self) -> str:
        return self.path.rsplit("/", 1)[0] if "/" in self.path else ""


def is_compose_file(path: str) -> bool:
    name = path.rsplit("/", 1)[-1].lower()
    return bool(re.fullmatch(r"(docker-)?compose(\.[\w-]+)?\.ya?ml", name))


def parse_compose(text: str, path: str) -> ComposeFile:
    cf = ComposeFile(path)
    for i, line in enumerate(text.splitlines(), start=1):
        if line.lstrip().startswith("#"):
            continue
        for m in _INTERP.finditer(line):
            mod = m.group(2) or ""
            cf.interpolations.append((m.group(1), mod.lstrip(":") in ("-", "="), i))
    try:
        data = yamlx.load_yaml(text)
    except Exception as exc:
        cf.error = f"invalid YAML: {str(exc).splitlines()[0]}"
        return cf
    if not isinstance(data, dict):
        return cf
    for name, svc in yamlx.items(data.get("services")):
        if not isinstance(svc, dict):
            continue
        s = ComposeService(str(name), svc.get("__line__"))
        build = svc.get("build")
        if isinstance(build, str):
            s.build_context, s.build_line = build, yamlx.value_line(svc, "build")
        elif isinstance(build, dict):
            ctx = build.get("context", ".")
            s.build_context = ctx if isinstance(ctx, str) else "."
            s.build_line = yamlx.value_line(build, "context") or build.get("__line__")
            if isinstance(build.get("dockerfile"), str):
                s.build_dockerfile = build["dockerfile"]
        env_file = svc.get("env_file")
        ef_line = yamlx.value_line(svc, "env_file")
        if isinstance(env_file, str):
            s.env_files.append((env_file, ef_line))
        elif isinstance(env_file, list):
            for entry in env_file:
                if isinstance(entry, str):
                    s.env_files.append((entry, ef_line))
                elif (
                    isinstance(entry, dict)
                    and isinstance(entry.get("path"), str)
                    and entry.get("required", True) is not False
                ):
                    s.env_files.append((entry["path"], entry.get("__line__", ef_line)))
        deps = svc.get("depends_on")
        dline = yamlx.value_line(svc, "depends_on")
        if isinstance(deps, list):
            s.depends_on = [(str(d), dline) for d in deps if isinstance(d, str)]
        elif isinstance(deps, dict):
            s.depends_on = [(str(k), yamlx.value_line(deps, k)) for k, _ in yamlx.items(deps)]
        if isinstance(svc.get("image"), str):
            s.image = svc["image"]
        env = svc.get("environment")
        if isinstance(env, dict):
            s.environment = [str(k) for k, _ in yamlx.items(env)]
        elif isinstance(env, list):
            s.environment = [str(e).split("=", 1)[0] for e in env]
        cf.services[s.name] = s
    return cf
