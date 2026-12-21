from __future__ import annotations

import hashlib

from hypothesis import given, settings, strategies as st

from scbench.adapters.evidence import DriverIdentity
from scbench.adapters.fake.common import provenance
from scbench.config.models import SolverIdentity
from scbench.core import Hash, Tool, Unavailable
from scbench.solvers.identity import (
    ControlledSolverIdentityEvidence,
    ToolSolverIdentityEvidence,
    compare_solver_identities,
)


def _hash(text: str) -> Hash:
    return Hash.from_hex(hashlib.sha256(text.encode()).hexdigest())


def _entry(
    *,
    tool: Tool,
    name: str,
    version: str,
    executable_hash: Hash,
    closure_hash: Hash,
    closure_resolved: bool = True,
) -> ToolSolverIdentityEvidence:
    driver = DriverIdentity(
        name="driver",
        bundle_hash=_hash("driver"),
        **provenance("driver.drv", "property-driver"),
    )
    return ToolSolverIdentityEvidence(
        tool=tool,
        solver=name,
        platform_image_manifest_digest=_hash(f"image:{tool.value}"),
        configured_path=f"/opt/{name}",
        resolved_path=Unavailable.with_value(f"/opt/{name}"),
        reported_version=Unavailable.with_value(version),
        executable_hash=Unavailable.with_value(executable_hash),
        closure_hash=Unavailable.with_value(closure_hash),
        driver=Unavailable.with_value(driver),
        closure_resolved=closure_resolved,
    )


# Feature: spark-creusot-controlled-benchmark, Property 9: Controlled solver identity acceptance is exact.
# **Validates: Requirements 7.3, 7.5, 7.6, 7.8**
@settings(max_examples=100)
@given(
    name=st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=12),
    version=st.text(alphabet="0123456789.-abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=16),
    mutation=st.sampled_from(
        [
            "none",
            "gnat-name",
            "gnat-version",
            "gnat-executable",
            "gnat-closure",
            "expected-version",
            "expected-executable",
            "expected-closure",
            "missing-expected",
            "unresolved-closure",
        ]
    ),
)
def test_controlled_solver_identity_acceptance_is_exact(
    name: str, version: str, mutation: str
) -> None:
    executable = _hash(f"exe:{name}:{version}")
    closure = _hash(f"closure:{name}:{version}")
    expected_version = version
    expected_executable = executable
    expected_closure = closure
    gnat_name = name
    gnat_version = version
    gnat_executable = executable
    gnat_closure = closure
    closure_resolved = True
    if mutation == "gnat-name":
        gnat_name = name + "x"
    elif mutation == "gnat-version":
        gnat_version = version + "x"
    elif mutation == "gnat-executable":
        gnat_executable = _hash("different-executable")
    elif mutation == "gnat-closure":
        gnat_closure = _hash("different-closure")
    elif mutation == "expected-version":
        expected_version = version + "x"
    elif mutation == "expected-executable":
        expected_executable = _hash("different-expected-executable")
    elif mutation == "expected-closure":
        expected_closure = _hash("different-expected-closure")
    elif mutation == "unresolved-closure":
        closure_resolved = False

    evidence = ControlledSolverIdentityEvidence(
        entries=(
            _entry(
                tool=Tool.CREUSOT,
                name=name,
                version=version,
                executable_hash=executable,
                closure_hash=closure,
            ),
            _entry(
                tool=Tool.GNATPROVE,
                name=gnat_name,
                version=gnat_version,
                executable_hash=gnat_executable,
                closure_hash=gnat_closure,
                closure_resolved=closure_resolved,
            ),
        )
    )
    expected = {}
    if mutation != "missing-expected":
        expected[name] = SolverIdentity(
            name=name,
            reported_version=expected_version,
            executable_hash=expected_executable,
            runtime_closure_hash=expected_closure,
            runtime_closure=[],
            version_probe=(name, "--version"),
            version_probe_timeout=1000,
        )

    failures = compare_solver_identities((name,), expected, evidence)

    assert (failures == ()) is (mutation == "none")
