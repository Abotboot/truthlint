"""Helpers for recovering line numbers from formats whose parsers drop them."""

from __future__ import annotations

import re


def find_line(text: str, pattern: str | re.Pattern[str], start: int = 1) -> int | None:
    """First 1-based line (>= start) whose text matches ``pattern`` (regex search)."""
    rx = re.compile(pattern) if isinstance(pattern, str) else pattern
    for i, line in enumerate(text.splitlines(), start=1):
        if i >= start and rx.search(line):
            return i
    return None


def find_literal(text: str, needle: str, start: int = 1) -> int | None:
    for i, line in enumerate(text.splitlines(), start=1):
        if i >= start and needle in line:
            return i
    return None


def toml_section_line(text: str, section: str) -> int | None:
    rx = re.compile(
        r"^\s*\[\[?\s*" + re.escape(section).replace(r"\.", r"\s*\.\s*") + r"\s*\]\]?\s*(#.*)?$"
    )
    return find_line(text, rx)


def toml_key_line(text: str, section: str | None, key: str) -> int | None:
    """Line of ``key = ...`` inside ``[section]`` (or top-level when section is None)."""
    lines = text.splitlines()
    current: str | None = None
    key_rx = re.compile(r"^\s*[\"']?" + re.escape(key) + r"[\"']?\s*=")
    header = re.compile(r"^\s*\[\[?\s*([^\]]+?)\s*\]\]?\s*(#.*)?$")
    for i, line in enumerate(lines, start=1):
        hm = header.match(line)
        if hm:
            current = re.sub(r"\s*\.\s*", ".", hm.group(1)).replace('"', "").replace("'", "")
            continue
        if current == section and key_rx.match(line):
            return i
    return None


def toml_value_line(text: str, section: str | None, key: str, value: str) -> int | None:
    """Line where ``value`` appears within the array/table assigned to ``key``."""
    start = toml_key_line(text, section, key)
    if start is None:
        return None
    lines = text.splitlines()
    for i in range(start - 1, min(len(lines), start + 400)):
        if value in lines[i]:
            return i + 1
        if i > start - 1 and re.match(r"^\s*(\[|[A-Za-z0-9_\"'-]+\s*=)", lines[i]):
            break
    return start


def json_key_line(text: str, key: str, after: str | None = None) -> int | None:
    start = 1
    if after is not None:
        found = find_line(text, r'"' + re.escape(after) + r'"\s*:')
        if found is None:
            return None
        start = found
    return find_line(text, r'"' + re.escape(key) + r'"\s*:', start=start)


def excerpt(text: str | None, line: int | None, width: int = 160) -> str | None:
    if text is None or line is None:
        return None
    lines = text.splitlines()
    if 1 <= line <= len(lines):
        s = lines[line - 1].strip()
        return s if len(s) <= width else s[: width - 1] + "…"
    return None
