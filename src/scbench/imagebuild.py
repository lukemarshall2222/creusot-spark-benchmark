"""Fail-closed models and helpers for pinned verifier image builds.

The checked release manifest contains no credentials or proprietary payloads.
Materialization accepts local build secrets or an explicitly approved HTTPS
source, verifies every SHA-256 before an OCI build starts, and records the raw
OCI descriptor digests rather than mutable image tags.
"""

from __future__ import annotations

import hashlib
import json
import re
import tarfile
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Literal, Self

from pydantic import Field, field_validator, model_validator

from scbench.core import Hash, StrictModel, canonical_payload_bytes, content_hash

RELEASE_MANIFEST_SCHEMA = "scbench-image-release-v1"
BUILD_LOCK_SCHEMA = "scbench-image-build-lock-v1"
SOLVER_ROOT = PurePosixPath("/opt/scbench/solvers")
_PLACEHOLDER_MARKERS = ("replace_me", "replace-with", "changeme", "todo", "<", ">")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_DIGEST_REFERENCE_RE = re.compile(r"^.+@sha256:([0-9a-f]{64})$")


class ImageManifestError(ValueError):
    """A release manifest or local payload is unsafe or insufficiently pinned."""


class PinnedInput(StrictModel):
    input_id: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    kind: Literal["local-secret", "approved-source"]
    sha256: str
    source_url: str | None = None

    @model_validator(mode="after")
    def validate_source(self) -> Self:
        if self.kind == "approved-source":
            if not self.source_url or not self.source_url.startswith("https://"):
                raise ValueError("an approved source requires an HTTPS URL")
        elif self.source_url is not None:
            raise ValueError("a local secret cannot declare a source URL")
        return self


class ClosureFilePin(StrictModel):
    path: str = Field(min_length=1)
    role: Literal["executable", "launcher", "interpreter", "library", "runtime", "package-file"]
    sha256: str

    @field_validator("path")
    @classmethod
    def require_payload_path(cls, value: str) -> str:
        path = PurePosixPath(value)
        if not path.is_absolute() or not path.is_relative_to(SOLVER_ROOT) or ".." in path.parts:
            raise ValueError(f"Solver closure path must be below {SOLVER_ROOT}")
        return value


class SharedSolverPin(StrictModel):
    name: str = Field(min_length=1)
    reported_version: str = Field(min_length=1)
    executable_path: str
    version_probe: tuple[str, ...] = Field(min_length=1)
    closure: tuple[ClosureFilePin, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_closure(self) -> Self:
        paths = [entry.path for entry in self.closure]
        if len(paths) != len(set(paths)):
            raise ValueError(f"Solver {self.name!r} has duplicate runtime-closure paths")
        executable = [
            entry for entry in self.closure
            if entry.role == "executable" and entry.path == self.executable_path
        ]
        if len(executable) != 1:
            raise ValueError(
                f"Solver {self.name!r} closure must contain its executable exactly once"
            )
        if self.version_probe[0] != self.executable_path:
            raise ValueError("the version probe must execute the pinned executable path")
        return self


class SolverPayloadPin(StrictModel):
    builder_image: str
    archive: PinnedInput
    solvers: tuple[SharedSolverPin, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_solvers(self) -> Self:
        names = [solver.name for solver in self.solvers]
        if len(names) != len(set(names)):
            raise ValueError("shared Solver names must be unique")
        return self


class GnatproveImagePin(StrictModel):
    base_image: str
    spark_version: str = Field(min_length=1)
    spark_distribution: PinnedInput
    libadalang_version: str = Field(min_length=1)
    libadalang_build: PinnedInput


class CreusotImagePin(StrictModel):
    base_image: str
    creusot_version: str = Field(min_length=1)
    creusot_source: PinnedInput
    opam_version: str = Field(min_length=1)
    opam_repository_url: str = Field(min_length=1)
    opam_repository_commit: str = Field(min_length=1)
    ocaml_version: str = Field(min_length=1)
    why3_version: str = Field(min_length=1)
    why3find_version: str = Field(min_length=1)
    rust_toolchain: str = Field(min_length=1)
    resolved_extraction_driver: PinnedInput


class ImageReleaseManifest(StrictModel):
    schema_version: Literal[RELEASE_MANIFEST_SCHEMA] = RELEASE_MANIFEST_SCHEMA
    release_id: str = Field(min_length=1)
    approval_status: Literal["template", "approved"]
    platforms: tuple[str, ...] = Field(min_length=1)
    solver_payload: SolverPayloadPin
    gnatprove: GnatproveImagePin
    creusot: CreusotImagePin

    @model_validator(mode="after")
    def validate_release_shape(self) -> Self:
        if len(self.platforms) != len(set(self.platforms)):
            raise ValueError("release platforms must be unique")
        for platform in self.platforms:
            if not re.fullmatch(r"linux/(amd64|arm64)(?:/[a-z0-9_]+)?", platform):
                raise ValueError(f"unsupported scored image platform {platform!r}")
        ids = [item.input_id for item in self.inputs()]
        if len(ids) != len(set(ids)):
            raise ValueError("pinned input IDs must be unique")
        return self

    def inputs(self) -> tuple[PinnedInput, ...]:
        return (
            self.solver_payload.archive,
            self.gnatprove.spark_distribution,
            self.gnatprove.libadalang_build,
            self.creusot.creusot_source,
            self.creusot.resolved_extraction_driver,
        )


class ImageDigestRecord(StrictModel):
    platform: str
    manifest_digest: Hash
    index_digest: Hash | None = None


class BuiltSolverIdentity(StrictModel):
    name: str
    reported_version: str
    executable_path: str
    executable_hash: Hash
    runtime_closure_hash: Hash
    runtime_closure: tuple[ClosureFilePin, ...]
    version_probe: tuple[str, ...]


class ImageBuildLock(StrictModel):
    schema_version: Literal[BUILD_LOCK_SCHEMA] = BUILD_LOCK_SCHEMA
    release_id: str
    release_manifest_hash: Hash
    images: dict[str, tuple[ImageDigestRecord, ...]]
    shared_solver_set: tuple[BuiltSolverIdentity, ...]


def load_release_manifest(path: str | Path) -> ImageReleaseManifest:
    """Load a checked JSON release manifest without resolving any secret."""

    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ImageManifestError(f"cannot read image release manifest: {error}") from error
    try:
        return ImageReleaseManifest.model_validate(payload)
    except Exception as error:
        raise ImageManifestError(f"invalid image release manifest: {error}") from error


def release_manifest_hash(manifest: ImageReleaseManifest) -> Hash:
    return Hash.from_hex(
        content_hash(
            "scbench-image-release-manifest-v1",
            canonical_payload_bytes(manifest.model_dump(mode="python")),
        )
    )


def _placeholder(value: str) -> bool:
    lowered = value.lower()
    return any(marker in lowered for marker in _PLACEHOLDER_MARKERS) or lowered == "latest"


def release_validation_errors(
    manifest: ImageReleaseManifest, *, scored: bool
) -> tuple[str, ...]:
    """Return every materialization error; scored builds require explicit approval."""

    errors: list[str] = []
    if scored and manifest.approval_status != "approved":
        errors.append("scored image builds require approval_status='approved'")
    for label, image in (
        ("solver_payload.builder_image", manifest.solver_payload.builder_image),
        ("gnatprove.base_image", manifest.gnatprove.base_image),
        ("creusot.base_image", manifest.creusot.base_image),
    ):
        if _DIGEST_REFERENCE_RE.fullmatch(image) is None:
            errors.append(f"{label} must be an immutable image reference ending in @sha256:<digest>")
    if not re.fullmatch(r"[0-9a-f]{40}", manifest.creusot.opam_repository_commit):
        errors.append("creusot.opam_repository_commit must be a full lowercase Git commit")
    dumped = manifest.model_dump(mode="json")

    def visit(value: object, path: str) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                visit(child, f"{path}.{key}" if path else key)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                visit(child, f"{path}[{index}]")
        elif isinstance(value, str) and _placeholder(value):
            errors.append(f"{path} contains an unapproved placeholder")

    visit(dumped, "")
    for pinned in manifest.inputs():
        if not _SHA256_RE.fullmatch(pinned.sha256) or len(set(pinned.sha256)) == 1:
            errors.append(f"input {pinned.input_id!r} has no approved SHA-256")
    for solver in manifest.solver_payload.solvers:
        for entry in solver.closure:
            if not _SHA256_RE.fullmatch(entry.sha256) or len(set(entry.sha256)) == 1:
                errors.append(
                    f"Solver {solver.name!r} closure path {entry.path!r} has no approved SHA-256"
                )
    return tuple(dict.fromkeys(errors))


def require_materialized_release(
    manifest: ImageReleaseManifest, *, scored: bool
) -> None:
    errors = release_validation_errors(manifest, scored=scored)
    if errors:
        raise ImageManifestError("release manifest is not buildable:\n- " + "\n- ".join(errors))


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_local_inputs(
    manifest: ImageReleaseManifest, paths: Mapping[str, str | Path]
) -> dict[str, Path]:
    """Resolve and verify all local build inputs before invoking the runtime."""

    verified: dict[str, Path] = {}
    errors: list[str] = []
    for pinned in manifest.inputs():
        supplied = paths.get(pinned.input_id)
        if supplied is None:
            errors.append(f"required build input {pinned.input_id!r} is unavailable")
            continue
        path = Path(supplied)
        if not path.is_file():
            errors.append(f"build input {pinned.input_id!r} is not a readable regular file")
            continue
        actual = sha256_file(path)
        if actual != pinned.sha256:
            errors.append(
                f"build input {pinned.input_id!r} SHA-256 mismatch: "
                f"expected {pinned.sha256}, got {actual}"
            )
            continue
        verified[pinned.input_id] = path
    if errors:
        raise ImageManifestError("build inputs failed verification:\n- " + "\n- ".join(errors))
    return verified


def _archive_member_name(path: str) -> str:
    return PurePosixPath(path).relative_to("/").as_posix()


def verify_solver_payload_archive(
    manifest: ImageReleaseManifest, archive_path: str | Path
) -> None:
    """Verify archive safety, executable modes, and every declared closure byte."""

    expected = {
        _archive_member_name(entry.path): entry
        for solver in manifest.solver_payload.solvers
        for entry in solver.closure
    }
    seen: dict[str, str] = {}
    errors: list[str] = []
    try:
        with tarfile.open(archive_path, mode="r:*") as archive:
            for member in archive.getmembers():
                pure = PurePosixPath(member.name)
                if pure.is_absolute() or ".." in pure.parts:
                    errors.append(f"unsafe Solver payload archive member {member.name!r}")
                    continue
                if member.isdev() or member.issym() or member.islnk():
                    errors.append(f"unsupported Solver payload archive member {member.name!r}")
                    continue
                normalized = pure.as_posix().removeprefix("./")
                entry = expected.get(normalized)
                if entry is None or not member.isfile():
                    continue
                source = archive.extractfile(member)
                if source is None:
                    errors.append(f"cannot read Solver payload member {member.name!r}")
                    continue
                actual = hashlib.sha256(source.read()).hexdigest()
                seen[normalized] = actual
                if actual != entry.sha256:
                    errors.append(
                        f"Solver payload member {member.name!r} SHA-256 mismatch: "
                        f"expected {entry.sha256}, got {actual}"
                    )
                if entry.role == "executable" and member.mode & 0o111 == 0:
                    errors.append(f"Solver payload executable {member.name!r} has no execute bit")
    except (OSError, tarfile.TarError) as error:
        raise ImageManifestError(f"cannot inspect Solver payload archive: {error}") from error
    for name in sorted(set(expected) - set(seen)):
        errors.append(f"Solver payload omits declared runtime-closure file {name!r}")
    if errors:
        raise ImageManifestError("invalid Solver payload archive:\n- " + "\n- ".join(errors))


def runtime_closure_digest(entries: Iterable[ClosureFilePin]) -> Hash:
    normalized = [
        {"path": entry.path, "role": entry.role, "content_hash": entry.sha256}
        for entry in sorted(entries, key=lambda value: (value.path, value.role))
    ]
    return Hash.from_hex(
        content_hash("solver-runtime-closure-v1", canonical_payload_bytes(normalized))
    )


def built_solver_identities(manifest: ImageReleaseManifest) -> tuple[BuiltSolverIdentity, ...]:
    identities = []
    for solver in manifest.solver_payload.solvers:
        executable = next(
            entry for entry in solver.closure
            if entry.role == "executable" and entry.path == solver.executable_path
        )
        identities.append(
            BuiltSolverIdentity(
                name=solver.name,
                reported_version=solver.reported_version,
                executable_path=solver.executable_path,
                executable_hash=Hash.from_hex(executable.sha256),
                runtime_closure_hash=runtime_closure_digest(solver.closure),
                runtime_closure=solver.closure,
                version_probe=solver.version_probe,
            )
        )
    return tuple(identities)


def record_oci_digests(raw_document: bytes, platform: str) -> ImageDigestRecord:
    """Record the selected manifest and raw index digest from OCI JSON bytes."""

    document_digest = Hash.from_hex(hashlib.sha256(raw_document).hexdigest())
    try:
        document = json.loads(raw_document)
    except json.JSONDecodeError as error:
        raise ImageManifestError(f"OCI descriptor document is not JSON: {error}") from error
    media_type = str(document.get("mediaType", ""))
    if media_type.endswith("image.index.v1+json") or "manifest.list" in media_type:
        requested = platform.split("/")
        matches = []
        for descriptor in document.get("manifests", []):
            descriptor_platform = descriptor.get("platform", {})
            parts = [descriptor_platform.get("os"), descriptor_platform.get("architecture")]
            if descriptor_platform.get("variant"):
                parts.append(descriptor_platform["variant"])
            if parts == requested:
                matches.append(descriptor)
        if len(matches) != 1:
            raise ImageManifestError(
                f"OCI index must contain exactly one descriptor for {platform}; found {len(matches)}"
            )
        digest = str(matches[0].get("digest", ""))
        if not digest.startswith("sha256:") or not _SHA256_RE.fullmatch(digest[7:]):
            raise ImageManifestError(f"OCI index has an invalid manifest digest for {platform}")
        return ImageDigestRecord(
            platform=platform,
            manifest_digest=Hash.from_hex(digest[7:]),
            index_digest=document_digest,
        )
    if not (media_type.endswith("image.manifest.v1+json") or "manifest.v2+json" in media_type):
        raise ImageManifestError(f"unsupported OCI document media type {media_type!r}")
    return ImageDigestRecord(
        platform=platform,
        manifest_digest=document_digest,
        index_digest=None,
    )


def build_lock(
    manifest: ImageReleaseManifest,
    image_documents: Mapping[str, Mapping[str, bytes]],
) -> ImageBuildLock:
    """Create the checked configuration input from raw registry documents."""

    images: dict[str, tuple[ImageDigestRecord, ...]] = {}
    for tool in ("gnatprove", "creusot"):
        by_platform = image_documents.get(tool)
        if by_platform is None:
            raise ImageManifestError(f"no OCI descriptor documents were supplied for {tool}")
        records = []
        for platform in manifest.platforms:
            raw = by_platform.get(platform)
            if raw is None:
                raise ImageManifestError(f"no {tool} OCI descriptor document for {platform}")
            records.append(record_oci_digests(raw, platform))
        images[tool] = tuple(records)
    return ImageBuildLock(
        release_id=manifest.release_id,
        release_manifest_hash=release_manifest_hash(manifest),
        images=images,
        shared_solver_set=built_solver_identities(manifest),
    )


def write_build_lock(lock: ImageBuildLock, path: str | Path) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = canonical_payload_bytes(lock.model_dump(mode="python")) + b"\n"
    temporary = destination.with_name(f".{destination.name}.tmp")
    temporary.write_bytes(payload)
    temporary.replace(destination)
