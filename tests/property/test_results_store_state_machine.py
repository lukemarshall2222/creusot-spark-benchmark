from __future__ import annotations

from copy import deepcopy

from hypothesis import settings, strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, precondition, rule

from scbench.store import ImmutabilityError, InMemoryResultsStore, RecordType


# Feature: spark-creusot-controlled-benchmark, Property 11: Append-only writes preserve every prior record
# **Validates: Requirements 13.1, 13.2, 13.3, 13.4, 13.7**
class AppendOnlyStateMachine(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.store = InMemoryResultsStore()
        self.prior_records: dict[object, object] = {}
        self.append_index = 0

    @rule(
        record_type=st.sampled_from(
            [RecordType.RUN, RecordType.REFUSED_RUN, RecordType.DERIVED_METRIC]
        ),
        value=st.integers(min_value=-(2**63), max_value=2**63 - 1),
        label=st.text(min_size=0, max_size=24),
    )
    def append_record(self, record_type: RecordType, value: int, label: str) -> None:
        self.append_index += 1
        before = tuple(self.store.records())
        record = self.store.append(
            record_type,
            "property-v1",
            {"value": value, "label": label},
            idempotency_key=f"append-{self.append_index}",
        )
        assert self.store.records()[:-1] == before
        assert self.store.records()[-1] == record
        self.prior_records[record.record_id] = deepcopy(record)

    @precondition(lambda self: bool(self.prior_records))
    @rule(operation=st.sampled_from(["modify", "overwrite", "delete", "truncate"]))
    def reject_mutation(self, operation: str) -> None:
        record_id = next(iter(self.prior_records))
        expected = self.prior_records[record_id]
        before_target = self.store.get(record_id)
        try:
            self.store.reject_immutable_operation(operation, record_id, "property-test")
        except ImmutabilityError:
            pass
        else:  # pragma: no cover - operation must be rejected
            raise AssertionError("immutable operation was accepted")
        assert before_target == expected == self.store.get(record_id)
        assert self.store.records()[-1].record_type == RecordType.AUDIT
        audit = self.store.records()[-1]
        self.prior_records[audit.record_id] = deepcopy(audit)

    @invariant()
    def every_prior_record_remains_byte_for_byte_unchanged(self) -> None:
        for record_id, expected in self.prior_records.items():
            assert self.store.get(record_id) == expected


AppendOnlyStateMachine.TestCase.settings = settings(
    max_examples=100,
    stateful_step_count=20,
    deadline=None,
)
TestAppendOnlyStateMachine = AppendOnlyStateMachine.TestCase
