"""Source-located participant build-code policy checks."""

from __future__ import annotations

from scbench.core import SourceLocation, Tool
from scbench.run.models import CheckFailure
from scbench.run.prestart import CheckRegistry, PreStartContext


def _located(code: str, message: str, location: SourceLocation, **details: object) -> CheckFailure:
    return CheckFailure(code=code, message=message, location=location, details=dict(details))


def build_policy_failures(context: PreStartContext) -> tuple[CheckFailure, ...]:
    inspection = context.solution_inspection
    if inspection is None:
        return (
            CheckFailure(
                code="solution-inspection-unavailable",
                message="Build-code policy cannot run without typed Solution inspection evidence",
            ),
        )
    policy = context.configuration.build_code_policy
    tool = context.request.valid_tool()
    failures: list[CheckFailure] = []
    if tool == Tool.CREUSOT:
        if not policy.allow_build_rs:
            for location in inspection.build_scripts:
                failures.append(
                    _located(
                        "build-script-forbidden",
                        "Participant Solution contains forbidden build.rs build code",
                        location,
                    )
                )
        vendored = {(crate.name, crate.version): crate for crate in policy.vendored_crates}
        for dependency in inspection.dependencies:
            if dependency.procedural_macro and dependency.name not in policy.procedural_macro_allowlist:
                failures.append(
                    _located(
                        "procedural-macro-not-allowlisted",
                        f"Procedural macro {dependency.name!r} is not allowlisted",
                        dependency.location,
                        dependency=dependency.name,
                    )
                )
            if not dependency.inside_source_snapshot:
                failures.append(
                    _located(
                        "dependency-outside-snapshot",
                        f"Dependency {dependency.name!r} resolves outside the source snapshot",
                        dependency.location,
                        dependency=dependency.name,
                    )
                )
            if dependency.name not in policy.crate_allowlist:
                failures.append(
                    _located(
                        "dependency-not-allowlisted",
                        f"Dependency {dependency.name!r} is not in the crate allowlist",
                        dependency.location,
                        dependency=dependency.name,
                    )
                )
            if dependency.version is not None:
                expected = vendored.get((dependency.name, dependency.version))
                if expected is None:
                    failures.append(
                        _located(
                            "vendored-crate-not-declared",
                            f"Dependency {dependency.name!r} {dependency.version!r} has no vendored hash declaration",
                            dependency.location,
                        )
                    )
                elif dependency.vendored_content_hash != expected.content_hash:
                    failures.append(
                        _located(
                            "vendored-crate-hash-mismatch",
                            f"Vendored hash for {dependency.name!r} {dependency.version!r} does not match",
                            dependency.location,
                            expected_hash=expected.content_hash.hex,
                            actual_hash=(
                                dependency.vendored_content_hash.hex
                                if dependency.vendored_content_hash is not None
                                else None
                            ),
                        )
                    )
        if policy.require_hashed_cargo_lock:
            if inspection.lockfile is None:
                failures.append(
                    CheckFailure(
                        code="missing-cargo-lock",
                        message="Cargo.lock and its pinned content hash are required",
                    )
                )
            else:
                lockfile = inspection.lockfile
                if lockfile.expected_content_hash is None:
                    failures.append(
                        _located(
                            "missing-cargo-lock-hash",
                            "Cargo.lock has no expected pinned content hash",
                            lockfile.location,
                        )
                    )
                elif lockfile.content_hash != lockfile.expected_content_hash:
                    failures.append(
                        _located(
                            "cargo-lock-hash-mismatch",
                            "Cargo.lock content hash does not match its pinned hash",
                            lockfile.location,
                            expected_hash=lockfile.expected_content_hash.hex,
                            actual_hash=lockfile.content_hash.hex,
                        )
                    )
                if not lockfile.matches_vendored_snapshot:
                    failures.append(
                        _located(
                            "cargo-lock-vendor-mismatch",
                            "Cargo.lock does not match the vendored crate snapshot",
                            lockfile.location,
                        )
                    )
    elif tool == Tool.GNATPROVE:
        if not policy.ada.allow_external_commands:
            for location in inspection.ada_external_commands:
                failures.append(
                    _located(
                        "ada-external-command-forbidden",
                        "Ada project or build configuration can execute an external command",
                        location,
                    )
                )
        for imported in inspection.ada_imports:
            if not imported.pinned:
                failures.append(
                    _located(
                        "ada-import-unpinned",
                        f"Ada project import {imported.project!r} is not pinned",
                        imported.location,
                        project=imported.project,
                    )
                )
            if imported.project not in policy.ada.allowed_imported_projects:
                failures.append(
                    _located(
                        "ada-import-not-allowlisted",
                        f"Ada project import {imported.project!r} is not allowlisted",
                        imported.location,
                        project=imported.project,
                    )
                )
    return tuple(failures)


def register_build_policy_checks(registry: CheckRegistry) -> None:
    @registry.check("build-code-policy", depends_on=("adapter-registration",))
    def build_code_policy(context: PreStartContext) -> tuple[CheckFailure, ...]:
        if context.solution_inspection is None:
            assert context.adapter is not None
            commit = context.state.get("full_commit", context.request.solution_commit)
            if commit is not None:
                context.solution_inspection = context.adapter.inspect_solution(commit)
        return build_policy_failures(context)
