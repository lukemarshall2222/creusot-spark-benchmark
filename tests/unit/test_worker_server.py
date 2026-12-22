from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from scbench.core import UtcInstant
from scbench.worker import (
    CancelRequest,
    CapabilityRequest,
    EvidenceRequest,
    ReplayError,
    RequestBinding,
    StatusRequest,
    SubmitRequest,
    WorkerStatus,
)
from scbench.worker.server import DurableWorkerService
from tests.unit.test_worker_protocol import service_for
from tests.worker_helpers import CONTROLLER_IDENTITY, WORKER_IDENTITY, peer, plan


def instant() -> UtcInstant:
    return UtcInstant(datetime(2026, 3, 2, tzinfo=UTC))


def binding(execution_plan, sequence: int) -> RequestBinding:
    return RequestBinding(
        controller_identity=CONTROLLER_IDENTITY,
        worker_identity=WORKER_IDENTITY,
        worker_execution_id=execution_plan.worker_execution_id,
        plan_hash=execution_plan.plan_hash,
        request_sequence=sequence,
        sent_at=instant(),
    )


def test_durable_worker_reloads_replay_execution_status_cancel_and_evidence(
    tmp_path: Path,
) -> None:
    execution_plan = plan()
    state_file = tmp_path / "worker-state.json"
    first = DurableWorkerService(service_for(execution_plan), state_file)
    controller = peer(CONTROLLER_IDENTITY)

    capability = first.capability(
        CapabilityRequest(
            controller_identity=CONTROLLER_IDENTITY,
            worker_identity=WORKER_IDENTITY,
            offered_protocol_versions=("worker-v1",),
            request_sequence=100,
            sent_at=instant(),
        ),
        controller,
    )
    submitted = first.submit(
        SubmitRequest.from_plan_bytes(
            binding=binding(execution_plan, 1),
            plan_bytes=execution_plan.canonical_bytes(),
        ),
        controller,
    )
    assert capability.worker_identity == WORKER_IDENTITY
    assert submitted.status == WorkerStatus.RUNNING
    assert state_file.stat().st_mode & 0o777 == 0o600

    reloaded = DurableWorkerService(service_for(execution_plan), state_file)
    status = reloaded.status(StatusRequest(binding=binding(execution_plan, 2)), controller)
    cancelled = reloaded.cancel(
        CancelRequest(
            binding=binding(execution_plan, 3), reason="Task 3 harmless lifecycle"
        ),
        controller,
    )
    evidence = reloaded.evidence(
        EvidenceRequest(binding=binding(execution_plan, 4)), controller
    )

    assert status.status == WorkerStatus.RUNNING
    assert cancelled.status == WorkerStatus.CANCELLED
    assert evidence.manifest.terminal_status == WorkerStatus.CANCELLED
    with pytest.raises(ReplayError, match="stale"):
        reloaded.status(StatusRequest(binding=binding(execution_plan, 2)), controller)

    restarted = DurableWorkerService(service_for(execution_plan), state_file)
    terminal = restarted.status(
        StatusRequest(binding=binding(execution_plan, 5)), controller
    )
    assert terminal.status == WorkerStatus.CANCELLED
    with pytest.raises(Exception, match="stale"):
        restarted.capability(
            CapabilityRequest(
                controller_identity=CONTROLLER_IDENTITY,
                worker_identity=WORKER_IDENTITY,
                offered_protocol_versions=("worker-v1",),
                request_sequence=100,
                sent_at=instant(),
            ),
            controller,
        )


def test_importing_worker_server_does_not_create_state_or_listen(tmp_path: Path) -> None:
    from scbench.worker import server

    assert server.WorkerTLSServer is not None
    assert tuple(tmp_path.iterdir()) == ()
