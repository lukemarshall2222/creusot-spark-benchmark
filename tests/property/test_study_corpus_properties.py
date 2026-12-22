from __future__ import annotations

import json
import tempfile
from copy import deepcopy
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from scbench.study.corpus import (
    TRACK5_TASKS,
    TRACK6_CHANGES,
    validate_track5_plan,
    validate_track6_plan,
)

ROOT = Path(__file__).resolve().parents[2]
TRACK5 = ROOT / "study/track5/stability-plan.json"
TRACK6 = ROOT / "study/track6/maintenance-plan.json"


@given(st.sampled_from(tuple(range(len(TRACK5_TASKS)))))
def test_property_6_track5_rejects_any_exact_set_substitution(
    changed_index: int,
) -> None:
    """**Validates: Requirements 6.5**"""
    value = deepcopy(json.loads(TRACK5.read_bytes()))
    value["task_ids"][changed_index] = "T9-NOT-IN-FROZEN-STABILITY-SET"
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "track5.json"
        path.write_text(json.dumps(value), encoding="utf-8")

        with pytest.raises(ValueError, match="exact ordered input set"):
            validate_track5_plan(path)


@given(
    st.sampled_from(tuple(TRACK6_CHANGES)),
    st.integers(min_value=0, max_value=2),
    st.sampled_from(("change_id", "slug", "statement")),
)
def test_property_7_track6_rejects_any_ordered_change_mutation(
    task_id: str, changed_index: int, field: str,
) -> None:
    """**Validates: Requirements 6.6–6.11**"""
    value = deepcopy(json.loads(TRACK6.read_bytes()))
    value["tasks"][task_id]["changes"][changed_index][field] += "-changed"
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "track6.json"
        path.write_text(json.dumps(value), encoding="utf-8")

        with pytest.raises(ValueError, match="ordered change series changed"):
            validate_track6_plan(path)
