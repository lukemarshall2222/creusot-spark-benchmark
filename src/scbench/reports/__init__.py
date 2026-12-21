"""Condition-scoped report construction."""

from scbench.reports.builder import (
    EnvironmentIdentity,
    ReportRun,
    TrackReport,
    build_track_report,
)
from scbench.reports.goal_level import GoalLevelComparison, GoalRun, build_goal_level_comparisons
from scbench.reports.slice import ConditionSlice, ConditionSliceError
from scbench.reports.tracks import TrackSection, TrackSections, build_track_sections

__all__ = [
    "ConditionSlice",
    "ConditionSliceError",
    "EnvironmentIdentity",
    "GoalLevelComparison",
    "GoalRun",
    "ReportRun",
    "TrackReport",
    "TrackSection",
    "TrackSections",
    "build_goal_level_comparisons",
    "build_track_report",
    "build_track_sections",
]
