"""Shared deterministic identities and provenance for the fake adapter."""

from __future__ import annotations

import hashlib

from scbench.core import EvidenceRef, Hash, VersionedRuleRef


def fake_hash(value: str | bytes) -> Hash:
    payload = value.encode("utf-8") if isinstance(value, str) else value
    return Hash.from_hex(hashlib.sha256(payload).hexdigest())


def fake_rule(rule_id: str, version: str = "1") -> VersionedRuleRef:
    return VersionedRuleRef(
        id=rule_id,
        version=version,
        content_hash=fake_hash(f"{rule_id}:{version}"),
    )


def artifact_ref(path: str, content: bytes | None = None) -> EvidenceRef:
    return EvidenceRef(
        artifact_path=path,
        artifact_hash=fake_hash(content) if content is not None else None,
    )


def provenance(path: str, rule_id: str, content: bytes | None = None) -> dict[str, object]:
    return {
        "artifact_refs": (artifact_ref(path, content),),
        "producer": fake_rule(rule_id),
    }
