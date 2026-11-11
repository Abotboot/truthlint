"""Dockerfile and docker-compose consistency."""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterator

from ..context import RepoContext, normalize
from ..ignore import IgnoreMatcher, glob_to_regex, parse_rules
from ..models import Category, Confidence, Finding, Severity
from ..parsers.dockerfile import Dockerfile, exec_or_shell
from ..parsers.python_meta import parse_requirement_string
from .base import Check, RuleInfo, ev, finding, register
from .commands import CommandVerifier, ShellState

TL601 = register(
    RuleInfo(
        "TL601",
        "Dockerfile copies a file that does not exist",
        Category.CONTAINERS,
        Severity.CRITICAL,
        "COPY/ADD names a source path that is missing from the build context (or excluded by .dockerignore).",
        "`docker build` fails with 'file not found in build context'.",
    )
)
TL602 = register(
    RuleInfo(
        "TL602",
        "Docker installs different dependency versions than the project",
        Category.CONTAINERS,
        Severity.HIGH,
        "The Dockerfile pins a package to a version that contradicts the project's manifest, or installs packages the manifest does not declare.",
        "The container runs code against dependencies nobody tested locally.",
    )
)
TL603 = register(
    RuleInfo(
        "TL603",
        "Docker build bypasses the committed lockfile",
        Category.CONTAINERS,
        Severity.MEDIUM,
        "Dependencies are installed in the image without copying/using the lockfile that exists in the repository.",
        "Every image build may resolve different versions than development and CI.",
    )
)
TL604 = register(
    RuleInfo(
        "TL604",
        "Container start command references a missing file",
        Category.CONTAINERS,
        Severity.HIGH,
        "CMD/ENTRYPOINT runs a script or module that does not exist in the copied sources.",
        "The image builds, then crashes on start.",
    )
)
TL605 = register(
    RuleInfo(
        "TL605",
        "Compose file references something that does not exist",
        Category.CONTAINERS,
        Severity.HIGH,
        "A compose service points to a missing build context, Dockerfile, env_file or depends_on service.",
        "`docker compose up` fails for everyone following the setup docs.",
    )
)


def _dockerignore(ctx: RepoContext, context_dir: str) -> IgnoreMatcher | None:
    path = (
        normalize(posixpath.join(context_dir, ".dockerignore")) if context_dir else ".dockerignore"
    )
    text = ctx.read(path)
    if text is None:
        return None
    return IgnoreMatcher(parse_rules(text, force_anchored=True))


def _glob_exists(ctx: RepoContext, pattern: str) -> bool:
    rx = re.compile(glob_to_regex(pattern))
    return any(rx.fullmatch(f) for f in ctx.files) or any(rx.fullmatch(d) for d in ctx.dirs)


class DockerCheck(Check):
    rules = (TL601, TL602, TL603, TL604, TL605)

    def run(self, ctx: RepoContext) -> Iterator[Finding]:
        contexts: dict[str, str] = {}
        for cf in ctx.compose_files:
            for svc in cf.services.values():
                if svc.build_context is None:
                    continue
                c = (
                    normalize(posixpath.join(cf.dir, svc.build_context))
                    if cf.dir
                    else normalize(svc.build_context)
                )
                dfile = svc.build_dockerfile or "Dockerfile"
                contexts[normalize(posixpath.join(c, dfile)) if c else normalize(dfile)] = c
        for df in ctx.dockerfiles:
            context_dir = contexts.get(df.path, df.dir)
            yield from self._copies(ctx, df, context_dir)
            yield from self._deps(ctx, df, context_dir)
            yield from self._cmd(ctx, df, context_dir)
        yield from self._compose(ctx)

    def _copies(self, ctx: RepoContext, df: Dockerfile, context_dir: str) -> Iterator[Finding]:
        dockerignore = _dockerignore(ctx, context_dir)
        for ins in df.of("COPY", "ADD"):
            args = df.resolve(ins.args)
            if "--from" in args or "<<" in args:
                continue
            tokens = [t for t in exec_or_shell(args) if not t.startswith("--")]
            if len(tokens) < 2:
                continue
            for src in tokens[:-1]:
                if "$" in src or src.startswith(("http://", "https://", "git@")):
                    continue
                rel = normalize(posixpath.join(context_dir, src)) if context_dir else normalize(src)
                if rel.startswith(".."):
                    yield finding(
                        TL601,
                        fingerprint=f"{df.path}|outside|{src}",
                        message=f"`{df.path}` copies `{src}`, which is outside the build context `{context_dir or '.'}`; Docker cannot access it.",
                        evidence=[ev(ctx, df.path, ins.line, f"{ins.cmd} {ins.args}")],
                        fix="Move the file into the build context or widen the context (e.g. in docker-compose `build.context`).",
                    )
                    continue
                has_glob = any(c in src for c in "*?[")
                exists = _glob_exists(ctx, rel) if has_glob else ctx.exists(rel)
                if not exists:
                    if has_glob or ctx.looks_generated(rel):
                        continue  # wildcards may legitimately match nothing; generated files come from CI
                    yield finding(
                        TL601,
                        fingerprint=f"{df.path}|{src}",
                        message=f"`{df.path}` copies `{src}` into the image, but `{rel}` does not exist in the build context.",
                        evidence=[ev(ctx, df.path, ins.line, f"{ins.cmd} {ins.args}")],
                        fix=f"Restore `{rel}` or remove/update the {ins.cmd} instruction.",
                    )
                elif dockerignore and not has_glob and src not in (".", "./"):
                    ctx_rel = normalize(src)
                    if dockerignore.is_ignored(ctx_rel, ctx.is_dir(rel)):
                        yield finding(
                            TL601,
                            fingerprint=f"{df.path}|ignored|{src}",
                            message=f"`{df.path}` copies `{src}`, but `.dockerignore` excludes it from the build context.",
                            evidence=[
                                ev(ctx, df.path, ins.line, f"{ins.cmd} {ins.args}"),
                                ev(
                                    ctx,
                                    normalize(posixpath.join(context_dir, ".dockerignore"))
                                    if context_dir
                                    else ".dockerignore",
                                    None,
                                    f"excludes {src}",
                                ),
                            ],
                            confidence=Confidence.HIGH,
                            fix=f"Remove the matching pattern from .dockerignore or stop copying `{src}`.",
                        )

    def _deps(self, ctx: RepoContext, df: Dockerfile, context_dir: str) -> Iterator[Finding]:
        pins = {r.normalized: r for r in ctx.python.requirements if r.pinned}
        declared = {r.normalized for r in ctx.python.requirements}
        copied_sources: list[str] = []  # COPY sources seen so far (order matters)
        for ins in df.instructions:
            if ins.cmd in ("COPY", "ADD"):
                if "--from" not in ins.args:
                    toks = [
                        t for t in exec_or_shell(df.resolve(ins.args)) if not t.startswith("--")
                    ]
                    copied_sources += toks[:-1]
                continue
            if ins.cmd != "RUN":
                continue
            text = df.resolve(ins.args)
            for m in re.finditer(r"\bpip3?\s+install\s+([^&;|]+)", text):
                tokens = m.group(1).split()
                skip = False
                for tok in tokens:
                    if skip:
                        skip = False
                        continue
                    if tok in (
                        "-r",
                        "-c",
                        "-e",
                        "-i",
                        "--index-url",
                        "--extra-index-url",
                        "-f",
                        "--find-links",
                        "--target",
                        "-t",
                        "--prefix",
                    ):
                        skip = True
                        continue
                    if (
                        tok.startswith("-")
                        or tok.startswith((".", "/"))
                        or "$" in tok
                        or "://" in tok
                    ):
                        continue
                    req = parse_requirement_string(tok.strip("\"'"), df.path, ins.line, "main")
                    if not req:
                        continue
                    norm = req.normalized
                    if req.pinned and norm in pins and pins[norm].pinned != req.pinned:
                        p = pins[norm]
                        yield finding(
                            TL602,
                            fingerprint=f"{df.path}|{norm}|{req.pinned}",
                            message=f"The image installs `{req.name}=={req.pinned}`, but `{p.path}` pins `{p.name}=={p.pinned}`.",
                            evidence=[
                                ev(ctx, df.path, ins.line, f"installs {tok}"),
                                ev(ctx, p.path, p.line, f"pins {p.name}=={p.pinned}"),
                            ],
                            confidence=Confidence.HIGH,
                            fix=f"Install from the manifest (e.g. `pip install -r {p.path}`) or use `{p.pinned}` in the Dockerfile.",
                        )
                    elif (
                        ctx.python.has_dependency_manifest
                        and norm not in declared
                        and norm not in ("pip", "setuptools", "wheel", "uv", "poetry", "pipenv")
                    ):
                        yield finding(
                            TL602,
                            fingerprint=f"{df.path}|extra|{norm}",
                            message=f"The image installs `{req.name}`, which no project manifest declares; local environments will not have it.",
                            evidence=[ev(ctx, df.path, ins.line, f"installs {tok}")],
                            severity=Severity.LOW,
                            confidence=Confidence.MEDIUM,
                            fix=f"Declare `{req.name}` in the project's dependencies (or a deploy extra) so local and container environments match.",
                        )
            # Node: lockfile not copied before install
            if re.search(
                r"\b(?:npm (?:install|i|ci)|pnpm (?:install|i)|yarn(?: install)?)(?=\s*(?:$|&&|;|\|\||--))",
                text,
            ):
                for mgr, locks in ctx.node.lockfiles.items():
                    lock_names = {
                        lk.rsplit("/", 1)[-1]
                        for lk in locks
                        if posixpath.dirname(lk) == context_dir
                    }
                    if not lock_names:
                        continue
                    copies_lock = any(
                        src in (".", "./")
                        or src.rsplit("/", 1)[-1] in lock_names
                        or any(
                            re.fullmatch(glob_to_regex(src.rsplit("/", 1)[-1]), n)
                            for n in lock_names
                        )
                        for src in copied_sources
                    )
                    if not copies_lock:
                        lock = sorted(lock_names)[0]
                        yield finding(
                            TL603,
                            fingerprint=f"{df.path}|{mgr}",
                            message=f"`{df.path}` installs Node dependencies without copying `{lock}`, so the image resolves versions independently of the lockfile.",
                            evidence=[
                                ev(ctx, df.path, ins.line, f"RUN {ins.args[:80]}"),
                                ev(
                                    ctx,
                                    normalize(posixpath.join(context_dir, lock))
                                    if context_dir
                                    else lock,
                                    None,
                                    "committed lockfile",
                                ),
                            ],
                            fix=f"COPY `{lock}` alongside package.json before installing, and use a frozen install (`npm ci`, `pnpm install --frozen-lockfile`, `yarn install --immutable`).",
                        )
                    break

    def _cmd(self, ctx: RepoContext, df: Dockerfile, context_dir: str) -> Iterator[Finding]:
        # Only verify when the whole context is copied into WORKDIR, so container paths map to repo paths.
        copies_all = any(
            (toks := [t for t in exec_or_shell(df.resolve(i.args)) if not t.startswith("--")])
            and len(toks) >= 2
            and toks[0] in (".", "./")
            for i in df.of("COPY", "ADD")
            if "--from" not in i.args
        )
        if not copies_all:
            return
        builds = any(
            re.search(r"\b(build|compile|tsc|webpack|vite)\b", i.args) for i in df.of("RUN")
        )
        verifier = CommandVerifier(ctx)
        for ins in df.of("CMD", "ENTRYPOINT"):
            argv = exec_or_shell(df.resolve(ins.args))
            if argv[:2] in (["sh", "-c"], ["/bin/sh", "-c"], ["bash", "-c"]) and len(argv) >= 3:
                from ..parsers.shell import split_commands

                cmds = split_commands(argv[2])
            else:
                cmds = [argv]
            for cmd in cmds:
                if not cmd:
                    continue
                state = ShellState(cwd=context_dir)
                verdict = verifier.verify(cmd, state, "ci")
                if verdict.problem and verdict.problem.rule.id == "TL203":
                    if builds and any(
                        seg in verdict.problem.detail for seg in ("dist/", "build/", "out/")
                    ):
                        continue
                    yield finding(
                        TL604,
                        fingerprint=f"{df.path}|{' '.join(cmd)}",
                        message=f"`{df.path}` starts the container with `{' '.join(cmd)}`, but {verdict.problem.detail}.",
                        evidence=[ev(ctx, df.path, ins.line, f"{ins.cmd} {ins.args}")],
                        fix=verdict.problem.fix,
                    )

    def _compose(self, ctx: RepoContext) -> Iterator[Finding]:
        for cf in ctx.compose_files:
            for svc in cf.services.values():
                if svc.build_context is not None:
                    c = (
                        normalize(posixpath.join(cf.dir, svc.build_context))
                        if cf.dir
                        else normalize(svc.build_context)
                    )
                    if not svc.build_context.startswith(("http", "git@")) and not ctx.is_dir(c):
                        yield finding(
                            TL605,
                            fingerprint=f"{cf.path}|{svc.name}|context",
                            message=f"Service `{svc.name}` builds from `{svc.build_context}`, which does not exist.",
                            evidence=[
                                ev(
                                    ctx,
                                    cf.path,
                                    svc.build_line or svc.line,
                                    f"build context {svc.build_context}",
                                )
                            ],
                            fix="Fix the build context path.",
                        )
                    else:
                        dfile = svc.build_dockerfile or "Dockerfile"
                        dpath = normalize(posixpath.join(c, dfile)) if c else normalize(dfile)
                        if not ctx.exists(dpath):
                            yield finding(
                                TL605,
                                fingerprint=f"{cf.path}|{svc.name}|dockerfile",
                                message=f"Service `{svc.name}` builds with `{dpath}`, which does not exist.",
                                evidence=[
                                    ev(
                                        ctx,
                                        cf.path,
                                        svc.build_line or svc.line,
                                        f"dockerfile {dfile}",
                                    )
                                ],
                                fix="Fix `build.dockerfile` or add the Dockerfile.",
                            )
                for env_file, line in svc.env_files:
                    rel = (
                        normalize(posixpath.join(cf.dir, env_file))
                        if cf.dir
                        else normalize(env_file)
                    )
                    if ctx.exists(rel):
                        continue
                    has_example = any(
                        ex.path.startswith(rel)
                        or posixpath.dirname(ex.path) == posixpath.dirname(rel)
                        for ex in ctx.env_examples
                    )
                    if ctx.is_ignored(rel) and has_example:
                        continue  # intentionally local file created from the example
                    yield finding(
                        TL605,
                        fingerprint=f"{cf.path}|{svc.name}|env|{env_file}",
                        message=f"Service `{svc.name}` loads `{env_file}`, which is not in the repository"
                        + (
                            " and there is no example file to create it from."
                            if not has_example
                            else "."
                        ),
                        evidence=[ev(ctx, cf.path, line, f"env_file: {env_file}")],
                        severity=Severity.MEDIUM,
                        confidence=Confidence.MEDIUM,
                        fix=f"Commit an example (e.g. `{env_file}.example`) and document copying it, or mark the env_file as `required: false`.",
                    )
                for dep, line in svc.depends_on:
                    if dep not in cf.services and not any(
                        dep in o.services for o in ctx.compose_files if o is not cf
                    ):
                        yield finding(
                            TL605,
                            fingerprint=f"{cf.path}|{svc.name}|dep|{dep}",
                            message=f"Service `{svc.name}` depends on `{dep}`, which is not defined.",
                            evidence=[ev(ctx, cf.path, line, f"depends_on {dep}")],
                            fix=f"Define the `{dep}` service or remove it from depends_on.",
                        )
