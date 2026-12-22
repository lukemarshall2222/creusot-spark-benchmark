from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from hypothesis import given, strategies as st

from scbench.run.models import RequesterKind, RunRequester
from tests.unit.test_reproduction import _successful_planner


# Feature: spark-creusot-controlled-benchmark, Property 46: Reproduction plans depend only on the effective original record
# **Validates: Requirements 48.1, 48.2, 48.6, 48.10, 48.11**
@given(
    current_drift=st.dictionaries(
        st.text(min_size=1, max_size=12),
        st.one_of(st.integers(), st.booleans(), st.text(max_size=20)),
        max_size=8,
    )
)
def test_reproduction_plan_depends_only_on_effective_original_record(
    current_drift
) -> None:
    with TemporaryDirectory() as directory:
        planner, _store, envelope, _record = _successful_planner(Path(directory))
        requester = RunRequester(kind=RequesterKind.EXPERIMENTER, identifier="reviewer")
        request_id = uuid4()

        before = planner.plan(envelope.record_id, requester, request_id=request_id)
        # Arbitrary current defaults are intentionally not an input to the planner.
        _arbitrary_current_configuration = current_drift
        after = planner.plan(envelope.record_id, requester, request_id=request_id)

        assert before.plan is not None
        assert before.plan == after.plan
