"""Complete, disjoint source-line classification and origin attribution."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath

from scbench.adapters.protocol import ToolAdapter
from scbench.core import Hash, LineClass, SourceLocation, Track, Unavailable
from scbench.source.models import (
    ClassificationRules,
    DetectedEscapeHatch,
    FrozenSpecificationSnapshot,
    LineClassificationReport,
    LineRecord,
    SizeFlag,
    SpecificationAnalysis,
)


def _included(path: str, include: Sequence[str], exclude: Sequence[str]) -> bool:
    candidate = PurePosixPath(path)
    return any(candidate.match(pattern) for pattern in include) and not any(
        candidate.match(pattern) for pattern in exclude
    )


def _line_kinds(
    text: str,
    *,
    line_markers: tuple[str, ...],
    block_markers: tuple[tuple[str, str], ...],
) -> tuple[tuple[bool, bool], ...]:
    """Return (blank, comment-only) for each physical source line."""

    results: list[tuple[bool, bool]] = []
    active_end: str | None = None
    for raw in text.splitlines():
        index = 0
        saw_comment = active_end is not None
        saw_code = False
        while index < len(raw):
            if active_end is not None:
                end = raw.find(active_end, index)
                if end < 0:
                    index = len(raw)
                    break
                index = end + len(active_end)
                active_end = None
                continue
            if raw[index].isspace():
                index += 1
                continue
            line_marker = next((marker for marker in line_markers if raw.startswith(marker, index)), None)
            if line_marker is not None:
                saw_comment = True
                index = len(raw)
                break
            block = next((pair for pair in block_markers if raw.startswith(pair[0], index)), None)
            if block is not None:
                saw_comment = True
                active_end = block[1]
                index += len(block[0])
                continue
            saw_code = True
            index += 1
        blank = not raw.strip()
        results.append((blank, not blank and saw_comment and not saw_code))
    return tuple(results)


def _span_lines(location: SourceLocation) -> range:
    return range(location.line, (location.end_line or location.line) + 1)


def _zero_counts() -> dict[str, int]:
    return {line_class.value: 0 for line_class in LineClass}


def classify_source_lines(
    adapter: ToolAdapter,
    source_tree: Mapping[str, str],
    rules: ClassificationRules | None,
    *,
    specification: SpecificationAnalysis | None = None,
    frozen: FrozenSpecificationSnapshot | None = None,
    escape_hatches: Sequence[DetectedEscapeHatch] = (),
    track: Track | int | None = None,
) -> LineClassificationReport:
    if rules is None:
        reason = "no complete Classification_Rules for pinned Tool version"
        missing = Unavailable[dict[str, int]].unavailable("missing-classification-rules", reason)
        return LineClassificationReport(
            counts=missing,
            copied_counts=Unavailable[dict[str, int]].unavailable("missing-classification-rules", reason),
            participant_counts=Unavailable[dict[str, int]].unavailable("missing-classification-rules", reason),
            blank_lines=0,
            comment_only_lines=0,
        )

    selected_files = {
        path: text
        for path, text in sorted(source_tree.items())
        if _included(path, rules.include_patterns, rules.exclude_patterns)
    }
    try:
        adapter_result = adapter.classify_lines(selected_files, rules)
    except Exception as error:
        reason = f"adapter line classification failed: {type(error).__name__}: {error}"
        missing = Unavailable[dict[str, int]].unavailable("line-classification-failed", reason)
        return LineClassificationReport(
            rules=rules.rule,
            counts=missing,
            copied_counts=Unavailable[dict[str, int]].unavailable("line-classification-failed", reason),
            participant_counts=Unavailable[dict[str, int]].unavailable("line-classification-failed", reason),
            blank_lines=0,
            comment_only_lines=0,
        )

    matches: dict[tuple[str, int], set[LineClass]] = defaultdict(set)
    for path, by_line in adapter_result.line_classes.items():
        for line, line_class in by_line.items():
            matches[(path, line)].add(line_class)
    for span in adapter_result.spans:
        for line in _span_lines(span.location):
            matches[(span.location.repo_path, line)].update(span.matched_line_classes)
    for detection in escape_hatches:
        for location in detection.locations:
            for line in _span_lines(location):
                matches[(location.repo_path, line)].add(LineClass.TRUSTED_ESCAPE_HATCH)

    copied_lines: set[tuple[str, int]] = set()
    if frozen is not None and specification is not None:
        for element in specification.elements:
            if frozen.element_merkle_map.get(element.identity) == element.merkle_hash:
                copied_lines.update(
                    (element.span.repo_path, line) for line in _span_lines(element.span)
                )

    precedence = {line_class: index for index, line_class in enumerate(rules.precedence)}
    counts = _zero_counts()
    copied_counts = _zero_counts()
    participant_counts = _zero_counts()
    records: list[LineRecord] = []
    ambiguous: list[SourceLocation] = []
    defaulted: list[SourceLocation] = []
    blank_lines = 0
    comment_lines = 0

    for path, text in selected_files.items():
        kinds = _line_kinds(
            text,
            line_markers=rules.line_comment_markers,
            block_markers=rules.block_comment_markers,
        )
        for line_number, (blank, comment_only) in enumerate(kinds, 1):
            if blank:
                blank_lines += 1
                continue
            if comment_only:
                comment_lines += 1
                continue
            line_matches = matches.get((path, line_number), set())
            is_defaulted = not line_matches
            if is_defaulted:
                line_matches = {rules.default_class}
                defaulted.append(SourceLocation(repo_path=path, line=line_number))
            ordered_matches = tuple(
                sorted(line_matches, key=lambda item: (precedence.get(item, len(precedence)), item.value))
            )
            final = ordered_matches[0]
            is_ambiguous = len(ordered_matches) > 1
            if is_ambiguous:
                ambiguous.append(SourceLocation(repo_path=path, line=line_number))
            origin = "copied" if (path, line_number) in copied_lines else "participant"
            counts[final.value] += 1
            if frozen is not None:
                (copied_counts if origin == "copied" else participant_counts)[final.value] += 1
            records.append(
                LineRecord(
                    file=path,
                    line=line_number,
                    final_class=final,
                    matches=ordered_matches,
                    ambiguous=is_ambiguous,
                    defaulted=is_defaulted,
                    origin=origin if frozen is not None else None,
                )
            )

    executable_count = counts[LineClass.EXECUTABLE_CODE.value]
    is_track4 = track is not None and int(track) == int(Track.ABSENCE_OF_RUNTIME_ERRORS_AT_SCALE)
    size_flag = None
    if is_track4 and executable_count < 1000:
        size_flag = SizeFlag(
            executable_line_count=executable_count, violated_bound="minimum-1000"
        )
    elif is_track4 and executable_count > 3000:
        size_flag = SizeFlag(
            executable_line_count=executable_count, violated_bound="maximum-3000"
        )

    if frozen is None:
        copied_value = Unavailable[dict[str, int]].not_applicable(
            "no-frozen-specification", "Run is not associated with a Frozen_Specification"
        )
        participant_value = Unavailable[dict[str, int]].not_applicable(
            "no-frozen-specification", "Run is not associated with a Frozen_Specification"
        )
    else:
        copied_value = Unavailable.with_value(copied_counts)
        participant_value = Unavailable.with_value(participant_counts)
    return LineClassificationReport(
        rules=rules.rule,
        counts=Unavailable.with_value(counts),
        copied_counts=copied_value,
        participant_counts=participant_value,
        blank_lines=blank_lines,
        comment_only_lines=comment_lines,
        ambiguous_locations=tuple(ambiguous),
        defaulted_locations=tuple(defaulted),
        lines=tuple(records),
        track4_executable_line_count=executable_count if is_track4 else None,
        size_flag=size_flag,
    )
