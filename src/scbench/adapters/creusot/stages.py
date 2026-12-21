"""Cargo build-policy inspection and isolated Creusot stage layout."""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from collections.abc import Mapping
from pathlib import Path

from scbench.adapters.protocol import (
    Capability,
    CapabilityReport,
    InspectedDependency,
    InspectedLockfile,
    InspectedProofSetting,
    ProcessPlan,
    ProcessStagePlan,
    SolutionInspection,
)
from scbench.core import Hash, SourceLocation


class StageCapabilityError(RuntimeError):
    pass


def _hash(path: Path) -> Hash:
    return Hash.from_hex(hashlib.sha256(path.read_bytes()).hexdigest())


def _hash_tree(root: Path) -> Hash | None:
    if not root.is_dir():
        return None
    digest = hashlib.sha256()
    files = sorted(path for path in root.rglob("*") if path.is_file())
    if not files:
        return None
    for child in files:
        digest.update(child.relative_to(root).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(child.read_bytes())
    return Hash.from_hex(digest.hexdigest())


def _line_of_dependency(text: str, name: str) -> int:
    pattern = re.compile(rf"^\s*{re.escape(name)}\s*=", re.MULTILINE)
    match = pattern.search(text)
    return text.count("\n", 0, match.start()) + 1 if match else 1


def _dependency_tables(document: Mapping[str, object]) -> list[Mapping[str, object]]:
    result: list[Mapping[str, object]] = []
    for key in ("dependencies", "dev-dependencies", "build-dependencies"):
        value = document.get(key)
        if isinstance(value, Mapping):
            result.append(value)
    targets = document.get("target")
    if isinstance(targets, Mapping):
        for target in targets.values():
            if isinstance(target, Mapping):
                result.extend(_dependency_tables(target))
    workspace = document.get("workspace")
    if isinstance(workspace, Mapping) and isinstance(workspace.get("dependencies"), Mapping):
        result.append(workspace["dependencies"])
    return result


def _lock_versions(lock_path: Path) -> dict[str, str]:
    if not lock_path.is_file():
        return {}
    try:
        lock = tomllib.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError):
        return {}
    versions: dict[str, str] = {}
    packages = lock.get("package", [])
    if isinstance(packages, list):
        for item in packages:
            if isinstance(item, Mapping) and isinstance(item.get("name"), str) and isinstance(item.get("version"), str):
                versions.setdefault(item["name"], item["version"])
    return versions


def _expected_lock_hash(base: Path) -> Hash | None:
    sidecar = base / ".scbench" / "cargo-lock.sha256"
    if not sidecar.is_file():
        return None
    value = sidecar.read_text(encoding="utf-8").strip().split()[0]
    try:
        return Hash.from_hex(value)
    except (IndexError, ValueError):
        return None


def _proof_settings(base: Path) -> tuple[InspectedProofSetting, ...]:
    settings: list[InspectedProofSetting] = []
    for path in sorted(base.rglob("proof.json")):
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if isinstance(document, Mapping) and document.get("mode") in {"update", "fresh", "replay"}:
            settings.append(InspectedProofSetting(
                name="proof-json-mode",
                value=str(document["mode"]),
                location=SourceLocation(repo_path=path.relative_to(base).as_posix(), line=1),
            ))
    return tuple(settings)


def inspect_cargo_build_policy(root: str | Path) -> SolutionInspection:
    """Return typed evidence without executing Cargo or participant build code."""

    base = Path(root)
    if not base.exists():
        return SolutionInspection(commit=str(root), source_files=())
    base_resolved = base.resolve()
    files = tuple(sorted(path.relative_to(base).as_posix() for path in base.rglob("*") if path.is_file()))
    build_scripts = [
        SourceLocation(repo_path=relative, line=1)
        for relative in files if Path(relative).name == "build.rs"
    ]
    dependencies: list[InspectedDependency] = []
    cargo = base / "Cargo.toml"
    lock_path = base / "Cargo.lock"
    versions = _lock_versions(lock_path)
    if cargo.is_file():
        cargo_text = cargo.read_text(encoding="utf-8")
        try:
            cargo_document = tomllib.loads(cargo_text)
        except tomllib.TOMLDecodeError:
            cargo_document = {}
        package = cargo_document.get("package")
        if isinstance(package, Mapping) and isinstance(package.get("build"), str):
            relative = str(package["build"])
            location = SourceLocation(repo_path="Cargo.toml", line=_line_of_dependency(cargo_text, "build"))
            if location not in build_scripts:
                build_scripts.append(location)
        seen: set[str] = set()
        for table in _dependency_tables(cargo_document):
            for alias, raw_spec in table.items():
                if not isinstance(alias, str) or alias in seen:
                    continue
                seen.add(alias)
                spec = raw_spec if isinstance(raw_spec, Mapping) else {}
                package_name = str(spec.get("package", alias))
                version = str(spec["version"]) if spec.get("version") is not None else versions.get(package_name)
                configured_path = spec.get("path")
                if configured_path is not None:
                    source = (base / str(configured_path)).resolve()
                else:
                    candidates = [base / "vendor" / f"{package_name}-{version}"] if version else []
                    candidates.append(base / "vendor" / package_name)
                    source = next((candidate.resolve() for candidate in candidates if candidate.is_dir()), candidates[0].resolve() if candidates else (base / "vendor" / package_name).resolve())
                try:
                    source.relative_to(base_resolved)
                    inside = source.is_dir()
                except ValueError:
                    inside = False
                proc_macro = False
                manifest_path = source / "Cargo.toml"
                if inside and manifest_path.is_file():
                    try:
                        dependency_manifest = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
                    except tomllib.TOMLDecodeError:
                        dependency_manifest = {}
                    library = dependency_manifest.get("lib")
                    proc_macro = isinstance(library, Mapping) and library.get("proc-macro") is True
                dependencies.append(InspectedDependency(
                    name=package_name,
                    version=version,
                    location=SourceLocation(repo_path="Cargo.toml", line=_line_of_dependency(cargo_text, alias)),
                    inside_source_snapshot=inside,
                    procedural_macro=proc_macro,
                    vendored_content_hash=_hash_tree(source) if inside else None,
                ))
    lockfile = None
    if lock_path.is_file():
        lockfile = InspectedLockfile(
            location=SourceLocation(repo_path="Cargo.lock", line=1),
            content_hash=_hash(lock_path),
            expected_content_hash=_expected_lock_hash(base),
            matches_vendored_snapshot=all(
                dependency.inside_source_snapshot and dependency.vendored_content_hash is not None
                for dependency in dependencies
            ),
        )
    return SolutionInspection(
        commit=str(base),
        source_files=files,
        proof_affecting_settings=_proof_settings(base),
        build_scripts=tuple(build_scripts),
        dependencies=tuple(dependencies),
        lockfile=lockfile,
    )


def plan_stage_layout(
    frontend_argv: tuple[str, ...],
    proving_argv: tuple[str, ...],
    capabilities: CapabilityReport,
    *,
    pilot_run: bool,
) -> ProcessPlan:
    evidence = capabilities.fixture_evidence.get(Capability.STAGE_SEPARATION)
    if not (capabilities.stage_separation and evidence is not None) and not pilot_run:
        raise StageCapabilityError("Creusot Coma/proof mount isolation is unproven; only Pilot capability Runs are allowed")
    return ProcessPlan(
        plan_id="creusot-isolated-coma-and-proof",
        stages=(
            ProcessStagePlan(
                stage_id="frontend",
                argv=frontend_argv,
                environment={"CARGO_NET_OFFLINE": "true"},
                read_only_inputs=("source", "vendor", "lockfile"),
                writable_outputs=("/scbench/output/coma", "/scbench/output/frontend-log"),
            ),
            ProcessStagePlan(
                stage_id="proof",
                argv=proving_argv,
                environment={"HOME": "/scbench/empty-home", "XDG_CACHE_HOME": "/scbench/cache"},
                read_only_inputs=("/scbench/output/coma", "why3-config", "calibration", "solution-proof-state"),
                writable_outputs=("/scbench/output/proof", "/scbench/cache/.why3find"),
            ),
        ),
        expected_artifact_kinds=("Coma", "proof.json", "Solver_Input", "calibration", "tool-log"),
    )
