"""Minimal .env / .env.example reader (keys + line numbers; values are never reported)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_.-]*)\s*=")
_COMMENTED = re.compile(r"^\s*#\s*(?:export\s+)?([A-Z_][A-Z0-9_]*)\s*=")

EXAMPLE_NAMES = re.compile(
    r"^(?:\.env\.(?:[\w-]+\.)?(?:example|sample|template|dist|defaults|tmpl)|"
    r"(?:[\w-]+\.)?env\.(?:example|sample|template)|example\.env|sample\.env|\.env-(?:example|sample|template))$",
    re.I,
)


@dataclass
class EnvExample:
    path: str
    keys: dict[str, int] = field(default_factory=dict)  # key -> line
    commented_keys: dict[str, int] = field(
        default_factory=dict
    )  # "# KEY=..." documented but disabled


def is_env_example(path: str) -> bool:
    return bool(EXAMPLE_NAMES.match(path.rsplit("/", 1)[-1]))


def parse_env_example(text: str, path: str) -> EnvExample:
    ex = EnvExample(path)
    for i, line in enumerate(text.splitlines(), start=1):
        m = _LINE.match(line)
        if m:
            ex.keys.setdefault(m.group(1), i)
            continue
        c = _COMMENTED.match(line)
        if c:
            ex.commented_keys.setdefault(c.group(1), i)
    return ex
