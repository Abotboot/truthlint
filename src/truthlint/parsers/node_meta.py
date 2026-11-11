"""package.json and Node runtime pin files."""

from __future__ import annotations

import json
import posixpath
from dataclasses import dataclass, field

from .lines import json_key_line

DEP_FIELDS = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")


@dataclass
class PackageJson:
    path: str
    text: str
    data: dict
    error: str | None = None

    @property
    def dir(self) -> str:
        d = posixpath.dirname(self.path)
        return d

    @property
    def name(self) -> str | None:
        n = self.data.get("name")
        return n if isinstance(n, str) else None

    @property
    def scripts(self) -> dict[str, str]:
        s = self.data.get("scripts")
        return {k: v for k, v in s.items() if isinstance(v, str)} if isinstance(s, dict) else {}

    def deps(self, *fields: str) -> dict[str, str]:
        out: dict[str, str] = {}
        for f in fields or DEP_FIELDS:
            val = self.data.get(f)
            if isinstance(val, dict):
                out.update({k: str(v) for k, v in val.items()})
        return out

    @property
    def engines_node(self) -> str | None:
        eng = self.data.get("engines")
        if isinstance(eng, dict) and isinstance(eng.get("node"), str):
            return eng["node"]
        return None

    @property
    def volta_node(self) -> str | None:
        v = self.data.get("volta")
        if isinstance(v, dict) and isinstance(v.get("node"), str):
            return v["node"]
        return None

    @property
    def package_manager(self) -> str | None:
        pm = self.data.get("packageManager")
        if isinstance(pm, str) and pm:
            return pm.split("@", 1)[0]
        return None

    @property
    def bins(self) -> dict[str, str]:
        b = self.data.get("bin")
        if isinstance(b, str):
            return {self.name or "bin": b}
        if isinstance(b, dict):
            return {k: v for k, v in b.items() if isinstance(v, str)}
        return {}

    @property
    def workspaces(self) -> list[str]:
        w = self.data.get("workspaces")
        if isinstance(w, list):
            return [x for x in w if isinstance(x, str)]
        if isinstance(w, dict) and isinstance(w.get("packages"), list):
            return [x for x in w["packages"] if isinstance(x, str)]
        return []

    def line_of(self, key: str, after: str | None = None) -> int | None:
        return json_key_line(self.text, key, after)


def parse_package_json(text: str, path: str) -> PackageJson:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return PackageJson(path, text, {}, f"invalid JSON: {exc.msg} (line {exc.lineno})")
    if not isinstance(data, dict):
        return PackageJson(path, text, {}, "top-level value is not an object")
    return PackageJson(path, text, data)


@dataclass
class NodeMeta:
    packages: list[PackageJson] = field(default_factory=list)
    lockfiles: dict[str, list[str]] = field(default_factory=dict)  # manager -> lockfile paths

    @property
    def root_package(self) -> PackageJson | None:
        for p in self.packages:
            if p.dir == "" and not p.error:
                return p
        return None

    def package_for(self, path: str) -> PackageJson | None:
        """Nearest package.json that is an ancestor of ``path``."""
        best: PackageJson | None = None
        for p in self.packages:
            if p.error:
                continue
            is_ancestor = p.dir == "" or path == p.dir or path.startswith(p.dir + "/")
            if is_ancestor and (best is None or len(p.dir) > len(best.dir)):
                best = p
        return best

    def manager_for_dir(self, d: str) -> str | None:
        pkg = self.package_for(posixpath.join(d, "package.json") if d else "package.json")
        if pkg and pkg.package_manager:
            return pkg.package_manager
        for mgr, locks in self.lockfiles.items():
            for lock in locks:
                ld = posixpath.dirname(lock)
                if ld == d or ld == "":
                    return mgr
        return None


LOCKFILES = {
    "package-lock.json": "npm",
    "npm-shrinkwrap.json": "npm",
    "yarn.lock": "yarn",
    "pnpm-lock.yaml": "pnpm",
    "bun.lockb": "bun",
    "bun.lock": "bun",
}
