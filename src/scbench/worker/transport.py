"""Canonical JSON reference transports for established mTLS or Unix sockets."""

from __future__ import annotations

import json
import socket
import struct
from typing import Any, TypeVar

from pydantic import BaseModel

from scbench.core import canonical_payload_bytes
from scbench.worker.models import (
    CancelRequest,
    CancelResponse,
    CapabilityRequest,
    CapabilityResponse,
    EvidenceRequest,
    EvidenceResponse,
    ReconcileRequest,
    ReconcileResponse,
    StatusRequest,
    StatusResponse,
    SubmitRequest,
    SubmitResponse,
)
from scbench.worker.service import WorkerService
from scbench.worker.trust import AuthenticatedPeer

T = TypeVar("T", bound=BaseModel)
_MAX_FRAME = 64 * 1024 * 1024


def _read_exact(connection: socket.socket, size: int) -> bytes:
    chunks: list[bytes] = []
    remaining = size
    while remaining:
        chunk = connection.recv(remaining)
        if not chunk:
            raise ConnectionError("worker transport closed inside a frame")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def send_frame(connection: socket.socket, operation: str, payload: bytes) -> None:
    body = operation.encode("ascii") + b"\0" + payload
    if len(body) > _MAX_FRAME:
        raise ValueError("worker protocol frame exceeds the configured limit")
    connection.sendall(struct.pack(">I", len(body)) + body)


def receive_frame(connection: socket.socket) -> tuple[str, bytes]:
    size = struct.unpack(">I", _read_exact(connection, 4))[0]
    if size > _MAX_FRAME:
        raise ValueError("worker protocol frame exceeds the configured limit")
    body = _read_exact(connection, size)
    operation, separator, payload = body.partition(b"\0")
    if not separator:
        raise ValueError("worker protocol frame has no operation separator")
    try:
        return operation.decode("ascii"), payload
    except UnicodeDecodeError as error:
        raise ValueError("worker protocol operation is not ASCII") from error


def _parse_exact(model: type[T], payload: bytes) -> T:
    try:
        decoded = json.loads(payload)
    except (UnicodeDecodeError, ValueError) as error:
        raise ValueError("worker message is not valid UTF-8 JSON") from error
    if canonical_payload_bytes(decoded) != payload:
        raise ValueError("worker message is not canonical JSON")
    return model.model_validate(decoded)


_OPERATIONS: dict[str, tuple[type[BaseModel], type[BaseModel], str]] = {
    "capability": (CapabilityRequest, CapabilityResponse, "capability"),
    "submit": (SubmitRequest, SubmitResponse, "submit"),
    "status": (StatusRequest, StatusResponse, "status"),
    "cancel": (CancelRequest, CancelResponse, "cancel"),
    "reconcile": (ReconcileRequest, ReconcileResponse, "reconcile"),
    "evidence": (EvidenceRequest, EvidenceResponse, "evidence"),
}


def _wire_bytes(message: BaseModel) -> bytes:
    """Serialize wire models after Pydantic normalizes sets and tagged values."""

    return canonical_payload_bytes(message.model_dump(mode="json"))


class SocketWorkerServiceEndpoint:
    """Serve one request on an already authenticated TLS or Unix connection."""

    def __init__(self, service: WorkerService, authenticated_peer: AuthenticatedPeer) -> None:
        self.service = service
        self.authenticated_peer = authenticated_peer

    def serve_once(self, connection: socket.socket) -> None:
        operation, payload = receive_frame(connection)
        try:
            request_model, _response_model, method_name = _OPERATIONS[operation]
        except KeyError as error:
            raise ValueError(f"unknown worker protocol operation {operation!r}") from error
        request = _parse_exact(request_model, payload)
        response = getattr(self.service, method_name)(request, self.authenticated_peer)
        send_frame(connection, operation, _wire_bytes(response))


class SocketWorkerTransport:
    """WorkerService-compatible client over an authenticated socket factory.

    TLS contexts must use ``CERT_REQUIRED`` and hostname/identity verification;
    Unix sockets must be authenticated with ``extract_unix_socket_identity``.
    The factory owns connection setup and returns a fresh established socket.
    """

    def __init__(self, socket_factory: Any) -> None:
        self.socket_factory = socket_factory

    def _call(self, operation: str, request: BaseModel, response_model: type[T]) -> T:
        with self.socket_factory() as connection:
            send_frame(connection, operation, _wire_bytes(request))
            response_operation, payload = receive_frame(connection)
        if response_operation != operation:
            raise ValueError("worker response operation does not match request")
        return _parse_exact(response_model, payload)

    def capability(self, request: CapabilityRequest, _peer: AuthenticatedPeer) -> CapabilityResponse:
        return self._call("capability", request, CapabilityResponse)

    def submit(self, request: SubmitRequest, _peer: AuthenticatedPeer) -> SubmitResponse:
        return self._call("submit", request, SubmitResponse)

    def status(self, request: StatusRequest, _peer: AuthenticatedPeer) -> StatusResponse:
        return self._call("status", request, StatusResponse)

    def cancel(self, request: CancelRequest, _peer: AuthenticatedPeer) -> CancelResponse:
        return self._call("cancel", request, CancelResponse)

    def reconcile(self, request: ReconcileRequest, _peer: AuthenticatedPeer) -> ReconcileResponse:
        return self._call("reconcile", request, ReconcileResponse)

    def evidence(self, request: EvidenceRequest, _peer: AuthenticatedPeer) -> EvidenceResponse:
        return self._call("evidence", request, EvidenceResponse)
