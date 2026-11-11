"""A self-contained implementation of .gitignore / .dockerignore matching.

truthlint deliberately does not shell out to ``git``: a repository's own
``.git/config`` can make git execute commands (e.g. ``core.fsmonitor``), and
truthlint promises never to execute anything from the repository it inspects.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache


@lru_cache(maxsize=4096)
def glob_to_regex(pattern: str) -> str:
    """Translate a gitignore-style glob into a regex matching a posix path."""
    out: list[str] = []
    i = 0
    n = len(pattern)
    while i < n:
        c = pattern[i]
        if c == "*":
            if pattern.startswith("**/", i):
                out.append("(?:.*/)?")
                i += 3
                continue
            if pattern.startswith("**", i):
                out.append(".*")
                i += 2
                continue
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "[":
            j = pattern.find("]", i + 1)
            if j == -1:
                out.append(re.escape(c))
            else:
                body = pattern[i + 1 : j]
                if body.startswith("!"):
                    body = "^" + body[1:]
                out.append("[" + body.replace("\\", "\\\\") + "]")
                i = j
        elif c == "\\" and i + 1 < n:
            i += 1
            out.append(re.escape(pattern[i]))
        else:
            out.append(re.escape(c))
        i += 1
    return "".join(out)


@dataclass(frozen=True)
class IgnoreRule:
    regex: re.Pattern[str]
    negate: bool
    dir_only: bool
    anchored: bool
    base: str  # posix dir the rule file lives in ("" for root)

    def matches(self, rel: str, is_dir: bool) -> bool:
        if self.dir_only and not is_dir:
            return False
        if self.base:
            if not rel.startswith(self.base + "/"):
                return False
            rel = rel[len(self.base) + 1 :]
        target = rel if self.anchored else rel.rsplit("/", 1)[-1]
        return self.regex.fullmatch(target) is not None


def parse_rules(text: str, base: str = "", force_anchored: bool = False) -> list[IgnoreRule]:
    rules: list[IgnoreRule] = []
    for raw in text.splitlines():
        line = raw.rstrip("\n\r")
        # trailing spaces are ignored unless escaped
        if not line.endswith("\\ "):
            line = line.rstrip()
        if not line or line.startswith("#"):
            continue
        negate = False
        if line.startswith("!"):
            negate = True
            line = line[1:]
        elif line.startswith("\\!") or line.startswith("\\#"):
            line = line[1:]
        dir_only = line.endswith("/")
        line = line.rstrip("/")
        if not line:
            continue
        anchored = force_anchored or "/" in line
        line = line.lstrip("/")
        if line.startswith("./"):
            line = line[2:]
        try:
            regex = re.compile(glob_to_regex(line))
        except re.error:
            continue
        rules.append(IgnoreRule(regex, negate, dir_only, anchored, base))
    return rules


@dataclass
class IgnoreMatcher:
    """Evaluates rules with git semantics: last matching rule wins, and a path
    inside an ignored directory stays ignored."""

    rules: list[IgnoreRule] = field(default_factory=list)

    def add(self, rules: list[IgnoreRule]) -> None:
        self.rules.extend(rules)

    def _match_one(self, rel: str, is_dir: bool) -> bool:
        ignored = False
        for rule in self.rules:
            if rule.matches(rel, is_dir):
                ignored = not rule.negate
        return ignored

    def is_ignored(self, rel: str, is_dir: bool = False) -> bool:
        rel = rel.strip("/")
        if not rel or not self.rules:
            return False
        parts = rel.split("/")
        for i in range(1, len(parts)):
            if self._match_one("/".join(parts[:i]), True):
                return True
        return self._match_one(rel, is_dir)
