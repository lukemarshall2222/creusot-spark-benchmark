"""Fail-closed worker authentication, authorization, and replay protection."""

from __future__ import annotations

import socket
import ssl
import struct
import threading
from collections.abc import Callable, Mapping
from typing import Any, Protocol

from pydantic import Field

from scbench.config import RequestReplayMode, WorkerTrustPolicy
from scbench.core import StrictModel
from scbench.worker.models import RequestBinding


class AuthenticationError(PermissionError):
    """Raised when a peer identity cannot be authenticated without ambiguity."""


class AuthorizationError(PermissionError):
    """Raised when an authenticated identity is not authorized for its role."""


class ReplayError(PermissionError):
    """Raised for a reused nonce or non-increasing request sequence."""


class AuthenticatedPeer(StrictModel):
    """Secret-free authentication evidence safe for operations records."""

    identity: str = Field(min_length=1)
    mechanism: str = Field(min_length=1)
    issuer_reference: str = Field(min_length=1)
    credential_rotation_reference: str = Field(min_length=1)
    revocation_policy_reference: str = Field(min_length=1)


class RevocationChecker(Protocol):
    def __call__(self, certificate: Mapping[str, Any]) -> bool: ...


def _issuer_text(certificate: Mapping[str, Any]) -> str:
    issuer = certificate.get("issuer")
    if not isinstance(issuer, (tuple, list)):
        raise AuthenticationError("peer certificate has no parseable issuer")
    components: list[str] = []
    try:
        for relative_name in issuer:
            for attribute in relative_name:
                key, value = attribute
                components.append(f"{key}={value}")
    except (TypeError, ValueError) as error:
        raise AuthenticationError("peer certificate issuer is malformed") from error
    if not components:
        raise AuthenticationError("peer certificate issuer is empty")
    return ",".join(components)


def parse_verified_certificate_identity(
    certificate: Mapping[str, Any],
    policy: WorkerTrustPolicy,
    *,
    revocation_checker: RevocationChecker,
) -> AuthenticatedPeer:
    """Parse identity from certificate metadata already verified by TLS."""

    if not certificate:
        raise AuthenticationError("the TLS peer supplied no validated certificate")
    issuer = _issuer_text(certificate)
    if issuer not in policy.certificate_issuer_references:
        raise AuthenticationError("peer certificate issuer is not approved")
    identities = [
        str(value)
        for kind, value in certificate.get("subjectAltName", ())
        if kind == "URI" and str(value).strip()
    ]
    if len(identities) != 1:
        raise AuthenticationError("peer certificate must contain exactly one URI identity")
    if not revocation_checker(certificate):
        raise AuthenticationError("peer certificate is revoked or revocation is indeterminate")
    return AuthenticatedPeer(
        identity=identities[0],
        mechanism="mutual-tls",
        issuer_reference=issuer,
        credential_rotation_reference=policy.certificate_rotation_reference.reference_id,
        revocation_policy_reference=policy.revocation_policy_reference,
    )


def extract_mtls_identity(
    tls_socket: ssl.SSLSocket,
    policy: WorkerTrustPolicy,
    *,
    revocation_checker: RevocationChecker,
) -> AuthenticatedPeer:
    """Extract one URI SAN after a verified mutual-TLS handshake.

    ``SSLSocket.getpeercert()`` returns an empty mapping when no validated peer
    certificate is available. The function therefore fails closed rather than
    parsing unverified DER itself.
    """

    if not isinstance(tls_socket, ssl.SSLSocket) or tls_socket.cipher() is None:
        raise AuthenticationError("an established TLS socket is required")
    certificate = tls_socket.getpeercert(binary_form=False)
    return parse_verified_certificate_identity(
        certificate, policy, revocation_checker=revocation_checker
    )


def extract_unix_socket_identity(
    peer_socket: socket.socket,
    policy: WorkerTrustPolicy,
) -> AuthenticatedPeer:
    """Authenticate a local Linux Unix-socket peer from ``SO_PEERCRED``."""

    if not policy.allow_authenticated_unix_socket:
        raise AuthenticationError("authenticated Unix sockets are disabled")
    if peer_socket.family != socket.AF_UNIX or not hasattr(socket, "SO_PEERCRED"):
        raise AuthenticationError("Linux Unix peer credentials are unavailable")
    try:
        credentials = peer_socket.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        _pid, uid, _gid = struct.unpack("3i", credentials)
    except (OSError, struct.error) as error:
        raise AuthenticationError("could not obtain Unix peer credentials") from error
    identity = policy.unix_uid_identities.get(str(uid))
    if identity is None:
        raise AuthenticationError("Unix peer UID is not mapped to an approved identity")
    return AuthenticatedPeer(
        identity=identity,
        mechanism="unix-peer-credentials",
        issuer_reference=f"unix-uid:{uid}",
        credential_rotation_reference=policy.certificate_rotation_reference.reference_id,
        revocation_policy_reference=policy.revocation_policy_reference,
    )


def authorize_controller(identity: str, policy: WorkerTrustPolicy) -> None:
    if identity not in policy.authorized_controller_identities:
        raise AuthorizationError(f"Controller identity {identity!r} is not authorized")


def authorize_worker(identity: str, assigned_identity: str, policy: WorkerTrustPolicy) -> None:
    if identity not in policy.authorized_worker_identities or identity != assigned_identity:
        raise AuthorizationError(
            f"worker identity verification failed: authenticated={identity!r}, "
            f"authorized={sorted(policy.authorized_worker_identities)!r}, "
            f"assigned={assigned_identity!r}"
        )


class ReplayProtector:
    """Thread-safe sequence/nonce memory scoped to an execution and sender."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sequences: dict[tuple[str, str], int] = {}
        self._nonces: set[tuple[str, str, str]] = set()

    def accept(self, binding: RequestBinding, policy: WorkerTrustPolicy) -> None:
        execution = str(binding.worker_execution_id)
        key = (binding.controller_identity, execution)
        with self._lock:
            if policy.replay_mode == RequestReplayMode.SEQUENCE:
                if binding.request_sequence is None or binding.nonce is not None:
                    raise ReplayError("sequence replay policy requires only request_sequence")
                previous = self._sequences.get(key, -1)
                if binding.request_sequence <= previous:
                    raise ReplayError(
                        f"stale request sequence {binding.request_sequence}; last accepted is {previous}"
                    )
                self._sequences[key] = binding.request_sequence
                return
            if binding.nonce is None or binding.request_sequence is not None:
                raise ReplayError("nonce replay policy requires only nonce")
            nonce_key = (*key, binding.nonce)
            if nonce_key in self._nonces:
                raise ReplayError("request nonce was already accepted")
            self._nonces.add(nonce_key)
