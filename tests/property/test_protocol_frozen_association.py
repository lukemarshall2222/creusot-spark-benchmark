from __future__ import annotations

from uuid import uuid4

from hypothesis import given, settings, strategies as st

from scbench.core import Hash, Tool, Unavailable, VersionedRuleRef, content_hash
from scbench.protocol import FrozenCheckResult, FrozenSpecification, SignOffService
from scbench.source import SpecificationAnalysis
from scbench.store import InMemoryResultsStore, RecordType
from tests.corpus_helpers import hash_data


def digest(seed: str) -> Hash:
    return Hash.from_hex(content_hash("property-29", seed.encode()))


def rule() -> VersionedRuleRef:
    return VersionedRuleRef(id="rule", version="1", content_hash=hash_data("rule"))


class UnusedCorpus:
    pass


class UnusedResolver:
    pass


# Feature: spark-creusot-controlled-benchmark, Property 29: Frozen Specification association selects the newest equal hash
# **Validates: Requirements 31.5, 31.6, 31.7, 31.8**
@settings(max_examples=100)
@given(
    frozen_seeds=st.lists(st.integers(min_value=0, max_value=6), min_size=1, max_size=10),
    run_seed=st.integers(min_value=0, max_value=7),
    current_keys=st.sets(st.sampled_from(("a", "b", "c", "d")), max_size=4),
)
def test_frozen_association_selects_newest_equal_hash(
    frozen_seeds: list[int], run_seed: int, current_keys: set[str]
) -> None:
    store = InMemoryResultsStore()
    service = SignOffService(store, UnusedCorpus(), UnusedResolver())  # type: ignore[arg-type]
    envelopes = []
    for index, seed in enumerate(frozen_seeds):
        frozen = FrozenSpecification(
            task_id="task",
            task_version="1",
            tool=Tool.GNATPROVE,
            tool_version="1",
            commit=f"{index + 1:040x}",
            specification_hash=digest(str(seed)),
            extraction_rule=rule(),
            element_merkle_map={"a": digest(f"element-{seed}")},
            sign_off_id=uuid4(),
            sign_off_write_sequence=index + 1,
        )
        envelopes.append(
            store.append(
                RecordType.FROZEN_SPECIFICATION,
                "frozen-specification-v1",
                frozen,
                idempotency_key=f"frozen-{index}",
            )
        )
    analysis = SpecificationAnalysis(
        specification_hash=Unavailable.with_value(digest(str(run_seed))),
        extraction_rule=rule(),
        extraction_mode="name-resolved",
        element_merkle_map={key: digest(f"current-{key}") for key in current_keys},
    )
    start = len(store.records()) + 1
    result = service.check_frozen_specification(
        task_id="task",
        task_version="1",
        tool=Tool.GNATPROVE,
        tool_version="1",
        analysis=analysis,
        run_start_write_sequence=start,
    )
    equal_indices = [
        index for index, seed in enumerate(frozen_seeds) if seed == run_seed
    ]
    if equal_indices:
        expected = envelopes[max(equal_indices)].record_id
        assert result.associated_frozen_specification_id == expected
        assert result.exclusion_reason is None
    else:
        assert result.associated_frozen_specification_id is None
        assert result.exclusion_reason.value == "invalid-specification"
        latest = FrozenSpecification.model_validate(envelopes[-1].decoded_payload())
        old_keys = set(latest.element_merkle_map)
        assert result.diff.added == tuple(sorted(current_keys - old_keys))
        assert result.diff.removed == tuple(sorted(old_keys - current_keys))
        assert result.diff.modified == tuple(
            sorted(
                key
                for key in current_keys & old_keys
                if analysis.element_merkle_map[key] != latest.element_merkle_map[key]
            )
        )

    stable = service.check_frozen_specification(
        task_id="task",
        task_version="1",
        tool=Tool.GNATPROVE,
        tool_version="1",
        analysis=analysis,
        run_start_write_sequence=len(store.records()) + 1,
        existing_association=result,
    )
    assert stable == result
