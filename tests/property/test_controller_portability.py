from __future__ import annotations

import hashlib

from hypothesis import given, settings, strategies as st

from scbench.config.models import PathPortabilityRules
from scbench.controller import (
    PathPortabilityService,
    PortableSourceFile,
    build_portable_snapshot,
    verify_portable_snapshot_round_trip,
)


RULES = PathPortabilityRules(
    rule_id="portable-posix",
    version="1",
    unicode_normalization="NFC",
    case_folding="unicode-default",
    linux_incompatible_names=frozenset({"lost+found"}),
    maximum_segment_utf8_bytes=255,
    executable_designation="boolean",
)

_SAFE_TEXT = st.text(
    alphabet=st.sampled_from(tuple("abcdefghijklmnopqrstuvwxyz0123456789-éλ中")),
    min_size=1,
    max_size=24,
)


# Feature: spark-creusot-controlled-benchmark, Property 49: Portable paths are collision-safe and round-trip exactly
# **Validates: Requirements 49.5, 49.6, 49.7**
@given(
    names=st.lists(_SAFE_TEXT, min_size=0, max_size=20),
    contents=st.lists(st.binary(max_size=256), min_size=0, max_size=20),
    executable_bits=st.lists(st.booleans(), min_size=0, max_size=20),
    collision_name=st.text(
        alphabet=st.sampled_from(tuple("abcdefghijklmnopqrstuvwxyz")),
        min_size=1,
        max_size=20,
    ),
)
@settings(max_examples=100)
def test_property_49_portable_paths_are_collision_safe_and_round_trip_exactly(
    names: list[str],
    contents: list[bytes],
    executable_bits: list[bool],
    collision_name: str,
) -> None:
    count = min(len(names), len(contents), len(executable_bits))
    files = tuple(
        PortableSourceFile(
            original_path=f"src/{index:03d}-{names[index]}.txt",
            content=contents[index],
            executable=executable_bits[index],
        )
        for index in range(count)
    )

    snapshot = build_portable_snapshot(files, RULES)
    round_trip = verify_portable_snapshot_round_trip(
        snapshot.manifest, snapshot.files, RULES
    )
    case_collision = PathPortabilityService(RULES).validate(
        [f"src/{collision_name.lower()}.rs", f"SRC/{collision_name.upper()}.RS"]
    )
    normalization_collision = PathPortabilityService(RULES).validate(
        ["src/café.rs", "src/cafe\u0301.rs"]
    )

    assert round_trip.valid
    assert tuple(item.original_path for item in snapshot.manifest.entries) == tuple(
        sorted((item.original_path for item in files), key=lambda value: value.encode("utf-8"))
    )
    by_path = {item.original_path: item for item in snapshot.files}
    assert all(
        entry.content_hash.hex == hashlib.sha256(by_path[entry.original_path].content).hexdigest()
        and entry.byte_size == len(by_path[entry.original_path].content)
        and entry.executable == by_path[entry.original_path].executable
        for entry in snapshot.manifest.entries
    )
    assert {item.code for item in case_collision.violations} == {
        "portable-path-collision"
    }
    assert {item.path for item in case_collision.violations} == {
        f"src/{collision_name.lower()}.rs",
        f"SRC/{collision_name.upper()}.RS",
    }
    assert {item.code for item in normalization_collision.violations} == {
        "portable-path-collision"
    }
