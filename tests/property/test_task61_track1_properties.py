from __future__ import annotations

import math
from collections import Counter

from hypothesis import given
from hypothesis import strategies as st


def _insertion_sort(values: list[int]) -> list[int]:
    result = values.copy()
    for index in range(1, len(result)):
        current = index
        while current > 0 and result[current - 1] > result[current]:
            result[current - 1], result[current] = result[current], result[current - 1]
            current -= 1
    return result


@given(st.lists(st.integers(min_value=-(2**31), max_value=2**31 - 1), max_size=32))
def test_property_track1_insertion_sort_preserves_length_order_and_multiset(values: list[int]) -> None:
    """**Validates: Requirements 6.15**"""
    result = _insertion_sort(values)
    assert len(result) == len(values)
    assert all(result[index - 1] <= result[index] for index in range(1, len(result)))
    assert Counter(result) == Counter(values)


@st.composite
def max_heap_with_reserved_slot(draw: st.DrawFn) -> tuple[list[int], int]:
    size = draw(st.integers(min_value=1, max_value=32))
    data = [draw(st.integers(min_value=-(2**31), max_value=2**31 - 1))]
    for index in range(1, size - 1):
        data.append(draw(st.integers(min_value=-(2**31), max_value=data[(index - 1) // 2])))
    if size > 1:
        data.append(draw(st.integers(min_value=-(2**31), max_value=2**31 - 1)))
    item = draw(st.integers(min_value=-(2**31), max_value=2**31 - 1))
    return data, item


@given(max_heap_with_reserved_slot())
def test_property_track1_heap_push_preserves_exact_contents_and_restores_order(case: tuple[list[int], int]) -> None:
    """**Validates: Requirements 6.15**"""
    before, item = case
    result = before.copy()
    index = len(result) - 1
    result[index] = item
    while index > 0:
        parent = (index - 1) // 2
        if result[parent] >= result[index]:
            break
        result[parent], result[index] = result[index], result[parent]
        index = parent
    assert len(result) == len(before)
    assert Counter(result) == Counter([*before[:-1], item])
    assert all(result[child] <= result[(child - 1) // 2] for child in range(1, len(result)))
    assert result[0] == max(result)


@given(
    st.integers(min_value=0, max_value=2**31 - 1),
    st.integers(min_value=0, max_value=2**31 - 1),
)
def test_property_track1_euclidean_gcd_meets_precise_divisor_definition(left: int, right: int) -> None:
    """**Validates: Requirements 6.15**"""
    a, b = left, right
    while b:
        a, b = b, a % b
    result = a
    assert result == math.gcd(left, right)
    assert (result == 0) == (left == 0 and right == 0)
    if result:
        assert left % result == 0 and right % result == 0
    common_divisors = [d for d in range(1, min(left, right, 256) + 1) if left % d == 0 and right % d == 0]
    assert all(result % divisor == 0 for divisor in common_divisors)
