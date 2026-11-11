"""Version specifier handling for Python (PEP 440 / Poetry) and Node (semver ranges).

Only the subset needed to answer "does this declared constraint allow runtime
X.Y?" is implemented, which keeps truthlint dependency-free and offline.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

V3 = tuple[int, int, int]

PY_MINORS: list[tuple[int, int]] = [(2, 7)] + [(3, m) for m in range(0, 20)]

_NUM = re.compile(r"^v?(\d+)(?:\.(\d+|\*|x|X))?(?:\.(\d+|\*|x|X))?")


def parse_numeric(text: str) -> tuple[int, ...] | None:
    """'3.12.1' -> (3, 12, 1); 'v20' -> (20,); '3.10-slim' -> (3, 10)."""
    m = _NUM.match(text.strip())
    if not m:
        return None
    parts: list[int] = []
    for g in m.groups():
        if g is None or not g.isdigit():
            break
        parts.append(int(g))
    return tuple(parts) or None


def pad(v: tuple[int, ...]) -> V3:
    return ((*tuple(v), 0, 0, 0))[:3]  # type: ignore[return-value]


def fmt_minor(v: tuple[int, ...]) -> str:
    return ".".join(str(x) for x in v[:2])


# --------------------------------------------------------------------------- Python


@dataclass(frozen=True)
class _Clause:
    op: str
    version: tuple[int, ...]
    wildcard: bool = False

    def contains(self, v: V3) -> bool:
        spec = self.version
        if self.op in ("==", "===") and self.wildcard:
            return v[: len(spec)] == spec
        if self.op == "!=" and self.wildcard:
            return v[: len(spec)] != spec
        p = pad(spec)
        if self.op in ("==", "==="):
            return v == p
        if self.op == "!=":
            return v != p
        if self.op == ">=":
            return v >= p
        if self.op == ">":
            return v > p
        if self.op == "<=":
            return v <= p
        if self.op == "<":
            return v < p
        return True


def _expand_python_clause(op: str, ver: tuple[int, ...], wildcard: bool) -> list[_Clause]:
    if op == "~=":
        if len(ver) >= 3:
            return [_Clause(">=", ver), _Clause("<", (ver[0], ver[1] + 1))]
        return [_Clause(">=", ver), _Clause("<", (ver[0] + 1,))]
    if op == "^":
        if ver[0] > 0 or len(ver) == 1:
            return [_Clause(">=", ver), _Clause("<", (ver[0] + 1,))]
        return [_Clause(">=", ver), _Clause("<", (0, ver[1] + 1))]
    if op == "~":
        if len(ver) == 1:
            return [_Clause(">=", ver), _Clause("<", (ver[0] + 1,))]
        return [_Clause(">=", ver), _Clause("<", (ver[0], ver[1] + 1))]
    if op == "" and not wildcard:
        # Poetry: bare "3.10" means ==3.10.* semantics in practice
        return [_Clause("==", ver, wildcard=len(ver) < 3)]
    if op == "":
        op = "=="
    return [_Clause(op, ver, wildcard)]


_PY_CLAUSE = re.compile(r"^(===|==|!=|~=|>=|<=|>|<|\^|~)?\s*v?(\d+(?:\.\d+)*)(\.\*)?$")


@dataclass(frozen=True)
class PySpec:
    raw: str
    alternatives: tuple[tuple[_Clause, ...], ...]

    @classmethod
    def parse(cls, raw: str) -> PySpec | None:
        text = raw.strip().strip("\"'")
        if not text:
            return None
        if text == "*":
            return cls(raw, ((),))
        alts: list[tuple[_Clause, ...]] = []
        for alt in text.split("||"):
            clauses: list[_Clause] = []
            alt = re.sub(r"(===|==|!=|~=|>=|<=|>|<|\^|~)\s+", r"\1", alt.strip())
            for piece in re.split(r"[,\s]+(?=[<>=!~^\d])", alt):
                piece = piece.strip().rstrip(",").strip()
                if not piece:
                    continue
                m = _PY_CLAUSE.match(piece)
                if not m:
                    return None
                op, ver_s, star = m.group(1) or "", m.group(2), m.group(3)
                ver = tuple(int(x) for x in ver_s.split("."))
                clauses.extend(_expand_python_clause(op, ver, bool(star)))
            alts.append(tuple(clauses))
        return cls(raw, tuple(alts))

    def contains(self, v: tuple[int, ...]) -> bool:
        vv = pad(v)
        return any(all(c.contains(vv) for c in alt) for alt in self.alternatives)

    def allows_minor(self, minor: tuple[int, ...]) -> bool:
        major, mn = minor[0], (minor[1] if len(minor) > 1 else 0)
        if len(minor) >= 3:
            return self.contains(minor)
        return any(self.contains((major, mn, p)) for p in range(0, 40))

    def min_minor(self) -> tuple[int, int] | None:
        for minor in PY_MINORS:
            if self.allows_minor(minor):
                return minor
        return None

    def allowed_minors(self) -> list[tuple[int, int]]:
        return [m for m in PY_MINORS if self.allows_minor(m)]


# --------------------------------------------------------------------------- Node

NODE_CODENAMES = {
    "argon": 4,
    "boron": 6,
    "carbon": 8,
    "dubnium": 10,
    "erbium": 12,
    "fermium": 14,
    "gallium": 16,
    "hydrogen": 18,
    "iron": 20,
    "jod": 22,
    "krypton": 24,
}

_NODE_CMP = re.compile(
    r"^(\^|~>?|>=|<=|>|<|=)?\s*v?(\d+|x|X|\*)(?:\.(\d+|x|X|\*))?(?:\.(\d+|x|X|\*))?(?:[-+][0-9A-Za-z.-]+)?$"
)


def _node_comparators(token: str) -> list[_Clause] | None:
    m = _NODE_CMP.match(token)
    if not m:
        return None
    op = m.group(1) or ""
    nums: list[int] = []
    for g in m.groups()[1:]:
        if g is None or not g.isdigit():
            break
        nums.append(int(g))
    n = len(nums)
    if op in ("", "="):
        if n == 0:
            return []
        if n == 1:
            return [_Clause(">=", (nums[0], 0, 0)), _Clause("<", (nums[0] + 1, 0, 0))]
        if n == 2:
            return [_Clause(">=", (nums[0], nums[1], 0)), _Clause("<", (nums[0], nums[1] + 1, 0))]
        return [_Clause("==", tuple(nums))]
    if op.startswith("~"):
        if n <= 1:
            return _node_comparators(str(nums[0])) if n else []
        return [_Clause(">=", pad(tuple(nums))), _Clause("<", (nums[0], nums[1] + 1, 0))]
    if op == "^":
        if n == 0:
            return []
        v = pad(tuple(nums))
        if v[0] > 0 or n == 1:
            return [_Clause(">=", v), _Clause("<", (v[0] + 1, 0, 0))]
        if v[1] > 0 or n == 2:
            return [_Clause(">=", v), _Clause("<", (0, v[1] + 1, 0))]
        return [_Clause(">=", v), _Clause("<", (0, 0, v[2] + 1))]
    if n == 0:
        return []
    if op == ">" and n < 3:
        bumped = (nums[0] + 1, 0, 0) if n == 1 else (nums[0], nums[1] + 1, 0)
        return [_Clause(">=", bumped)]
    if op == "<=" and n < 3:
        bumped = (nums[0] + 1, 0, 0) if n == 1 else (nums[0], nums[1] + 1, 0)
        return [_Clause("<", bumped)]
    return [_Clause(op, pad(tuple(nums)))]


@dataclass(frozen=True)
class NodeRange:
    raw: str
    alternatives: tuple[tuple[_Clause, ...], ...]

    @classmethod
    def parse(cls, raw: str) -> NodeRange | None:
        text = raw.strip().strip("\"'")
        if not text:
            return None
        if text.lower().startswith("lts/"):
            code = text.split("/", 1)[1].lower()
            if code in NODE_CODENAMES:
                text = str(NODE_CODENAMES[code])
            else:
                return None
        alts: list[tuple[_Clause, ...]] = []
        for alt in text.split("||"):
            alt = alt.strip()
            hyphen = re.match(r"^(\S+)\s+-\s+(\S+)$", alt)
            clauses: list[_Clause] = []
            if hyphen:
                lo = _node_comparators(">=" + hyphen.group(1))
                hi_nums = parse_numeric(hyphen.group(2))
                if lo is None or hi_nums is None:
                    return None
                clauses.extend(lo)
                if len(hi_nums) == 3:
                    clauses.append(_Clause("<=", hi_nums))
                else:
                    hi = _node_comparators("<=" + hyphen.group(2))
                    if hi is None:
                        return None
                    clauses.extend(hi)
            else:
                # join operators separated from versions by spaces: ">= 18" -> ">=18"
                alt = re.sub(r"(>=|<=|>|<|=|\^|~)\s+", r"\1", alt)
                for tok in alt.split():
                    comps = _node_comparators(tok)
                    if comps is None:
                        return None
                    clauses.extend(comps)
            alts.append(tuple(clauses))
        return cls(raw, tuple(alts))

    def contains(self, v: tuple[int, ...]) -> bool:
        vv = pad(v)
        return any(all(c.contains(vv) for c in alt) for alt in self.alternatives)

    def allows_major(self, major: int) -> bool:
        return any(
            self.contains((major, minor, patch)) for minor in range(0, 41) for patch in (0, 99)
        )

    def allows(self, v: tuple[int, ...]) -> bool:
        if len(v) >= 3:
            return self.contains(v)
        if len(v) == 2:
            return any(self.contains((v[0], v[1], p)) for p in (0, 99))
        return self.allows_major(v[0])

    def min_major(self) -> int | None:
        for major in range(0, 40):
            if self.allows_major(major):
                return major
        return None
