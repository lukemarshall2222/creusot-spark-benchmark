from __future__ import annotations

from hypothesis import given, settings, strategies as st

from scbench.adapters.fake import FakeToolAdapter
from scbench.adapters.fake.common import fake_rule
from scbench.source import SpecificationExtractionRules, analyze_specification


identifiers = st.text(
    alphabet=st.sampled_from(tuple("abcdefghijklmnopqrstuvwxyz")),
    min_size=1,
    max_size=12,
)
bodies = st.text(
    alphabet=st.sampled_from(tuple("abcdefghijklmnopqrstuvwxyz0123456789+-*/<>=() ")),
    min_size=1,
    max_size=30,
).filter(lambda value: bool(value.strip()))
unselected_lines = st.lists(
    st.one_of(
        identifiers.map(lambda value: f"fn {value}"),
        identifiers.map(lambda value: f"assertion {value}: true"),
        st.just("# an unselected comment"),
        st.just(""),
    ),
    max_size=8,
)


# Feature: spark-creusot-controlled-benchmark, Property 28: Specification hashing ignores only nonselected edits
# **Validates: Requirements 31.1, 31.2, 31.3, 31.4**
@settings(max_examples=100)
@given(
    name=identifiers,
    body=bodies,
    first_unselected=unselected_lines,
    second_unselected=unselected_lines,
)
def test_specification_hashing_ignores_only_nonselected_edits(
    name: str,
    body: str,
    first_unselected: list[str],
    second_unselected: list[str],
) -> None:
    adapter = FakeToolAdapter()
    rules = SpecificationExtractionRules(rule=fake_rule("property-28", "1"))
    base_line = f"contract {name}: {body.strip()}"
    base = {"main.toy": "\n".join((base_line, *first_unselected)) + "\n"}
    nonselected_edit = {
        "main.toy": "\n".join(
            (f"  contract   {name}   :   {body.strip()}   # layout/comment edit", *second_unselected)
        )
        + "\n"
    }
    semantic_edit = {
        "main.toy": "\n".join((f"contract {name}: ({body.strip()}) changed", *first_unselected))
        + "\n"
    }
    unresolved = {
        "main.toy": f"contract {name} uses absent_dependency: {body.strip()}\n"
    }

    original = analyze_specification(adapter, base, rules)
    same = analyze_specification(adapter, nonselected_edit, rules)
    changed = analyze_specification(adapter, semantic_edit, rules)
    failed = analyze_specification(adapter, unresolved, rules)

    assert original.specification_hash.state == "value"
    assert same.specification_hash == original.specification_hash
    assert changed.specification_hash.state == "value"
    assert changed.specification_hash != original.specification_hash
    assert failed.specification_hash.state == "unavailable"
    assert failed.missing_reasons
