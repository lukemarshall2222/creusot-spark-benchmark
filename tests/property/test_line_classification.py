from __future__ import annotations

from hypothesis import given, settings, strategies as st

from scbench.adapters.evidence import ConstructSpan
from scbench.adapters.fake import FakeToolAdapter
from scbench.adapters.fake.common import fake_rule, provenance
from scbench.adapters.protocol import LineClassificationResult
from scbench.core import LineClass, SourceLocation
from scbench.source import ClassificationRules, classify_source_lines


class PartitionAdapter(FakeToolAdapter):
    def classify_lines(self, source_tree, rules):  # type: ignore[no-untyped-def]
        result = super().classify_lines(source_tree, rules)
        classes = {path: dict(values) for path, values in result.line_classes.items()}
        spans = list(result.spans)
        for path, text in source_tree.items():
            for line_number, line in enumerate(text.splitlines(), 1):
                if line.startswith("contract "):
                    spans.append(
                        ConstructSpan(
                            construct_kind="overlapping-proof-construct",
                            location=SourceLocation(repo_path=path, line=line_number),
                            matched_line_classes=(LineClass.PROOF_ANNOTATION,),
                            selected_line_class=LineClass.PROOF_ANNOTATION,
                            **provenance(path, "property-25"),
                        )
                    )
                elif line.startswith("mystery"):
                    classes[path].pop(line_number, None)
        return LineClassificationResult(spans=tuple(spans), line_classes=classes)


def rules() -> ClassificationRules:
    return ClassificationRules(
        rule=fake_rule("property-25"),
        precedence=(
            LineClass.TRUSTED_ESCAPE_HATCH,
            LineClass.FLOW_CONTRACT,
            LineClass.SPECIFICATION,
            LineClass.PROOF_ANNOTATION,
            LineClass.EXECUTABLE_CODE,
        ),
        default_class=LineClass.EXECUTABLE_CODE,
        include_patterns=("*.toy",),
    )


source_lines = st.lists(
    st.sampled_from(
        (
            "",
            "   ",
            "# comment only",
            "contract selected: true",
            "assertion proof: true",
            "trusted-region bypass",
            "fn executable",
            "mystery syntax",
        )
    ),
    min_size=1,
    max_size=40,
)


# Feature: spark-creusot-controlled-benchmark, Property 25: Line classification is a complete disjoint partition
# **Validates: Requirements 20.1, 20.5, 20.6, 20.7, 20.8, 20.9**
@settings(max_examples=100)
@given(lines=source_lines)
def test_line_classification_is_a_complete_disjoint_partition(lines: list[str]) -> None:
    source = {"main.toy": "\n".join(lines)}
    physical_lines = source["main.toy"].splitlines()
    report = classify_source_lines(PartitionAdapter(), source, rules())

    blank = sum(not line.strip() for line in physical_lines)
    comments = sum(line.strip().startswith("#") for line in physical_lines if line.strip())
    classifiable = len(physical_lines) - blank - comments
    assert report.counts.state == "value"
    assert report.counts.value is not None
    assert sum(report.counts.value.values()) == classifiable
    assert len(report.lines) == classifiable
    assert len({(record.file, record.line) for record in report.lines}) == classifiable
    assert all(len(record.matches) >= 1 for record in report.lines)
    assert report.blank_lines == blank
    assert report.comment_only_lines == comments
    assert report.copied_counts.state == "not_applicable"
    assert report.participant_counts.state == "not_applicable"

    for record in report.lines:
        text = physical_lines[record.line - 1]
        if text.startswith("contract "):
            assert record.ambiguous
            assert record.final_class == LineClass.SPECIFICATION
            assert set(record.matches) == {
                LineClass.SPECIFICATION,
                LineClass.PROOF_ANNOTATION,
            }
        if text.startswith("mystery"):
            assert record.defaulted
            assert record.final_class == LineClass.EXECUTABLE_CODE
