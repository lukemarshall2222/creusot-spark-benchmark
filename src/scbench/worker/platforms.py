"""Approved native and Apple Silicon emulated image-platform selection."""

from __future__ import annotations

from pydantic import Field

from scbench.config.models import (
    Approvable,
    ApprovalStatus,
    LocalWorkerPlatformPolicy,
    MacArchitecture,
)
from scbench.core import StrictModel, WorkerComparability


class PlatformSelectionError(ValueError):
    pass


class WorkerPlatformSelection(StrictModel):
    platform: str = Field(min_length=1)
    native_architecture: str = Field(min_length=1)
    image_architecture: str = Field(min_length=1)
    emulation_mode: str
    comparability: WorkerComparability


def _platform_architecture(platform: str) -> str:
    parts = platform.split("/")
    if len(parts) < 2 or parts[0] != "linux" or not parts[1]:
        raise PlatformSelectionError(f"unsupported OCI platform {platform!r}")
    return parts[1]


def select_local_worker_platform(
    *,
    controller_architecture: MacArchitecture,
    worker_architecture: str,
    requested_platform: str,
    supported_platforms: frozenset[str],
    policy: Approvable[LocalWorkerPlatformPolicy],
) -> WorkerPlatformSelection:
    """Fail closed unless native support or an exact approved emulation pair exists."""

    if policy.status != ApprovalStatus.APPROVED:
        raise PlatformSelectionError("local worker platform policy is not approved")
    if requested_platform not in supported_platforms:
        raise PlatformSelectionError(
            f"worker does not report support for requested platform {requested_platform!r}"
        )
    image_architecture = _platform_architecture(requested_platform)
    normalized_worker = "amd64" if worker_architecture == "x86_64" else worker_architecture
    if image_architecture == normalized_worker:
        if requested_platform not in policy.value.native_image_platforms:
            raise PlatformSelectionError(
                f"native platform {requested_platform!r} is absent from the configured coverage"
            )
        return WorkerPlatformSelection(
            platform=requested_platform,
            native_architecture=worker_architecture,
            image_architecture=image_architecture,
            emulation_mode="none",
            comparability=WorkerComparability.UNKNOWN,
        )

    is_apple_silicon_amd64 = (
        controller_architecture == MacArchitecture.ARM64
        and normalized_worker == "arm64"
        and image_architecture == "amd64"
    )
    if not is_apple_silicon_amd64 or policy.status != ApprovalStatus.APPROVED:
        raise PlatformSelectionError("requested architecture pairing is not explicitly approved")
    pair = next(
        (
            item
            for item in policy.value.emulated_platform_pairs
            if item.controller_architecture == controller_architecture
            and item.worker_architecture == worker_architecture
            and item.image_architecture == image_architecture
        ),
        None,
    )
    if pair is None:
        raise PlatformSelectionError("requested architecture pairing is not explicitly approved")
    return WorkerPlatformSelection(
        platform=requested_platform,
        native_architecture=worker_architecture,
        image_architecture=image_architecture,
        emulation_mode=pair.emulation_mode,
        comparability=WorkerComparability.EMULATED_NOT_COMPARABLE,
    )
