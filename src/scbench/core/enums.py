"""Closed vocabularies shared by scbench records."""

from enum import IntEnum, StrEnum


class Tool(StrEnum):
    GNATPROVE = "GNATprove"
    CREUSOT = "Creusot"


class ExperimentalCondition(StrEnum):
    CONTROLLED = "controlled"
    OUT_OF_THE_BOX = "out-of-the-box"


class PropertyLevel(StrEnum):
    AORTE = "AoRTE"
    FUNCTIONAL_CORRECTNESS = "functional correctness"


class Track(IntEnum):
    SHARED_ALGORITHMS = 1
    OWNERSHIP_AND_MUTABLE_BORROWS = 2
    MACHINE_ARITHMETIC_AND_CRYPTO = 3
    ABSENCE_OF_RUNTIME_ERRORS_AT_SCALE = 4
    PROOF_STABILITY = 5
    MAINTENANCE = 6
    CONCURRENCY_COVERAGE = 7


class IntegerSemantics(StrEnum):
    MACHINE = "machine"
    MATHEMATICAL = "mathematical"


class TerminationScope(StrEnum):
    PROVED = "termination proved"
    NOT_PROVED = "termination not proved"


class Permission(StrEnum):
    ALLOWED = "allowed"
    NOT_ALLOWED = "not allowed"


class SeedSource(StrEnum):
    SPARK_BY_EXAMPLE = "SPARK by Example"
    CREUSOT_EXAMPLE_SUITE = "Creusot example suite"
    NEWLY_WRITTEN = "newly written"


class PortDirection(StrEnum):
    SPARK_TO_CREUSOT = "SPARK to Creusot"
    CREUSOT_TO_SPARK = "Creusot to SPARK"
    NOT_PORTED = "not ported"


class RunStatus(StrEnum):
    COMPLETED = "completed"
    TOOL_ERROR = "tool-error"
    RUN_TIMEOUT = "run-timeout"


class TaskOutcome(StrEnum):
    FULLY_VERIFIED = "fully verified"
    PARTIALLY_VERIFIED = "partially verified"


class GoalOutcome(StrEnum):
    PROVED = "proved"
    UNPROVED = "unproved"
    ERROR = "error"
    TIMEOUT = "timeout"


class GoalCategory(StrEnum):
    RUNTIME_CHECK = "runtime check"
    ASSERTION = "assertion"
    LOOP_INVARIANT = "loop invariant"
    PRECONDITION = "precondition"
    POSTCONDITION = "postcondition"
    TERMINATION = "termination"
    UNCATEGORIZED = "uncategorized"
    FLOW = "flow"
    INITIALIZATION = "initialization"


class AttemptResult(StrEnum):
    PROVED = "proved"
    INVALID = "invalid"
    UNKNOWN = "unknown"
    TIMEOUT = "timeout"
    STEP_OR_RESOURCE_LIMIT = "step-or-resource-limit"
    INTERRUPTED = "interrupted"
    ERROR = "error"


class LineClass(StrEnum):
    EXECUTABLE_CODE = "executable code"
    SPECIFICATION = "specification"
    FLOW_CONTRACT = "flow contract"
    PROOF_ANNOTATION = "proof annotation"
    TRUSTED_ESCAPE_HATCH = "trusted escape hatch"


class Arm(StrEnum):
    EXPERT = "expert"
    NOVICE = "novice"


class Expressibility(StrEnum):
    EXPRESSIBLE = "expressible"
    PARTIALLY_EXPRESSIBLE = "partially expressible"
    NOT_EXPRESSIBLE = "not expressible"


class ProofCacheState(StrEnum):
    AVAILABLE = "available"
    UNKNOWN = "unknown"
    NOT_AVAILABLE = "not available"


class InteractiveLabel(StrEnum):
    FULLY_AUTOMATIC = "fully automatic"
    INTERACTIVE = "interactive"
    UNDETERMINED = "undetermined"


class WorkerComparability(StrEnum):
    """Closed timing-environment classification for every execution worker."""

    NATIVE_LINUX_COMPARABLE = "native-linux-comparable"
    APPROVED_VIRTUALIZED_COMPARABLE = "approved-virtualized-comparable"
    VIRTUALIZED_NOT_COMPARABLE = "virtualized-not-comparable"
    EMULATED_NOT_COMPARABLE = "emulated-not-comparable"
    UNKNOWN = "unknown"

    @property
    def timing_comparable(self) -> bool:
        return self in {
            WorkerComparability.NATIVE_LINUX_COMPARABLE,
            WorkerComparability.APPROVED_VIRTUALIZED_COMPARABLE,
        }


class MutationKind(StrEnum):
    CONTROL = "control"
    SOURCE_IDENTIFIER_RENAMING = "source-level identifier renaming"
    SOURCE_DECLARATION_REORDERING = "source-level declaration reordering"
    SOLVER_SYMBOL_RENAMING = "solver-query-level symbol renaming"
    SOLVER_ASSERTION_SHUFFLING = "solver-query-level assertion shuffling"
    SOLVER_SEED_CHANGE = "solver seed change"
    SOLVER_VERSION_CHANGE = "Solver version change"


class MutationDisposition(StrEnum):
    VALID = "valid"
    INVALID = "invalid"
    NOT_APPLICABLE = "not_applicable"


class ExclusionFlagReason(StrEnum):
    UNSCORED = "unscored"
    INVALID_SPECIFICATION = "invalid-specification"
    INVALID_SETTINGS = "invalid-settings"
    INCOMPLETE_ENVIRONMENT = "incomplete-environment"
    INCOMPLETE_ARTIFACTS = "incomplete-artifacts"
    COLLECTION_FAILED = "collection-failed"
    TESTS_FAILED = "tests-failed"
    TESTS_NOT_EXECUTED = "tests-not-executed"
    FORBIDDEN_INTERACTIVE_PROOF = "forbidden-interactive-proof"
    UNDECLARED_ESCAPE_HATCH = "undeclared-escape-hatch"
    FORBIDDEN_ESCAPE_HATCH = "forbidden-escape-hatch"
    UNEQUAL_TRAINING = "unequal-training"
    UNASSIGNED_PARTICIPANT = "unassigned-participant"
    PILOT = "pilot"
    REPRODUCTION = "reproduction"
    GATE_INCOMPLETE = "gate-incomplete"
