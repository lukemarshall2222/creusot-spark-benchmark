"""Controller-only operation catalogue and scientific process-role guard."""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from scbench.core import StrictModel


class ControllerOperation(StrEnum):
    CORPUS_INITIALIZE = "corpus-initialize"
    CONFIGURATION_REGISTER = "configuration-register"
    TASK_REGISTER = "task-register"
    PROTOCOL_RECORD_REGISTER = "protocol-record-register"
    RUN_SUBMIT = "run-submit"
    RUN_CANCEL = "run-cancel"
    RUN_STATUS = "run-status"
    RECORD_INSPECT = "record-inspect"
    INTEGRITY_CHECK = "integrity-check"
    REPORT_GENERATE = "report-generate"
    EXPORT_CSV = "export-csv"
    EXPORT_JSON = "export-json"
    REPRODUCTION_REQUEST = "reproduction-request"


CONTROLLER_OPERATIONS = frozenset(ControllerOperation)


class ProcessRole(StrEnum):
    CONTROLLER = "controller"
    TOOL = "tool"
    FRONT_END = "front-end"
    SOLVER = "solver"
    TEST_COMPILER = "test-compiler"
    TEST_VECTOR = "test-vector"
    PERFORMANCE_COMPILER = "performance-compiler"
    PERFORMANCE_VARIANT = "performance-variant"


SCIENTIFIC_PROCESS_ROLES = frozenset({
    ProcessRole.TOOL,
    ProcessRole.FRONT_END,
    ProcessRole.SOLVER,
    ProcessRole.TEST_COMPILER,
    ProcessRole.TEST_VECTOR,
    ProcessRole.PERFORMANCE_COMPILER,
    ProcessRole.PERFORMANCE_VARIANT,
})


class ProcessLaunchTarget(StrEnum):
    CONTROLLER_HOST = "controller-host"
    EXECUTION_WORKER = "execution-worker"


class ProcessLaunchRequest(StrictModel):
    process_role: ProcessRole
    executable_identity: str = Field(min_length=1)
    target: ProcessLaunchTarget
    controller_operating_system: str = Field(min_length=1)


class ProcessRoleDenied(RuntimeError):
    def __init__(self, request: ProcessLaunchRequest) -> None:
        self.request = request
        super().__init__(
            f"refused direct {request.controller_operating_system} launch of "
            f"{request.process_role.value}: a Linux Execution Worker is required"
        )


def guard_controller_process_launch(request: ProcessLaunchRequest) -> None:
    """Refuse every scientific process role when targeted at the macOS Controller."""

    if (
        request.controller_operating_system == "Darwin"
        and request.target == ProcessLaunchTarget.CONTROLLER_HOST
        and request.process_role in SCIENTIFIC_PROCESS_ROLES
    ):
        raise ProcessRoleDenied(request)
