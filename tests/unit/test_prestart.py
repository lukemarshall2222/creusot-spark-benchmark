from __future__ import annotations

from datetime import datetime, timezone

from scbench.run.models import CheckFailure, CheckStatus
from scbench.run.prestart import CheckRegistry, PreStartContext, PreStartEngine
from scbench.store import InMemoryResultsStore, RecordType
from tests.run_helpers import configuration_hash, request, run_configuration


def test_engine_evaluates_independent_checks_blocks_dependents_and_appends_one_refusal() -> None:
    registry = CheckRegistry()

    @registry.check("first")
    def first(_context: PreStartContext):
        return (CheckFailure(code="first-failed", message="first failed"),)

    @registry.check("independent")
    def independent(_context: PreStartContext):
        return (CheckFailure(code="second-failed", message="second failed"),)

    @registry.check("blocked", depends_on=("first",))
    def blocked(_context: PreStartContext):  # pragma: no cover - engine must not invoke it
        raise AssertionError("blocked check executed")

    store = InMemoryResultsStore()
    context = PreStartContext(
        request=request(),
        configuration=run_configuration(),
        configuration_hash=configuration_hash(),
        results_store=store,
    )
    starts: list[str] = []
    clock = lambda: datetime(2025, 1, 1, tzinfo=timezone.utc)
    engine = PreStartEngine(registry, clock=clock)

    first_result = engine.evaluate(
        context, process_starter=lambda _context: starts.append("started")
    )
    second_result = engine.evaluate(
        context, process_starter=lambda _context: starts.append("started")
    )

    assert not first_result.passed and not second_result.passed
    assert starts == []
    statuses = {result.check_name: result.status for result in first_result.results}
    assert statuses == {
        "first": CheckStatus.FAILED,
        "independent": CheckStatus.FAILED,
        "blocked": CheckStatus.NOT_EVALUATED,
    }
    blocked_result = next(result for result in first_result.results if result.check_name == "blocked")
    assert blocked_result.failed_prerequisites == ("first",)
    assert len(store.records(RecordType.REFUSED_RUN)) == 1
    refused = first_result.refused_record
    assert refused is not None
    assert refused.request == context.request
    assert refused.configuration.version == "study-1"
    assert refused.configuration.content_hash == configuration_hash()
    assert refused.no_verification_process_started is True
    assert {result.check_name for result in refused.failed_checks} == {"first", "independent"}
    assert {result.check_name for result in refused.blocked_checks} == {"blocked"}


def test_engine_starts_process_only_after_all_checks_pass() -> None:
    registry = CheckRegistry()

    @registry.check("ok")
    def ok(_context: PreStartContext):
        return ()

    context = PreStartContext(
        request=request(),
        configuration=run_configuration(),
        configuration_hash=configuration_hash(),
        results_store=InMemoryResultsStore(),
    )

    outcome = PreStartEngine(registry).evaluate(
        context, process_starter=lambda _context: "process-started"
    )

    assert outcome.passed
    assert outcome.process_result == "process-started"
    assert context.results_store.records(RecordType.REFUSED_RUN) == ()
