"""Build metadata: malformed manifests, broken entry points, missing referenced files."""

from __future__ import annotations

import posixpath
from collections.abc import Iterator

from ..context import RepoContext, normalize
from ..models import Category, Confidence, Finding, Severity
from .base import Check, RuleInfo, ev, finding, register

TL001 = register(
    RuleInfo(
        "TL001",
        "Configuration file cannot be parsed",
        Category.BUILD,
        Severity.CRITICAL,
        "A committed manifest or CI/compose file is not valid TOML/JSON/YAML.",
        "Every tool that reads it fails; nothing that depends on it can be trusted.",
    )
)
TL801 = register(
    RuleInfo(
        "TL801",
        "Declared entry point does not exist",
        Category.BUILD,
        Severity.HIGH,
        "A console script / bin declared in the package manifest points to a module or function that is not there.",
        "The package installs, but the command crashes with ImportError/AttributeError (or 'not found').",
    )
)
TL802 = register(
    RuleInfo(
        "TL802",
        "Manifest references a missing file",
        Category.BUILD,
        Severity.HIGH,
        "pyproject/package.json names a readme, license or main file that does not exist.",
        "Builds and publishing fail (setuptools/hatch error out on a missing readme), or consumers import nothing.",
    )
)


class ManifestCheck(Check):
    rules = (TL001, TL801, TL802)

    def run(self, ctx: RepoContext) -> Iterator[Finding]:
        yield from self._malformed(ctx)
        yield from self._python_entry_points(ctx)
        yield from self._python_files(ctx)
        yield from self._node(ctx)

    def _malformed(self, ctx: RepoContext) -> Iterator[Finding]:
        problems: list[tuple[str, str]] = list(ctx.python.errors)
        problems += [(p.path, p.error) for p in ctx.node.packages if p.error]
        problems += [(c.path, c.error) for c in ctx.ci if c.error]
        problems += [(c.path, c.error) for c in ctx.compose_files if c.error]
        for path, err in problems:
            line = None
            import re

            m = re.search(r"line (\d+)", err or "")
            if m:
                line = int(m.group(1))
            yield finding(
                TL001,
                fingerprint=path,
                message=f"`{path}` is not valid: {err}.",
                evidence=[ev(ctx, path, line, err or "parse error")],
                fix="Fix the syntax error; truthlint skipped every check that depends on this file.",
            )

    def _module_file(self, ctx: RepoContext, module: str) -> str | None:
        mod_path = module.replace(".", "/")
        bases = ["", "src", *ctx.python.package_dirs.values()]
        top = module.split(".", 1)[0]
        if top in ctx.python.package_dirs:
            bases.insert(0, posixpath.dirname(normalize(ctx.python.package_dirs[top])) or "")
        for b in bases:
            p = normalize(posixpath.join(b, mod_path)) if b else mod_path
            for cand in (p + ".py", p + "/__init__.py"):
                if ctx.exists(cand):
                    return cand
        return None

    def _python_entry_points(self, ctx: RepoContext) -> Iterator[Finding]:
        infos = {i.path: i for i in ctx.python_files}
        for ep in ctx.python.scripts:
            if ":" not in ep.target:
                continue
            module, _, attr = ep.target.partition(":")
            module = module.strip()
            attr = attr.strip().split(".", 1)[0].split("[", 1)[0].strip()
            path = self._module_file(ctx, module)
            if path is None:
                top = module.split(".", 1)[0]
                if not any(
                    ctx.exists(c) for c in (top, f"src/{top}", f"{top}.py", f"src/{top}.py")
                ):
                    # The whole package is missing: might be generated or built elsewhere; still worth a lower-confidence flag
                    conf = Confidence.MEDIUM
                else:
                    conf = Confidence.HIGH
                yield finding(
                    TL801,
                    fingerprint=f"{ep.name}|module",
                    message=f"Console script `{ep.name}` points to `{ep.target}`, but module `{module}` does not exist.",
                    evidence=[ev(ctx, ep.path, ep.line, f"{ep.name} = {ep.target}")],
                    confidence=conf,
                    fix="Point the entry point at the module that defines the CLI.",
                )
                continue
            info = infos.get(path)
            if info is None or info.syntax_error or info.dynamic_names or not attr:
                continue
            if attr not in info.names:
                yield finding(
                    TL801,
                    fingerprint=f"{ep.name}|attr",
                    message=f"Console script `{ep.name}` calls `{module}:{attr}`, but `{path}` defines no top-level `{attr}`.",
                    evidence=[
                        ev(ctx, ep.path, ep.line, f"{ep.name} = {ep.target}"),
                        ev(
                            ctx,
                            path,
                            None,
                            f"defines {', '.join(sorted(n for n in info.names if not n.startswith('_'))[:8]) or 'nothing public'}",
                        ),
                    ],
                    fix=f"Rename the entry point target or add `{attr}` to `{path}`.",
                )

    def _python_files(self, ctx: RepoContext) -> Iterator[Finding]:
        meta = ctx.python
        refs = []
        if meta.readme:
            refs.append(("readme", *meta.readme))
        refs += [("license file", *lf) for lf in meta.license_files]
        for kind, file, src, line in refs:
            base = posixpath.dirname(src)
            rel = normalize(posixpath.join(base, file)) if base else normalize(file)
            if not ctx.exists(rel):
                yield finding(
                    TL802,
                    fingerprint=f"{src}|{kind}|{file}",
                    message=f"`{src}` declares {kind} `{file}`, which does not exist; building the package will fail.",
                    evidence=[ev(ctx, src, line, f"{kind} = {file}")],
                    fix=f"Point `{kind}` at the existing file (e.g. README.md) or add `{file}`.",
                )

    def _node(self, ctx: RepoContext) -> Iterator[Finding]:
        for pkg in ctx.node.packages:
            if pkg.error:
                continue
            has_build = any(
                k in pkg.scripts
                for k in ("build", "prepare", "prepublishOnly", "compile", "prepack")
            )
            fields = [
                (
                    f"bin `{name}`",
                    target,
                    pkg.line_of(name, after="bin")
                    if isinstance(pkg.data.get("bin"), dict)
                    else pkg.line_of("bin"),
                )
                for name, target in pkg.bins.items()
            ]
            for key in ("main", "module", "types", "typings"):
                if isinstance(pkg.data.get(key), str):
                    fields.append((f"`{key}`", pkg.data[key], pkg.line_of(key)))
            for label, target, line in fields:
                rel = normalize(posixpath.join(pkg.dir, target)) if pkg.dir else normalize(target)
                if ctx.exists(rel) or ctx.exists(rel + ".js") or ctx.exists(rel + "/index.js"):
                    continue
                if has_build and (ctx.looks_generated(rel) or rel.endswith((".d.ts",))):
                    continue
                yield finding(
                    TL802,
                    fingerprint=f"{pkg.path}|{label}|{target}",
                    message=f"`{pkg.path}` declares {label} as `{target}`, which does not exist"
                    + (" and no build script produces it." if not has_build else "."),
                    evidence=[ev(ctx, pkg.path, line, f"{label}: {target}")],
                    severity=Severity.HIGH if "bin" in label or not has_build else Severity.MEDIUM,
                    confidence=Confidence.HIGH if not has_build else Confidence.MEDIUM,
                    category=Category.BUILD,
                    fix=f"Point {label} at an existing file, or add a build step that generates `{target}`.",
                )
