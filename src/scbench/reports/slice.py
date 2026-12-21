"""Condition-scoped access to Run-based reporting and aggregation."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Generic, TypeVar

from scbench.core import ExperimentalCondition
from scbench.store import RecordEnvelope

T = TypeVar("T")
K = TypeVar("K")


class ConditionSliceError(ValueError):
    """Raised before any output when selected Runs do not have one condition."""

    def __init__(self, counts: Mapping[str, int]):
        self.counts = dict(sorted(counts.items()))
        summary = ", ".join(f"{condition}={count}" for condition, count in self.counts.items())
        super().__init__(f"Run selection mixes Experimental_Conditions: {summary}")


def _condition_of(record: Any) -> ExperimentalCondition:
    if isinstance(record, RecordEnvelope):
        record = record.decoded_payload()
    if isinstance(record, Mapping):
        value = record.get("experimental_condition")
    else:
        value = getattr(record, "experimental_condition", None)
    try:
        return value if isinstance(value, ExperimentalCondition) else ExperimentalCondition(value)
    except (TypeError, ValueError) as error:
        raise ValueError("every selected Run must state one valid Experimental_Condition") from error


@dataclass(frozen=True, slots=True, init=False)
class ConditionSlice(Generic[T]):
    """An immutable selection whose condition is explicit even when it is empty.

    Report, comparison, and derived-metric code accepts this type rather than a
    bare Run iterable. Filtering and grouping preserve the condition scope.
    """

    condition: ExperimentalCondition
    runs: tuple[T, ...]

    def __init__(self, condition: ExperimentalCondition | str, runs: Iterable[T] = ()) -> None:
        selected_condition = ExperimentalCondition(condition)
        selected_runs = tuple(runs)
        counts = Counter(_condition_of(run).value for run in selected_runs)
        if selected_runs and (len(counts) != 1 or selected_condition.value not in counts):
            # Include an explicit zero for the requested condition to make an
            # accidentally selected opposite-condition population unambiguous.
            counts.setdefault(selected_condition.value, 0)
            raise ConditionSliceError(counts)
        object.__setattr__(self, "condition", selected_condition)
        object.__setattr__(self, "runs", selected_runs)

    @property
    def count(self) -> int:
        return len(self.runs)

    def where(self, predicate: Callable[[T], bool]) -> "ConditionSlice[T]":
        return ConditionSlice(self.condition, (run for run in self.runs if predicate(run)))

    def group_by(self, key: Callable[[T], K]) -> dict[K, "ConditionSlice[T]"]:
        groups: dict[K, list[T]] = {}
        for run in self.runs:
            groups.setdefault(key(run), []).append(run)
        return {group: ConditionSlice(self.condition, values) for group, values in groups.items()}

    def map(self, function: Callable[[T], K]) -> tuple[K, ...]:
        return tuple(function(run) for run in self.runs)

    def require_same_condition(self, other: "ConditionSlice[Any]") -> None:
        if self.condition != other.condition:
            raise ConditionSliceError({self.condition.value: self.count, other.condition.value: other.count})
