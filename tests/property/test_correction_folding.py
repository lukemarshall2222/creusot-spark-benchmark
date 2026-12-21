from __future__ import annotations

from hypothesis import given, settings, strategies as st

from scbench.store import (
    CorrectionRejected,
    CorrectionService,
    InMemoryResultsStore,
    RecordType,
    effective_record,
    original_value_hash,
)


# Feature: spark-creusot-controlled-benchmark, Property 13: Correction folding is deterministic and non-destructive
# **Validates: Requirements 4.7, 13.4, 13.5, 13.9, 35.6, 45.7, 48.10**
@settings(max_examples=100, deadline=None)
@given(
    original=st.integers(min_value=-(2**31), max_value=2**31 - 1),
    replacements=st.lists(
        st.integers(min_value=-(2**31), max_value=2**31 - 1),
        min_size=1,
        max_size=12,
    ),
)
def test_correction_folding_is_deterministic_and_non_destructive(
    original: int,
    replacements: list[int],
) -> None:
    store = InMemoryResultsStore()
    source = store.append(
        RecordType.RUN,
        "property-v1",
        {
            "experimental_condition": "controlled",
            "metric": original,
            "exclusion_flags": [],
        },
        idempotency_key="source",
    )
    original_envelope = source.model_copy(deep=True)
    service = CorrectionService(store)
    current = original
    correction_ids = []
    for index, replacement in enumerate(replacements):
        correction = service.submit(
            {
                "target_record_id": source.record_id,
                "changes": [
                    {
                        "field": "/metric",
                        "original_value_hash": original_value_hash(current),
                        "replacement": replacement,
                    }
                ],
                "reason": f"generated correction {index}",
                "corrector": "hypothesis/1",
            },
            idempotency_key=f"correction-{index}",
        )
        correction_ids.append(correction.record_id)
        current = replacement

    first_fold = effective_record(store, source.record_id)
    second_fold = effective_record(store, source.record_id)
    assert first_fold == second_fold
    assert first_fold.effective_payload["metric"] == replacements[-1]
    assert first_fold.original_values == {"/metric": original}
    assert first_fold.correction_ids == tuple(correction_ids)
    assert store.get(source.record_id) == original_envelope

    try:
        service.submit(
            {
                "target_record_id": source.record_id,
                "changes": [
                    {
                        "field": "/experimental_condition",
                        "original_value_hash": original_value_hash("controlled"),
                        "replacement": "out-of-the-box",
                    }
                ],
                "reason": "forbidden",
                "corrector": "hypothesis/1",
            },
            idempotency_key="forbidden-condition",
        )
    except CorrectionRejected:
        pass
    else:  # pragma: no cover - condition must never be mutable
        raise AssertionError("Experimental_Condition correction was accepted")
    assert store.get(source.record_id) == original_envelope
