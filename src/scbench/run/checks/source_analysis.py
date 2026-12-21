"""Pre-start Specification_Hash computation and scored-run capability policy."""

from __future__ import annotations

from scbench.run.models import CheckFailure
from scbench.run.prestart import CheckRegistry, PreStartContext
from scbench.source import analyze_specification, load_git_source_tree, resolve_source_rule_set


def register_source_analysis_check(registry: CheckRegistry) -> None:
    @registry.check(
        "specification-hash",
        depends_on=("commit-resolution", "adapter-registration", "request-values"),
    )
    def specification_hash(context: PreStartContext) -> tuple[CheckFailure, ...]:
        assert context.adapter is not None
        tool = context.request.valid_tool()
        commit = context.state.get("full_commit", context.request.solution_commit)
        if tool is None or commit is None or context.repository_path is None:
            return ()
        rules = resolve_source_rule_set(context.configuration, tool, context.adapter.manifest)
        snapshot = load_git_source_tree(context.repository_path, commit)
        analysis = analyze_specification(
            context.adapter,
            snapshot.files,
            rules.specification,
            pilot_capability_run=context.pilot_run,
        )
        context.state["source_tree_snapshot"] = snapshot
        context.state["source_rule_set"] = rules
        context.state["specification_analysis"] = analysis
        if analysis.refused:
            return (
                CheckFailure(
                    code="syntax-only-specification-extraction",
                    message="Scored Runs require name-resolved specification extraction",
                    details={"reasons": list(analysis.missing_reasons)},
                ),
            )
        if (
            not context.pilot_run
            and not context.adapter.manifest.capabilities.name_resolved_specification_extraction
        ):
            return (
                CheckFailure(
                    code="name-resolved-specification-capability-missing",
                    message=(
                        "The pinned adapter lacks name-resolved specification extraction and "
                        "is limited to Pilot capability Runs"
                    ),
                ),
            )
        return ()
