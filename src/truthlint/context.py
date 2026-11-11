"""Repository discovery and the shared, lazily-parsed view every rule works from."""

from __future__ import annotations

import os
import posixpath
from functools import cached_property
from pathlib import Path

from .config import TraceConfig
from .ignore import IgnoreMatcher, parse_rules
from .models import ScanNote
from .parsers.ci import CIConfig, parse_github_workflow, parse_gitlab_ci
from .parsers.compose import ComposeFile, is_compose_file, parse_compose
from .parsers.dockerfile import Dockerfile, is_dockerfile, parse_dockerfile
from .parsers.envfile import EnvExample, is_env_example, parse_env_example
from .parsers.makefile import Makefile, is_makefile, parse_makefile
from .parsers.markdown import MarkdownDoc, parse_markdown
from .parsers.node_meta import LOCKFILES, NodeMeta, parse_package_json
from .parsers.python_meta import PythonMeta, build_python_meta
from .parsers.source import (
    JS_EXT,
    OTHER_ENV_EXT,
    PY_EXT,
    EnvRef,
    JsFileInfo,
    PyFileInfo,
    analyze_js,
    analyze_other_env,
    analyze_python,
)

ALWAYS_SKIPPED_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".tox",
    ".nox",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "site-packages",
    ".gradle",
    ".terraform",
    "bower_components",
    ".next",
    ".nuxt",
    ".svelte-kit",
    ".turbo",
    ".parcel-cache",
    ".eggs",
}

DOC_EXCLUDE_PREFIXES = (
    "changelog",
    "changes",
    "history",
    "news",
    "release",
    "code_of_conduct",
    "license",
    "security",
)

# Generated-output directories: a missing path under these is usually a build artefact.
GENERATED_DIRS = {
    "dist",
    "build",
    "out",
    "lib",
    "target",
    ".next",
    "coverage",
    "public/build",
    "site",
    "_build",
    "obj",
}


class RepoContext:
    def __init__(
        self,
        root: Path,
        files: list[str],
        dirs: set[str],
        gitignore: IgnoreMatcher,
        config: TraceConfig,
        deep: bool = False,
        notes: list[ScanNote] | None = None,
    ) -> None:
        self.root = root
        self.files = files
        self.file_set = set(files)
        self.dirs = dirs
        self.gitignore = gitignore
        self.config = config
        self.deep = deep
        self.notes: list[ScanNote] = notes or []
        self._text: dict[str, str | None] = {}
        self._lower_index: dict[str, list[str]] | None = None

    # ------------------------------------------------------------------ discovery
    @classmethod
    def discover(
        cls,
        root: Path,
        config: TraceConfig,
        extra_excludes: list[str] | None = None,
        respect_gitignore: bool = True,
        deep: bool = False,
    ) -> RepoContext:
        root = root.resolve()
        gitignore = IgnoreMatcher()
        user = IgnoreMatcher(parse_rules("\n".join([*config.exclude, *(extra_excludes or [])])))
        notes: list[ScanNote] = []
        info_exclude = root / ".git" / "info" / "exclude"
        if respect_gitignore and info_exclude.is_file():
            gitignore.add(parse_rules(_safe_read(info_exclude) or ""))
        files: list[str] = []
        dirs: set[str] = set()
        for current, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
            rel_dir = Path(current).relative_to(root).as_posix()
            rel_dir = "" if rel_dir == "." else rel_dir
            if respect_gitignore and ".gitignore" in filenames:
                gitignore.add(
                    parse_rules(_safe_read(Path(current) / ".gitignore") or "", base=rel_dir)
                )
            kept = []
            for d in sorted(dirnames):
                rel = posixpath.join(rel_dir, d) if rel_dir else d
                if d in ALWAYS_SKIPPED_DIRS or os.path.islink(os.path.join(current, d)):
                    continue
                if gitignore._match_one(rel, True) or user._match_one(rel, True):
                    continue
                kept.append(d)
                dirs.add(rel)
            dirnames[:] = kept
            for f in sorted(filenames):
                rel = posixpath.join(rel_dir, f) if rel_dir else f
                full = os.path.join(current, f)
                if os.path.islink(full) and not _inside(Path(full), root):
                    continue
                if gitignore._match_one(rel, False) or user._match_one(rel, False):
                    continue
                files.append(rel)
                if len(files) >= config.max_files:
                    notes.append(
                        ScanNote(
                            path=".", message=f"stopped after {config.max_files} files (max_files)"
                        )
                    )
                    return cls(root, files, dirs, gitignore, config, deep, notes)
        return cls(root, files, dirs, gitignore, config, deep, notes)

    # ------------------------------------------------------------------ file access
    def note(self, path: str, message: str) -> None:
        if not any(n.path == path and n.message == message for n in self.notes):
            self.notes.append(ScanNote(path=path, message=message))

    def read(self, rel: str) -> str | None:
        rel = normalize(rel)
        if rel in self._text:
            return self._text[rel]
        text = None
        if rel is not None and not rel.startswith(".."):
            path = self.root / rel
            try:
                if path.is_file() and _inside(path, self.root):
                    if path.stat().st_size > self.config.max_file_size:
                        self.note(rel, f"skipped: larger than {self.config.max_file_size} bytes")
                    else:
                        data = path.read_bytes()
                        if b"\x00" in data[:8192]:
                            text = None
                        else:
                            text = data.decode("utf-8", errors="replace")
            except OSError as exc:
                self.note(rel, f"unreadable: {exc.strerror or exc}")
        self._text[rel] = text
        return text

    def exists(self, rel: str) -> bool:
        rel = normalize(rel)
        if not rel or rel == ".":
            return True
        if rel.startswith("../"):
            return False  # outside the repository: cannot verify
        if rel in self.file_set or rel in self.dirs:
            return True
        # Not in the scanned set (e.g. gitignored or excluded): check the disk, but
        # case-exactly so results match case-sensitive filesystems (Linux, GitHub).
        return self._exists_exact(rel)

    def _exists_exact(self, rel: str) -> bool:
        current = self.root
        for part in rel.split("/"):
            try:
                if part not in os.listdir(current):
                    return False
            except OSError:
                return False
            current = current / part
        return _inside(current, self.root)

    def is_dir(self, rel: str) -> bool:
        rel = normalize(rel)
        if not rel or rel == ".":
            return True
        p = self.root / rel
        return rel in self.dirs or (self._exists_exact(rel) and p.is_dir())

    def is_ignored(self, rel: str, is_dir: bool = False) -> bool:
        return self.gitignore.is_ignored(normalize(rel), is_dir)

    def looks_generated(self, rel: str) -> bool:
        rel = normalize(rel)
        if self.is_ignored(rel) or self.is_ignored(rel, True):
            return True
        first = rel.split("/", 1)[0]
        return first in GENERATED_DIRS or any(rel.startswith(g + "/") for g in GENERATED_DIRS)

    def by_basename(self, name: str) -> list[str]:
        if self._lower_index is None:
            idx: dict[str, list[str]] = {}
            for f in self.files:
                idx.setdefault(f.rsplit("/", 1)[-1].lower(), []).append(f)
            self._lower_index = idx
        return self._lower_index.get(name.lower(), [])

    def files_with_ext(self, exts: tuple[str, ...]) -> list[str]:
        return [f for f in self.files if f.lower().endswith(exts)]

    # ------------------------------------------------------------------ parsed artefacts
    @cached_property
    def docs(self) -> list[MarkdownDoc]:
        out = []
        for f in self.files:
            low = f.lower()
            if not low.endswith((".md", ".markdown", ".mdx")):
                continue
            name = low.rsplit("/", 1)[-1]
            if name.startswith(DOC_EXCLUDE_PREFIXES):
                continue
            depth = f.count("/")
            in_docs = low.startswith(("docs/", "doc/", ".github/"))
            # outside deep mode: root docs, docs/ and READMEs of top-level packages only
            nested_readme = name.startswith("readme") and depth <= 2
            if not self.deep and depth > 0 and not in_docs and not nested_readme:
                continue
            text = self.read(f)
            if text is not None:
                out.append(parse_markdown(text, f))
        out.sort(
            key=lambda d: (
                0 if d.path.lower().startswith("readme") else 1,
                d.path.count("/"),
                d.path,
            )
        )
        return out

    @cached_property
    def readme(self) -> MarkdownDoc | None:
        for d in self.docs:
            if "/" not in d.path and d.path.lower().startswith("readme"):
                return d
        return None

    @cached_property
    def python(self) -> PythonMeta:
        meta = build_python_meta(self.files, self.read)
        for path, msg in meta.errors:
            self.note(path, msg)
        return meta

    @cached_property
    def node(self) -> NodeMeta:
        meta = NodeMeta()
        for f in self.files:
            name = f.rsplit("/", 1)[-1]
            if name == "package.json":
                text = self.read(f)
                if text is not None:
                    meta.packages.append(parse_package_json(text, f))
            if name in LOCKFILES:
                meta.lockfiles.setdefault(LOCKFILES[name], []).append(f)
        return meta

    @cached_property
    def dockerfiles(self) -> list[Dockerfile]:
        out = []
        for f in self.files:
            if is_dockerfile(f):
                text = self.read(f)
                if text is not None:
                    out.append(parse_dockerfile(text, f))
        return out

    @cached_property
    def compose_files(self) -> list[ComposeFile]:
        out = []
        for f in self.files:
            if is_compose_file(f):
                text = self.read(f)
                if text is not None:
                    cf = parse_compose(text, f)
                    if cf.error:
                        self.note(f, cf.error)
                    out.append(cf)
        return out

    @cached_property
    def ci(self) -> list[CIConfig]:
        out = []
        for f in self.files:
            low = f.lower()
            if low.startswith(".github/workflows/") and low.endswith((".yml", ".yaml")):
                text = self.read(f)
                if text is not None:
                    out.append(parse_github_workflow(text, f))
            elif low == ".gitlab-ci.yml":
                text = self.read(f)
                if text is not None:
                    out.append(parse_gitlab_ci(text, f))
        for c in out:
            if c.error:
                self.note(c.path, c.error)
        return out

    @cached_property
    def makefiles(self) -> list[Makefile]:
        out = []
        for f in self.files:
            if is_makefile(f):
                text = self.read(f)
                if text is not None:
                    out.append(parse_makefile(text, f))
        return out

    def makefile_in(self, d: str) -> Makefile | None:
        for mk in self.makefiles:
            if mk.dir == d and mk.path.rsplit("/", 1)[-1] in (
                "Makefile",
                "makefile",
                "GNUmakefile",
            ):
                return mk
        return None

    @cached_property
    def env_examples(self) -> list[EnvExample]:
        out = []
        for f in self.files:
            if is_env_example(f):
                text = self.read(f)
                if text is not None:
                    out.append(parse_env_example(text, f))
        return out

    @cached_property
    def python_files(self) -> list[PyFileInfo]:
        out = []
        for f in self.files_with_ext(PY_EXT):
            text = self.read(f)
            if text is None:
                continue
            info = analyze_python(text, f)
            if info.syntax_error:
                self.note(
                    f,
                    f"could not parse Python ({info.syntax_error}); imports/env usage not analysed",
                )
            out.append(info)
        return out

    @cached_property
    def js_files(self) -> list[JsFileInfo]:
        out = []
        for f in self.files_with_ext(JS_EXT):
            low = f.lower()
            if low.endswith((".min.js", ".bundle.js")) or "/vendor/" in low:
                continue
            text = self.read(f)
            if text is not None:
                out.append(analyze_js(text, f))
        return out

    @cached_property
    def env_refs(self) -> list[EnvRef]:
        refs: list[EnvRef] = []
        for info in self.python_files:
            refs += info.env_refs
        for js in self.js_files:
            refs += js.env_refs
        for f in self.files_with_ext(OTHER_ENV_EXT):
            text = self.read(f)
            if text is not None:
                refs += analyze_other_env(text, f)
        return refs

    @cached_property
    def local_python_modules(self) -> set[str]:
        """Every name importable from inside the repository (any layout)."""
        names: set[str] = set()
        for f in self.files:
            if f.endswith((".py", ".pyi", ".so", ".pyd")):
                parts = f.split("/")
                names.add(parts[-1].split(".", 1)[0])
                names.update(p for p in parts[:-1])
        return names


def normalize(rel: str) -> str:
    rel = rel.replace("\\", "/").strip()
    if rel.startswith("./"):
        rel = rel[2:]
    if not rel:
        return ""
    norm = posixpath.normpath(rel)
    return "" if norm == "." else norm


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root)
        return True
    except (ValueError, OSError):
        return False


def _safe_read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
