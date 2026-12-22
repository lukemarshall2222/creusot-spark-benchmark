from __future__ import annotations

from datetime import date

from hypothesis import given, settings, strategies as st

from scbench.study import DecisionLedgerService, approved_decision_records


# Feature: execute-spark-creusot-study, Property 1: Every Base Open Question is resolved exactly once
# **Validates: Requirements 2.1, 2.2, 2.3, 2.25**
@settings(max_examples=100, deadline=None)
@given(st.permutations(tuple(range(112))))
def test_every_accepted_ledger_resolves_each_question_once(permutation: tuple[int, ...]) -> None:
    records = approved_decision_records(date(2026, 3, 1))
    submitted = tuple(records[index] for index in permutation)

    ledger = DecisionLedgerService().create(submitted)

    assert tuple(record.question_number for record in ledger.records) == tuple(range(1, 113))
    assert len({record.question_number for record in ledger.records}) == 112
    assert all(
        record.decision.strip()
        and record.rationale.strip()
        and record.evidence_sources
        and record.affected_config_paths
        and record.decided_at
        and record.status == "approved"
        for record in ledger.records
    )
