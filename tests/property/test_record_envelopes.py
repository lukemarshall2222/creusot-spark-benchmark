from __future__ import annotations

from hypothesis import given, settings, strategies as st

from scbench.store import (
    InMemoryResultsStore,
    RecordType,
    envelope_digest,
    payload_digest,
)


# Feature: spark-creusot-controlled-benchmark, Property 12: Record envelopes have unique contiguous identities and valid hashes
# **Validates: Requirements 13.2, 13.6, 13.10**
@settings(max_examples=100, deadline=None)
@given(
    payloads=st.lists(
        st.dictionaries(
            st.text(min_size=1, max_size=12),
            st.one_of(
                st.none(),
                st.booleans(),
                st.integers(min_value=-(2**63), max_value=2**63 - 1),
                st.text(max_size=24),
            ),
            max_size=6,
        ),
        max_size=20,
    )
)
def test_record_envelopes_have_contiguous_identities_and_valid_hashes(
    payloads: list[dict[str, object]],
) -> None:
    store = InMemoryResultsStore()
    records = [
        store.append(
            RecordType.RUN,
            "property-v1",
            payload,
            idempotency_key=f"payload-{index}",
        )
        for index, payload in enumerate(payloads)
    ]

    assert len({record.record_id for record in records}) == len(records)
    assert [record.write_sequence for record in records] == list(
        range(1, len(records) + 1)
    )
    for record in records:
        assert record.write_timestamp_utc.root.utcoffset().total_seconds() == 0
        assert record.write_timestamp_utc.root.microsecond % 1_000 == 0
        assert payload_digest(record.canonical_payload_bytes) == record.payload_hash
        assert envelope_digest(
            record_id=record.record_id,
            record_type=record.record_type,
            schema_version=record.schema_version,
            write_sequence=record.write_sequence,
            write_timestamp_utc=record.write_timestamp_utc,
            payload_hash=record.payload_hash,
        ) == record.content_hash
