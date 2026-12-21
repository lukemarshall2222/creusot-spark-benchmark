"""Run reproduction planning, comparison, and recording."""

from scbench.reproduce.compare import (
    append_reproduction_record,
    compare_archived_run_records,
    compare_run_records,
    comparison_matches,
    finalize_reproduction_record,
    root_goal_outcomes,
)
from scbench.reproduce.planner import (
    ArchivedMutationRegenerator,
    ArchivedSourceEntry,
    MutationRegenerator,
    ReproductionInventory,
    ReproductionPlan,
    ReproductionPlanner,
    ReproductionPlanningOutcome,
)

from scbench.reproduce.service import (
    ReproductionExecutor,
    ReproductionService,
    ReproductionServiceResult,
)

__all__ = [
    "ArchivedMutationRegenerator",
    "ArchivedSourceEntry",
    "MutationRegenerator",
    "ReproductionInventory",
    "ReproductionPlan",
    "ReproductionPlanner",
    "ReproductionPlanningOutcome",
    "ReproductionExecutor",
    "ReproductionService",
    "ReproductionServiceResult",
    "append_reproduction_record",
    "compare_archived_run_records",
    "compare_run_records",
    "comparison_matches",
    "finalize_reproduction_record",
    "root_goal_outcomes",
]
