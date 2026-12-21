"""Read an immutable UTF-8 source snapshot directly from a Git commit."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class SourceTreeSnapshot:
    files: dict[str, str]
    unreadable_files: tuple[str, ...] = ()


def load_git_source_tree(repository: str | Path, commit: str) -> SourceTreeSnapshot:
    root = Path(repository)
    listing = subprocess.run(
        ["git", "-C", str(root), "ls-tree", "-r", "-z", "--name-only", commit],
        check=True,
        capture_output=True,
    ).stdout
    paths = [value.decode("utf-8") for value in listing.split(b"\0") if value]
    files: dict[str, str] = {}
    unreadable: list[str] = []
    for path in sorted(paths):
        content = subprocess.run(
            ["git", "-C", str(root), "show", f"{commit}:{path}"],
            check=True,
            capture_output=True,
        ).stdout
        try:
            files[path] = content.decode("utf-8")
        except UnicodeDecodeError:
            unreadable.append(path)
    return SourceTreeSnapshot(files=files, unreadable_files=tuple(unreadable))
