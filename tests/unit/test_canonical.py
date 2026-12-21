import hashlib
from decimal import Decimal

import pytest

from scbench.core import (
    IEEE_754_SAFE_INTEGER,
    Unavailable,
    canonical_payload_bytes,
    content_hash,
    sort_set_like,
)


def test_unicode_is_utf8_and_map_order_does_not_change_payload() -> None:
    first = {"z": "naïve 🦀", "a": {"β": 2, "α": 1}}
    second = {"a": {"α": 1, "β": 2}, "z": "naïve 🦀"}

    assert canonical_payload_bytes(first) == canonical_payload_bytes(second)
    assert canonical_payload_bytes(first).decode("utf-8") == (
        '{"a":{"α":1,"β":2},"z":"naïve 🦀"}'
    )


def test_safe_integer_boundary_and_large_integer_encoding() -> None:
    payload = canonical_payload_bytes(
        {
            "minimum_safe": -IEEE_754_SAFE_INTEGER,
            "maximum_safe": IEEE_754_SAFE_INTEGER,
            "below": -IEEE_754_SAFE_INTEGER - 1,
            "above": IEEE_754_SAFE_INTEGER + 1,
        }
    )

    assert payload == (
        b'{"above":"9007199254740992","below":"-9007199254740992",'
        b'"maximum_safe":9007199254740991,"minimum_safe":-9007199254740991}'
    )


def test_decimals_are_canonical_schema_tagged_strings() -> None:
    payload = canonical_payload_bytes(
        {"fraction": Decimal("12.3400"), "negative_zero": Decimal("-0.00")}
    )

    assert payload == b'{"fraction":"12.34","negative_zero":"0"}'


@pytest.mark.parametrize(
    "value",
    [float("nan"), float("inf"), float("-inf"), Decimal("NaN"), Decimal("Infinity")],
)
def test_non_finite_numbers_are_rejected(value: float | Decimal) -> None:
    with pytest.raises(ValueError, match="non-finite|NaN|infinity"):
        canonical_payload_bytes(value)


def test_unavailable_not_applicable_and_zero_remain_distinct() -> None:
    zero = canonical_payload_bytes(Unavailable[int].with_value(0))
    unavailable = canonical_payload_bytes(
        Unavailable[int].unavailable("not-reported")
    )
    not_applicable = canonical_payload_bytes(
        Unavailable[int].not_applicable("wrong-tool")
    )

    assert len({zero, unavailable, not_applicable}) == 3
    assert b'"value":0' in zero
    assert b'"state":"unavailable"' in unavailable
    assert b'"state":"not_applicable"' in not_applicable


def test_set_like_helper_sorts_without_changing_list_order() -> None:
    assert sort_set_like(["z", "a", "m"]) == ["a", "m", "z"]
    assert canonical_payload_bytes([3, 1, 2]) == b"[3,1,2]"
    with pytest.raises(TypeError, match="sort_set_like"):
        canonical_payload_bytes({3, 1, 2})


def test_content_hash_is_domain_separated_lowercase_sha256() -> None:
    payload = b'{"answer":42}'
    expected = hashlib.sha256(b"example-v1\0" + payload).hexdigest()

    assert content_hash("example-v1", payload) == expected
    assert content_hash("other-v1", payload) != expected
    assert len(expected) == 64 and expected == expected.lower()
