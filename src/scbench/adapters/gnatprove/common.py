"""Shared deterministic helpers for the GNATprove adapter."""

from __future__ import annotations

import hashlib

from scbench.core import EvidenceRef, Hash, VersionedRuleRef


def sha256_bytes(payload: bytes) -> Hash:
    return Hash.from_hex(hashlib.sha256(payload).hexdigest())


def contract_hash(label: str) -> Hash:
    return sha256_bytes(label.encode("utf-8"))


def rule(name: str, version: str = "1") -> VersionedRuleRef:
    return VersionedRuleRef(
        id=f"gnatprove-{name}",
        version=version,
        content_hash=contract_hash(f"gnatprove-rule:{name}:{version}"),
    )


def provenance(path: str, parser: str, payload: bytes = b"") -> dict[str, object]:
    return {
        "artifact_refs": (
            EvidenceRef(
                artifact_path=path,
                artifact_hash=sha256_bytes(payload or path.encode("utf-8")),
            ),
        ),
        "producer": rule(parser),
    }
