"""Condition-scoped report construction."""

from scbench.reports.builder import (
    CrossToolTimingComparison,
    EnvironmentIdentity,
    ReportRun,
    TimingOmissionCount,
    TrackReport,
    build_track_report,
    compare_cross_tool_timing,
)
from scbench.reports.goal_level import GoalLevelComparison, GoalRun, build_goal_level_comparisons
from scbench.reports.slice import ConditionSlice, ConditionSliceError
from scbench.reports.tracks import TrackSection, TrackSections, build_track_sections

__all__ = [
    "ConditionSlice",
    "ConditionSliceError",
    "CrossToolTimingComparison",
    "EnvironmentIdentity",
    "GoalLevelComparison",
    "GoalRun",
    "ReportRun",
    "TimingOmissionCount",
    "TrackReport",
    "TrackSection",
    "TrackSections",
    "build_goal_level_comparisons",
    "build_track_report",
    "compare_cross_tool_timing",
    "build_track_sections",
]
