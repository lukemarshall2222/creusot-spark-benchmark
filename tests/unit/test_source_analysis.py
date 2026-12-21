from __future__ import annotations

from scbench.adapters.evidence import (
    ConstructSpan,
    ProofAssistantScript,
    ToolReportedTrustedItem,
    TransformationEvidence,
)
from scbench.adapters.fake import FakeToolAdapter
from scbench.adapters.fake.common import fake_rule, provenance
from scbench.adapters.protocol import LineClassificationResult
from scbench.core import InteractiveLabel, LineClass, SourceLocation, Track
from scbench.source import (
    ClassificationRules,
    EscapeHatchCatalog,
    InteractiveProofRules,
    SpecificationExtractionRules,
    analyze_interactive_proof,
    analyze_specification,
    classify_source_lines,
    crosscheck_tool_reports,
    frozen_snapshot,
    inventory_escape_hatches,
)


def specification_rules(
    *, declared: frozenset[str] = frozenset(), mode: str = "name-resolved"
) -> SpecificationExtractionRules:
    return SpecificationExtractionRules(
        rule=fake_rule("fake-specification-extractor"),
        declared_dependencies=declared,
        extraction_mode=mode,
    )


def classification_rules() -> ClassificationRules:
    return ClassificationRules(
        rule=fake_rule("fake-toy-classification"),
        precedence=(
            LineClass.TRUSTED_ESCAPE_HATCH,
            LineClass.FLOW_CONTRACT,
            LineClass.SPECIFICATION,
            LineClass.PROOF_ANNOTATION,
            LineClass.EXECUTABLE_CODE,
        ),
        default_class=LineClass.EXECUTABLE_CODE,
        include_patterns=("*.toy", "**/*.toy"),
    )


def escape_catalog() -> EscapeHatchCatalog:
    return EscapeHatchCatalog(
        rule=fake_rule("fake-toy-escape-hatch-catalog"),
        kinds=("trusted-region", "external-specification", "uncataloged"),
    )


def interactive_rules() -> InteractiveProofRules:
    return InteractiveProofRules(
        rule=fake_rule("fake-interactive-proof-rules"),
        automatic_transformations=frozenset({"simplify"}),
        participant_transformations=frozenset({"split"}),
        script_languages={".v": "Coq"},
    )


def test_specification_fails_closed_on_undeclared_selected_dependency() -> None:
    source = {
        "main.toy": "contract main uses helper: result\nassertion helper: true\n"
    }

    undeclared = analyze_specification(FakeToolAdapter(), source, specification_rules())
    declared = analyze_specification(
        FakeToolAdapter(), source, specification_rules(declared=frozenset({"helper"}))
    )

    assert undeclared.specification_hash.state == "unavailable"
    assert any("undeclared dependency helper" in reason for reason in undeclared.missing_reasons)
    assert declared.specification_hash.state == "value"
    assert set(declared.element_merkle_map) == {"main", "helper"}


def test_syntax_only_extraction_is_pilot_only() -> None:
    source = {"main.toy": "contract main: result\n"}
    rules = specification_rules(mode="syntax-only")

    scored = analyze_specification(FakeToolAdapter(), source, rules)
    pilot = analyze_specification(
        FakeToolAdapter(), source, rules, pilot_capability_run=True
    )

    assert scored.refused
    assert scored.specification_hash.state == "unavailable"
    assert pilot.specification_hash.state == "value"
    assert pilot.extraction_mode == "syntax-only"


def test_specification_hash_binds_extraction_rule_identity_and_version() -> None:
    source = {"main.toy": "contract main: result\n"}
    first = analyze_specification(
        FakeToolAdapter(),
        source,
        SpecificationExtractionRules(rule=fake_rule("rule-a", "1")),
    )
    second = analyze_specification(
        FakeToolAdapter(),
        source,
        SpecificationExtractionRules(rule=fake_rule("rule-a", "2")),
    )
    third = analyze_specification(
        FakeToolAdapter(),
        source,
        SpecificationExtractionRules(rule=fake_rule("rule-b", "1")),
    )

    assert first.specification_hash != second.specification_hash
    assert first.specification_hash != third.specification_hash


def test_specification_merkle_diff_reports_added_removed_and_modified() -> None:
    adapter = FakeToolAdapter()
    base = analyze_specification(
        adapter,
        {"main.toy": "contract a: one\ncontract b: two\n"},
        specification_rules(),
    )
    frozen = frozen_snapshot(base)
    changed = analyze_specification(
        adapter,
        {"main.toy": "contract a: changed\ncontract c: three\n"},
        specification_rules(),
        frozen=frozen,
    )

    assert changed.diff is not None
    assert changed.diff.added == ("c",)
    assert changed.diff.removed == ("b",)
    assert changed.diff.modified == ("a",)


class AmbiguousAdapter(FakeToolAdapter):
    def classify_lines(self, source_tree, rules):  # type: ignore[no-untyped-def]
        result = super().classify_lines(source_tree, rules)
        extra = ConstructSpan(
            construct_kind="proof-overlay",
            location=SourceLocation(repo_path="main.toy", line=1),
            matched_line_classes=(LineClass.PROOF_ANNOTATION,),
            selected_line_class=LineClass.PROOF_ANNOTATION,
            **provenance("main.toy", "fake-toy-classification"),
        )
        return LineClassificationResult(
            spans=(*result.spans, extra), line_classes=result.line_classes
        )


class DefaultingAdapter(FakeToolAdapter):
    def classify_lines(self, source_tree, rules):  # type: ignore[no-untyped-def]
        return LineClassificationResult(spans=(), line_classes={"main.toy": {}})


def test_line_classification_records_ambiguous_defaulted_and_track4_size() -> None:
    ambiguous = classify_source_lines(
        AmbiguousAdapter(),
        {"main.toy": "contract a: true\n# comment\n\n"},
        classification_rules(),
        track=Track.ABSENCE_OF_RUNTIME_ERRORS_AT_SCALE,
    )
    defaulted = classify_source_lines(
        DefaultingAdapter(),
        {"main.toy": "mystery\n"},
        classification_rules(),
    )

    assert ambiguous.lines[0].ambiguous
    assert ambiguous.lines[0].final_class == LineClass.SPECIFICATION
    assert ambiguous.blank_lines == 1
    assert ambiguous.comment_only_lines == 1
    assert ambiguous.size_flag is not None
    assert ambiguous.size_flag.violated_bound == "minimum-1000"
    assert defaulted.lines[0].defaulted
    assert defaulted.defaulted_locations == (SourceLocation(repo_path="main.toy", line=1),)
    assert defaulted.copied_counts.state == "not_applicable"


def test_line_attribution_uses_unchanged_frozen_merkle_elements() -> None:
    adapter = FakeToolAdapter()
    source = {"main.toy": "contract selected: true\nfn participant\n"}
    specification = analyze_specification(adapter, source, specification_rules())
    frozen = frozen_snapshot(specification)

    report = classify_source_lines(
        adapter,
        source,
        classification_rules(),
        specification=specification,
        frozen=frozen,
    )
    missing = classify_source_lines(adapter, source, None)

    assert report.copied_counts.value[LineClass.SPECIFICATION.value] == 1
    assert report.participant_counts.value[LineClass.EXECUTABLE_CODE.value] == 1
    assert report.lines[0].origin == "copied"
    assert report.lines[1].origin == "participant"
    assert missing.counts.state == "unavailable"


def test_escape_declarations_overlap_and_defects_never_declare() -> None:
    source = {"main.toy": "trusted-region bypass\nfn body\n"}
    declarations = (
        {
            "declaration_id": "overlap",
            "kind": "trusted-region",
            "locations": [{"repo_path": "main.toy", "line": 1, "end_line": 2}],
            "justification": "required boundary",
        },
        {
            "declaration_id": "defective",
            "kind": "trusted-region",
            "locations": [{"repo_path": "missing.toy", "line": 1}],
            "justification": "",
        },
    )

    inventory = inventory_escape_hatches(
        FakeToolAdapter(), source, escape_catalog(), declarations=declarations
    )

    assert inventory.counts_by_kind == {
        "trusted-region": 1,
        "external-specification": 0,
        "uncataloged": 0,
    }
    assert inventory.detections[0].declared
    assert inventory.detections[0].declaration_ids == ("overlap",)
    assert inventory.defective_declarations[0].declaration_id == "defective"
    assert "defective" not in inventory.detections[0].declaration_ids


def test_escape_extent_can_cover_code_in_another_file_and_missing_catalog_fails() -> None:
    source = {
        "project.toy": "trusted-region bypass: excludes module.toy:2-3\n",
        "module.toy": "fn one\nfn two\nfn three\n",
    }

    inventory = inventory_escape_hatches(
        FakeToolAdapter(), source, escape_catalog(), declarations=None
    )
    missing = inventory_escape_hatches(
        FakeToolAdapter(), source, None, declarations=None
    )

    assert len(inventory.detections[0].locations) == 2
    assert inventory.detections[0].locations[1] == SourceLocation(
        repo_path="module.toy", line=2, end_line=3
    )
    assert missing.collection_failed
    assert set(missing.affected_files) == set(source)


def test_unmapped_tool_justification_becomes_uncataloged_and_aggregate_fails() -> None:
    source = {"main.toy": "fn body\n"}
    inventory = inventory_escape_hatches(
        FakeToolAdapter(), source, escape_catalog(), declarations=None
    )
    report = ToolReportedTrustedItem(
        reported_kind="justification",
        raw_kind="mystery justification",
        location=SourceLocation(repo_path="main.toy", line=1),
        aggregate_only=False,
        **provenance("results.json", "fake-justification-parser"),
    )
    aggregate = ToolReportedTrustedItem(
        reported_kind="trusted-item",
        raw_kind="trusted total: 2",
        aggregate_only=True,
        **provenance("results.json", "fake-justification-parser"),
    )

    crossed = crosscheck_tool_reports(inventory, (report,))
    incomplete = crosscheck_tool_reports(inventory, (aggregate,))

    uncataloged = crossed.detections[-1]
    assert uncataloged.kind == "uncataloged"
    assert not uncataloged.declared
    assert uncataloged.raw_evidence[0]["raw_kind"] == "mystery justification"
    assert crossed.counts_by_kind["uncataloged"] == 1
    assert incomplete.collection_failed
    assert "aggregate-only" in incomplete.failure_reasons[0]


def test_interactive_counts_transformations_and_script_lines_once_per_run() -> None:
    transformations = (
        TransformationEvidence(
            root_goal_id="g1",
            name="simplify",
            origin="unclassified",
            applications=3,
            **provenance("proof.json", "fake-interactive-proof-rules"),
        ),
        TransformationEvidence(
            root_goal_id="g1",
            name="split",
            origin="unclassified",
            applications=2,
            **provenance("proof.json", "fake-interactive-proof-rules"),
        ),
        TransformationEvidence(
            root_goal_id="g2",
            name="unknown-tactic",
            origin="unclassified",
            applications=1,
            **provenance("proof.json", "fake-interactive-proof-rules"),
        ),
    )
    script = ProofAssistantScript(
        path="proof.v",
        language="Coq",
        nonblank_noncomment_lines=7,
        root_goal_ids=("g1", "g2"),
        **provenance("proof.v", "fake-interactive-proof-rules"),
    )

    report = analyze_interactive_proof(
        interactive_rules(), transformations, (script,), root_goal_ids=("g1", "g2")
    )
    missing = analyze_interactive_proof(
        None, transformations, (script,), root_goal_ids=("g1", "g2")
    )

    assert report.label == InteractiveLabel.INTERACTIVE
    assert report.participant_transformations.value == 3
    assert report.proof_script_lines.value == 7
    assert report.per_root_goal[0].participant_transformations == 2
    assert report.per_root_goal[0].proof_script_lines == 7
    assert report.per_root_goal[1].proof_script_lines == 7
    assert report.unclassified_transformations == (("unknown-tactic", "g2"),)
    assert missing.label == InteractiveLabel.UNDETERMINED
    assert missing.collection_failed
    assert missing.participant_transformations.state == "unavailable"
