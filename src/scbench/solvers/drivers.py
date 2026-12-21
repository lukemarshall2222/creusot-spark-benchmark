"""Deterministic Why3 Solver_Driver import-closure hashing."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path

from pydantic import Field, model_validator

from scbench.core import Hash, StrictModel, Unavailable, canonical_payload_bytes, content_hash

DRIVER_BUNDLE_HASH_DOMAIN = "why3-driver-bundle-v1"
_IMPORT_PATTERN = re.compile(
    r"^\s*(?:import|include)\s+(?:\"([^\"]+)\"|'([^']+)'|([^\s#]+))",
    re.MULTILINE,
)


class DriverFile(StrictModel):
    path: str = Field(min_length=1)
    content_hash: Hash
    imports: tuple[str, ...]


class DriverBundleResolution(StrictModel):
    driver_name: str = Field(min_length=1)
    root_path: str | None = None
    files: tuple[DriverFile, ...] = ()
    bundle_hash: Unavailable[Hash]
    unresolved_imports: tuple[str, ...] = ()

    @model_validator(mode="after")
    def missing_imports_preclude_hash(self):
        if self.unresolved_imports and self.bundle_hash.state == "value":
            raise ValueError("unresolved driver imports preclude a bundle hash")
        return self


def _bytes_hash(payload: bytes) -> Hash:
    return Hash.from_hex(hashlib.sha256(payload).hexdigest())


def hash_driver_graph(
    *,
    driver_name: str,
    root: str,
    files: Mapping[str, bytes],
    imports: Mapping[str, Iterable[str]],
) -> DriverBundleResolution:
    """Hash one reachable graph, visiting files once and preserving cycles as edges."""

    visited: set[str] = set()
    unresolved: set[str] = set()
    stack = [root]
    records: dict[str, DriverFile] = {}
    while stack:
        path = stack.pop()
        if path in visited:
            continue
        visited.add(path)
        payload = files.get(path)
        if payload is None:
            unresolved.add(path)
            continue
        dependencies = tuple(sorted(set(imports.get(path, ()))))
        records[path] = DriverFile(
            path=path,
            content_hash=_bytes_hash(payload),
            imports=dependencies,
        )
        stack.extend(reversed(dependencies))

    ordered = tuple(records[path] for path in sorted(records))
    if unresolved:
        return DriverBundleResolution(
            driver_name=driver_name,
            root_path=root,
            files=ordered,
            bundle_hash=Unavailable.unavailable(
                "unresolved-driver-import",
                ", ".join(sorted(unresolved)),
            ),
            unresolved_imports=tuple(sorted(unresolved)),
        )
    payload = [record.model_dump(mode="json") for record in ordered]
    digest = Hash.from_hex(
        content_hash(DRIVER_BUNDLE_HASH_DOMAIN, canonical_payload_bytes(payload))
    )
    return DriverBundleResolution(
        driver_name=driver_name,
        root_path=root,
        files=ordered,
        bundle_hash=Unavailable.with_value(digest),
    )


def parse_driver_imports(payload: bytes) -> tuple[str, ...]:
    text = payload.decode("utf-8", errors="strict")
    return tuple(
        match.group(1) or match.group(2) or match.group(3)
        for match in _IMPORT_PATTERN.finditer(text)
    )


def _resolve_import(
    imported: str,
    *,
    importer: Path,
    search_paths: Sequence[Path],
) -> Path | None:
    candidates = [importer.parent / imported]
    candidates.extend(root / imported for root in search_paths)
    if not Path(imported).suffix:
        candidates.extend(importer.parent / f"{imported}.drv" for _ in (0,))
        candidates.extend(root / f"{imported}.drv" for root in search_paths)
    for candidate in candidates:
        try:
            resolved = candidate.resolve(strict=True)
        except FileNotFoundError:
            continue
        if resolved.is_file():
            return resolved
    return None


def resolve_driver_bundle(
    *,
    driver_name: str,
    driver_path: str | Path | None,
    search_paths: Sequence[str | Path] = (),
) -> DriverBundleResolution:
    """Resolve a driver file and recursively hash all imported driver files."""

    if driver_path is None:
        return DriverBundleResolution(
            driver_name=driver_name,
            bundle_hash=Unavailable.unavailable(
                "missing-solver-driver", "Why3 did not resolve a driver for this Solver"
            ),
        )
    root = Path(driver_path)
    try:
        root = root.resolve(strict=True)
    except FileNotFoundError:
        return DriverBundleResolution(
            driver_name=driver_name,
            root_path=str(driver_path),
            bundle_hash=Unavailable.unavailable(
                "missing-solver-driver", f"driver file {driver_path!s} does not exist"
            ),
            unresolved_imports=(str(driver_path),),
        )
    roots = tuple(Path(item).resolve() for item in search_paths)
    pending = [root]
    files_by_name: dict[str, bytes] = {}
    imports_by_name: dict[str, tuple[str, ...]] = {}
    path_names: dict[Path, str] = {root: root.as_posix()}
    unresolved: set[str] = set()
    visited: set[Path] = set()
    while pending:
        current = pending.pop()
        if current in visited:
            continue
        visited.add(current)
        name = path_names[current]
        payload = current.read_bytes()
        files_by_name[name] = payload
        resolved_names: list[str] = []
        for imported in parse_driver_imports(payload):
            target = _resolve_import(imported, importer=current, search_paths=roots)
            if target is None:
                unresolved.add(imported)
                resolved_names.append(imported)
                continue
            target_name = target.as_posix()
            path_names[target] = target_name
            resolved_names.append(target_name)
            pending.append(target)
        imports_by_name[name] = tuple(resolved_names)

    for missing in unresolved:
        files_by_name.pop(missing, None)
    result = hash_driver_graph(
        driver_name=driver_name,
        root=root.as_posix(),
        files=files_by_name,
        imports=imports_by_name,
    )
    if unresolved:
        all_missing = tuple(sorted(set(result.unresolved_imports) | unresolved))
        return result.model_copy(
            update={
                "bundle_hash": Unavailable.unavailable(
                    "unresolved-driver-import", ", ".join(all_missing)
                ),
                "unresolved_imports": all_missing,
            }
        )
    return result
