from __future__ import annotations

from hypothesis import given, settings, strategies as st

from scbench.solvers.drivers import hash_driver_graph


@st.composite
def driver_graphs(draw):
    size = draw(st.integers(min_value=2, max_value=8))
    cyclic = draw(st.booleans())
    names = [f"driver-{index}.drv" for index in range(size)]
    payloads = draw(
        st.lists(st.binary(min_size=1, max_size=24), min_size=size, max_size=size)
    )
    files = dict(zip(names, payloads, strict=True))
    imports: dict[str, tuple[str, ...]] = {}
    for index, name in enumerate(names):
        available = names[index + 1 :]
        selected = draw(st.lists(st.sampled_from(available), unique=True)) if available else []
        imports[name] = tuple(selected)
    # Keep every generated file reachable, while retaining additional random edges.
    for index in range(size - 1):
        imports[names[index]] = tuple(sorted(set(imports[names[index]]) | {names[index + 1]}))
    if cyclic:
        imports[names[-1]] = (names[0],)
    return names[0], files, imports, cyclic


# Feature: spark-creusot-controlled-benchmark, Property 10: Solver driver bundle hashes cover their complete import closure.
# **Validates: Requirements 7.7, 18.5, 18.8**
@settings(max_examples=100)
@given(driver_graphs())
def test_solver_driver_bundle_hash_covers_complete_import_closure(graph) -> None:
    root, files, imports, _cyclic = graph
    first = hash_driver_graph(
        driver_name="solver-driver", root=root, files=files, imports=imports
    )
    reversed_files = dict(reversed(tuple(files.items())))
    reversed_imports = {
        name: tuple(reversed(dependencies))
        for name, dependencies in reversed(tuple(imports.items()))
    }
    reordered = hash_driver_graph(
        driver_name="solver-driver",
        root=root,
        files=reversed_files,
        imports=reversed_imports,
    )

    assert first.bundle_hash.state == "value"
    assert first.bundle_hash == reordered.bundle_hash
    assert len(first.files) == len(files)
    assert len({item.path for item in first.files}) == len(files)

    changed_files = dict(files)
    changed_name = sorted(files)[-1]
    changed_files[changed_name] += b"\x00changed"
    bytes_changed = hash_driver_graph(
        driver_name="solver-driver", root=root, files=changed_files, imports=imports
    )
    assert bytes_changed.bundle_hash != first.bundle_hash

    expanded_files = dict(files)
    expanded_files["new-import.drv"] = b"new reachable driver bytes"
    expanded_imports = dict(imports)
    expanded_imports[root] = tuple(imports[root]) + ("new-import.drv",)
    membership_changed = hash_driver_graph(
        driver_name="solver-driver",
        root=root,
        files=expanded_files,
        imports=expanded_imports,
    )
    assert membership_changed.bundle_hash != first.bundle_hash
