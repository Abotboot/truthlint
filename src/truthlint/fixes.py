"""Turn fix suggestions into reviewable unified diffs, and apply them only on request.

Edits are validated against the current file content before they are applied:
if a file changed since the scan so that an edit no longer matches, the edit is
refused rather than guessed.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from pathlib import Path

from .models import Finding, TextEdit


class EditConflict(Exception):
    pass


@dataclass
class FilePatch:
    path: str
    before: str | None
    after: str

    @property
    def diff(self) -> str:
        a = (self.before or "").splitlines(keepends=True)
        b = self.after.splitlines(keepends=True)
        if a and not a[-1].endswith("\n"):
            a[-1] += "\n"
        if b and not b[-1].endswith("\n"):
            b[-1] += "\n"
        fromfile = "/dev/null" if self.before is None else f"a/{self.path}"
        return "".join(difflib.unified_diff(a, b, fromfile=fromfile, tofile=f"b/{self.path}"))


def _resolve_inside(root: Path, rel: str) -> Path:
    p = (root / rel).resolve()
    p.relative_to(root.resolve())  # raises ValueError if the edit escapes the repo
    return p


def apply_edit(text: str | None, edit: TextEdit) -> str:
    if edit.kind == "create":
        if text is not None:
            raise EditConflict(f"{edit.path} already exists")
        return edit.new if edit.new.endswith("\n") else edit.new + "\n"
    if text is None:
        raise EditConflict(f"{edit.path} does not exist")
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    trailing = text.endswith(("\n", "\r"))
    if edit.kind == "append":
        if any(line.strip() == edit.new.strip() for line in lines):
            return text  # already present: idempotent
        lines.append(edit.new)
        return newline.join(lines) + newline
    # replace
    idx = None
    if edit.line and 1 <= edit.line <= len(lines) and edit.old in lines[edit.line - 1]:
        idx = edit.line - 1
    else:
        hits = [i for i, line in enumerate(lines) if edit.old in line]
        if len(hits) == 1:
            idx = hits[0]
    if idx is None:
        raise EditConflict(
            f"{edit.path}:{edit.line}: expected text {edit.old!r} not found (file changed since the scan?)"
        )
    if edit.new == "" and lines[idx].strip() == edit.old.strip():
        del lines[idx]
    else:
        lines[idx] = lines[idx].replace(edit.old, edit.new, 1)
    out = newline.join(lines)
    return out + newline if trailing or not out else out


def build_patches(root: Path, findings: list[Finding]) -> tuple[list[FilePatch], list[str]]:
    """Combine all automatic edits into one patch per file. Returns (patches, errors)."""
    current: dict[str, str | None] = {}
    original: dict[str, str | None] = {}
    errors: list[str] = []
    for f in findings:
        for edit in f.fix.edits:
            if edit.path not in current:
                try:
                    p = _resolve_inside(root, edit.path)
                except ValueError:
                    errors.append(f"{f.id}: refusing edit outside the repository ({edit.path})")
                    continue
                try:
                    # bytes -> str keeps the file's own line endings intact
                    text = p.read_bytes().decode("utf-8") if p.is_file() else None
                except UnicodeDecodeError:
                    errors.append(f"{f.id}: {edit.path} is not UTF-8; not editing it")
                    continue
                current[edit.path] = original[edit.path] = text
            try:
                current[edit.path] = apply_edit(current[edit.path], edit)
            except EditConflict as exc:
                errors.append(f"{f.id}: {exc}")
    patches = [
        FilePatch(path, original[path], after)
        for path, after in current.items()
        if after is not None and after != original[path]
    ]
    return patches, errors


def finding_patches(root: Path, finding: Finding) -> tuple[list[FilePatch], list[str]]:
    return build_patches(root, [finding])


def write_patch(patches: list[FilePatch]) -> str:
    return "".join(p.diff for p in patches)


def apply_finding(root: Path, finding: Finding) -> list[str]:
    """Apply one finding's edits to disk. Returns the changed paths. Caller must have user consent."""
    patches, errors = build_patches(root, [finding])
    if errors:
        raise EditConflict("; ".join(errors))
    changed = []
    for p in patches:
        target = _resolve_inside(root, p.path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "w", encoding="utf-8", newline="") as fh:
            fh.write(p.after)
        changed.append(p.path)
    return changed
