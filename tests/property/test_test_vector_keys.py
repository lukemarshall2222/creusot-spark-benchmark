from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from hypothesis import given, strategies as st

from scbench.adapters.fake import FakeToolAdapter
from scbench.config.models import TestConfiguration
from scbench.core import RunStatus
from scbench.corpus.models import TestVector
from scbench.execution.test_vectors import (
    CallableTestExecutor,
    TestBuildResult,
    TestVectorRunner,
    VectorObservation,
)


# Feature: spark-creusot-controlled-benchmark, Property 4: Test result keys equal the Task's Test Vector keys
# **Validates: Requirements 3.4, 12.2**
@given(st.lists(st.text(min_size=1, alphabet=st.characters(min_codepoint=97, max_codepoint=122)), min_size=1, max_size=20, unique=True))
def test_test_result_keys_equal_task_vector_keys(keys: list[str]) -> None:
    vectors = tuple(
        TestVector.model_validate({
            "test_vector_id": key,
            "input": {"kind": "json", "value": key},
            "expected_output": {"kind": "json", "value": key},
            "expected_error": None,
        })
        for key in keys
    )
    configuration = TestConfiguration.model_validate({
        "tool": "Creusot",
        "build": {"compiler": "fake-cc", "compiler_version": "1", "flags": [], "optimization_level": None},
        "runtime_checks_enabled": True,
        "per_vector_time_limit": 10,
        "output_comparison": {"kind": "exact-json", "absolute_tolerance": None, "relative_tolerance": None},
        "error_comparison_rule": "exact",
    })
    executor = CallableTestExecutor(
        lambda plan, config, root: TestBuildResult(succeeded=True, executable="fake"),
        lambda build, vector, timeout, root: VectorObservation(completed=True, output=vector.expected_output),
    )
    with TemporaryDirectory() as directory:
        result = TestVectorRunner(FakeToolAdapter(), executor).run(
            task=object(), solution=object(), vectors=vectors, configuration=configuration,
            verification_status=RunStatus.COMPLETED, output_root=Path(directory),
        )
    assert [item.test_vector_id for item in result.results] == keys
