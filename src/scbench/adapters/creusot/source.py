"""Compiler-resolved Creusot source analysis, trust checks and source mutations."""

from __future__ import annotations

import hashlib
import json
import random
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from scbench.adapters.creusot.common import provenance
from scbench.adapters.evidence import (
    ConstructSpan,
    EscapeHatchCandidate,
    ExtractedSpecification,
    ProofAssistantScript,
    ResolvedSpecificationElement,
    SpecificationDependency,
    ToolReportedTrustedItem,
    TransformationEvidence,
)
from scbench.adapters.protocol import InteractiveProofInventory, LineClassificationResult, MutatedSource
from scbench.core import (
    Hash,
    LineClass,
    MutationKind,
    SourceLocation,
    Unavailable,
    canonical_payload_bytes,
    content_hash,
)

RESOLVED_OUTPUT_PATH = ".scbench/creusot-resolved-source.json"
RESOLVED_SCHEMA = "creusot-resolved-source-v1"


class CompilerResolvedAnalysisError(RuntimeError):
    """The pinned compiler/front-end did not provide sufficient resolved evidence."""


def load_source_tree(source_tree: str | Path | Mapping[str, str]) -> dict[str, str]:
    if isinstance(source_tree, Mapping):
        return dict(sorted((str(path), text) for path, text in source_tree.items()))
    root = Path(source_tree)
    if root.is_file():
        return {root.name: root.read_text(encoding="utf-8")}
    return {
        path.relative_to(root).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(root.rglob("*"))
        if path.is_file() and path.suffix.casefold() in {".rs", ".v", ".why", ".json"}
    }


def load_resolved_output(source_tree: str | Path | Mapping[str, str], supplied: object = None) -> dict[str, Any]:
    if isinstance(supplied, Mapping):
        document = dict(supplied)
    elif supplied is not None:
        path = Path(str(supplied))
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise CompilerResolvedAnalysisError(f"cannot read compiler-resolved output: {error}") from error
    else:
        files = load_source_tree(source_tree)
        raw = files.get(RESOLVED_OUTPUT_PATH)
        if raw is None:
            raise CompilerResolvedAnalysisError(
                "compiler-resolved Creusot output is required; syntax-only extraction is forbidden"
            )
        try:
            document = json.loads(raw)
        except json.JSONDecodeError as error:
            raise CompilerResolvedAnalysisError(f"malformed compiler-resolved output: {error}") from error
    if not isinstance(document, dict) or document.get("schema_version") != RESOLVED_SCHEMA:
        raise CompilerResolvedAnalysisError(f"expected {RESOLVED_SCHEMA!r} compiler-resolved output")
    if not isinstance(document.get("elements"), list):
        raise CompilerResolvedAnalysisError("compiler-resolved output lacks an elements array")
    return document


def _location(value: object) -> SourceLocation:
    if not isinstance(value, Mapping):
        raise CompilerResolvedAnalysisError("resolved span must be an object")
    try:
        return SourceLocation(
            repo_path=str(value["file"]), line=int(value["line"]),
            column=int(value["column"]) if value.get("column") is not None else None,
            end_line=int(value["end_line"]) if value.get("end_line") is not None else None,
            end_column=int(value["end_column"]) if value.get("end_column") is not None else None,
        )
    except (KeyError, TypeError, ValueError) as error:
        raise CompilerResolvedAnalysisError(f"invalid resolved span: {error}") from error


def _syntax_only_pilot_extraction(
    source_tree: str | Path | Mapping[str, str],
    names: Mapping[str, Sequence[str]],
) -> ExtractedSpecification:
    """Conservative Pilot-only fallback when compiler evidence is unavailable."""

    selected = tuple(sorted({
        *names.get("contract_attributes", ()),
        *names.get("external_spec_attributes", ()),
    }))
    elements: list[ResolvedSpecificationElement] = []
    for path, text in load_source_tree(source_tree).items():
        if not path.endswith(".rs"):
            continue
        for number, line in enumerate(text.splitlines(), 1):
            match = next((
                (name, found)
                for name in selected
                if (found := re.search(rf"#\s*\[\s*(?:[A-Za-z0-9_]+::)*{re.escape(name)}\b.*", line))
            ), None)
            if match is None:
                continue
            name, found = match
            tokens = re.sub(r"\s+", " ", found.group(0).split("//", 1)[0]).strip()
            span = SourceLocation(repo_path=path, line=number)
            elements.append(ResolvedSpecificationElement(
                qualified_identity=f"syntax-only:{path}:{number}:{name}",
                element_kind=name,
                span=span,
                canonical_resolved_token_tree=tokens,
                dependencies=(),
                element_hash=Hash.from_hex(hashlib.sha256(tokens.encode("utf-8")).hexdigest()),
                **provenance(path, "pilot-syntax-only-specification", text.encode()),
            ))
    ordered = tuple(sorted(elements, key=lambda item: item.qualified_identity))
    if ordered:
        payload = canonical_payload_bytes([
            {"identity": item.qualified_identity, "kind": item.element_kind, "tokens": item.canonical_resolved_token_tree}
            for item in ordered
        ])
        specification_hash = Unavailable.with_value(Hash.from_hex(content_hash("specification-v1", payload)))
    else:
        specification_hash = Unavailable[Hash].unavailable("no-specification-elements")
    return ExtractedSpecification(
        elements=ordered,
        unresolved_dependencies=(),
        specification_hash=specification_hash,
        extraction_mode="syntax-only",
        **provenance("pilot-syntax-only", "pilot-syntax-only-specification"),
    )


def extract_specification(
    source_tree: str | Path | Mapping[str, str],
    *,
    resolved_output: object = None,
    expected_tool_version: str | None = None,
    pilot_run: bool = False,
    names: Mapping[str, Sequence[str]] | None = None,
) -> ExtractedSpecification:
    try:
        document = load_resolved_output(source_tree, resolved_output)
    except CompilerResolvedAnalysisError:
        if not pilot_run:
            raise
        return _syntax_only_pilot_extraction(source_tree, names or {})
    if expected_tool_version and document.get("tool_version") != expected_tool_version:
        raise CompilerResolvedAnalysisError("compiler-resolved output comes from a different Creusot version")
    elements: list[ResolvedSpecificationElement] = []
    unresolved: set[str] = set()
    declared_external = document.get("declared_specification_dependencies", [])
    if not isinstance(declared_external, list) or not all(isinstance(item, str) and item for item in declared_external):
        raise CompilerResolvedAnalysisError("declared_specification_dependencies must be an array of identities")
    for index, item in enumerate(document["elements"]):
        if not isinstance(item, Mapping):
            raise CompilerResolvedAnalysisError(f"resolved element {index} is not an object")
        try:
            identity = str(item["identity"])
            kind = str(item["kind"])
            tokens = str(item["resolved_tokens"])
            span = _location(item["span"])
            raw_dependencies = item.get("dependencies", [])
            if not isinstance(raw_dependencies, list):
                raise TypeError("dependencies must be an array")
        except (KeyError, TypeError, ValueError) as error:
            raise CompilerResolvedAnalysisError(f"invalid resolved element {index}: {error}") from error
        dependencies: list[SpecificationDependency] = []
        for dependency in raw_dependencies:
            if not isinstance(dependency, Mapping) or not dependency.get("identity"):
                raise CompilerResolvedAnalysisError(f"invalid dependency in element {identity!r}")
            resolved = dependency.get("resolved") is True
            target = str(dependency["identity"])
            if not resolved:
                unresolved.add(target)
            dependencies.append(SpecificationDependency(
                target_identity=target, resolved=resolved,
                **provenance(span.repo_path, "compiler-resolved-specification"),
            ))
        digest = Hash.from_hex(hashlib.sha256(tokens.encode("utf-8")).hexdigest())
        elements.append(ResolvedSpecificationElement(
            qualified_identity=identity, element_kind=kind, span=span,
            canonical_resolved_token_tree=tokens, dependencies=tuple(dependencies),
            element_hash=digest, **provenance(span.repo_path, "compiler-resolved-specification"),
        ))
    ordered = tuple(sorted(elements, key=lambda item: item.qualified_identity))
    selected_identities = {item.qualified_identity for item in ordered}
    allowed_dependencies = selected_identities | set(declared_external)
    unresolved.update(
        dependency.target_identity
        for item in ordered
        for dependency in item.dependencies
        if not dependency.resolved or dependency.target_identity not in allowed_dependencies
    )
    if not ordered:
        specification_hash = Unavailable[Hash].unavailable("no-specification-elements")
    elif unresolved:
        specification_hash = Unavailable[Hash].unavailable(
            "unresolved-specification-dependency", ", ".join(sorted(unresolved))
        )
    else:
        payload = canonical_payload_bytes([
            {
                "identity": item.qualified_identity,
                "kind": item.element_kind,
                "tokens": item.canonical_resolved_token_tree,
                "dependencies": [dependency.target_identity for dependency in item.dependencies],
            }
            for item in ordered
        ])
        specification_hash = Unavailable.with_value(Hash.from_hex(content_hash("specification-v1", payload)))
    evidence = str(document.get("evidence_path", RESOLVED_OUTPUT_PATH))
    return ExtractedSpecification(
        elements=ordered, unresolved_dependencies=tuple(sorted(unresolved)),
        specification_hash=specification_hash, extraction_mode="name-resolved",
        **provenance(evidence, "compiler-resolved-specification", json.dumps(document, sort_keys=True).encode()),
    )


def _balanced_attribute_end(lines: Sequence[str], start: int) -> int:
    depth = 0
    for index in range(start, len(lines)):
        code = lines[index].split("//", 1)[0]
        depth += code.count("(") + code.count("[") - code.count(")") - code.count("]")
        if depth <= 0:
            return index
    return start


def scan_construct_spans(
    source_tree: str | Path | Mapping[str, str],
    *,
    names: Mapping[str, Sequence[str]],
) -> tuple[ConstructSpan, ...]:
    files = load_source_tree(source_tree)
    specification = set(names.get("contract_attributes", ())) | set(names.get("external_spec_attributes", ()))
    borrow = set(names.get("borrow_constructs", ()))
    spans: list[ConstructSpan] = []
    for path, text in files.items():
        if not path.endswith(".rs"):
            continue
        lines = text.splitlines()
        for index, line in enumerate(lines):
            for name in sorted(specification):
                if re.search(rf"#\s*\[\s*(?:[A-Za-z0-9_]+::)*{re.escape(name)}\b", line):
                    end = _balanced_attribute_end(lines, index)
                    spans.append(ConstructSpan(
                        construct_kind=name,
                        location=SourceLocation(repo_path=path, line=index + 1, end_line=end + 1),
                        matched_line_classes=(LineClass.SPECIFICATION,), selected_line_class=LineClass.SPECIFICATION,
                        **provenance(path, "manifest-driven-construct-spans", text.encode()),
                    ))
            for name in sorted(borrow):
                if re.search(rf"\b(?:[A-Za-z0-9_]+::)*{re.escape(name)}\s*[!(]", line):
                    spans.append(ConstructSpan(
                        construct_kind=f"borrow:{name}", location=SourceLocation(repo_path=path, line=index + 1),
                        matched_line_classes=(LineClass.PROOF_ANNOTATION,), selected_line_class=LineClass.PROOF_ANNOTATION,
                        **provenance(path, "manifest-driven-construct-spans", text.encode()),
                    ))
    return tuple(spans)


def detect_escape_hatches(
    source_tree: str | Path | Mapping[str, str],
    *,
    names: Mapping[str, Sequence[str]],
) -> tuple[EscapeHatchCandidate, ...]:
    candidates: list[EscapeHatchCandidate] = []
    trusted_names = tuple(names.get("trusted_attributes", ()))
    if not trusted_names:
        trusted_names = tuple(name for name in names.get("contract_attributes", ()) if name == "trusted")
    extern_names = tuple(names.get("external_spec_attributes", ()))
    cfg_names = tuple(names.get("configuration_exclusion_attributes", ()))
    unsafe_tokens = tuple(names.get("unsafe_tokens", ()))
    for path, text in load_source_tree(source_tree).items():
        if not path.endswith(".rs"):
            continue
        for number, line in enumerate(text.splitlines(), 1):
            kinds: list[str] = []
            if any(re.search(rf"#\s*\[\s*(?:[A-Za-z0-9_]+::)*{re.escape(name)}\b", line) for name in trusted_names):
                kinds.append("trusted-item")
            if any(re.search(rf"#\s*\[\s*(?:[A-Za-z0-9_]+::)*{re.escape(name)}\b", line) for name in extern_names):
                kinds.append("external-specification")
            if any(re.search(rf"#\s*\[\s*{re.escape(name)}\b", line) for name in cfg_names):
                kinds.append("configuration-excluded")
            if any(re.search(rf"\b{re.escape(token)}\b", line.split("//", 1)[0]) for token in unsafe_tokens):
                kinds.append("unsafe-code")
            for kind in kinds:
                candidates.append(EscapeHatchCandidate(
                    candidate_id=f"{path}:{number}:{kind}", kind=kind,
                    locations=(SourceLocation(repo_path=path, line=number),),
                    origin="participant", declared=False,
                    **provenance(path, "manifest-driven-escape-hatches", text.encode()),
                ))
    return tuple(candidates)


def cross_check_trusted_items(
    candidates: Sequence[EscapeHatchCandidate],
    report: Sequence[Mapping[str, object]],
    *,
    evidence_path: str = "trusted-items.json",
) -> tuple[tuple[ToolReportedTrustedItem, ...], tuple[str, ...]]:
    by_location = {
        (item.locations[0].repo_path, item.locations[0].line): item
        for item in candidates if item.kind == "trusted-item"
    }
    items: list[ToolReportedTrustedItem] = []
    unmatched: list[str] = []
    for index, reported in enumerate(report):
        try:
            path, line = str(reported["file"]), int(reported["line"])
            raw_kind = str(reported.get("kind", "trusted-item"))
        except (KeyError, TypeError, ValueError):
            unmatched.append(f"report-entry-{index}:malformed")
            continue
        candidate = by_location.get((path, line))
        if candidate is None:
            unmatched.append(f"{path}:{line}")
        items.append(ToolReportedTrustedItem(
            reported_kind="trusted-item", raw_kind=raw_kind,
            location=SourceLocation(repo_path=path, line=line),
            matched_candidate_id=candidate.candidate_id if candidate else None,
            aggregate_only=False, **provenance(evidence_path, "trusted-item-cross-check"),
        ))
    reported_locations = {(item.location.repo_path, item.location.line) for item in items if item.location}
    for location in sorted(set(by_location) - reported_locations):
        unmatched.append(f"{location[0]}:{location[1]}:source-only")
    return tuple(items), tuple(unmatched)


def classify_lines(
    source_tree: str | Path | Mapping[str, str],
    *,
    names: Mapping[str, Sequence[str]],
) -> LineClassificationResult:
    files = load_source_tree(source_tree)
    spans = list(scan_construct_spans(files, names=names))
    escapes = detect_escape_hatches(files, names=names)
    spans.extend(ConstructSpan(
        construct_kind=item.kind, location=item.locations[0],
        matched_line_classes=(LineClass.TRUSTED_ESCAPE_HATCH,),
        selected_line_class=LineClass.TRUSTED_ESCAPE_HATCH,
        **provenance(item.locations[0].repo_path, "manifest-driven-line-classification"),
    ) for item in escapes)
    precedence = {LineClass.TRUSTED_ESCAPE_HATCH: 0, LineClass.SPECIFICATION: 1, LineClass.PROOF_ANNOTATION: 2, LineClass.EXECUTABLE_CODE: 3}
    result: dict[str, dict[int, LineClass]] = {}
    for path, text in files.items():
        if not path.endswith(".rs"):
            continue
        classes: dict[int, LineClass] = {}
        for number, line in enumerate(text.splitlines(), 1):
            if not line.strip() or line.lstrip().startswith("//"):
                continue
            matching = [span.selected_line_class for span in spans if span.location.repo_path == path and span.location.line <= number <= (span.location.end_line or span.location.line)]
            classes[number] = min(matching, key=precedence.get) if matching else LineClass.EXECUTABLE_CODE
        result[path] = classes
    return LineClassificationResult(spans=tuple(spans), line_classes=result)


def borrow_attribution(
    spans: Sequence[ConstructSpan],
    goal_labels: Mapping[str, str],
    *,
    names: Sequence[str],
) -> tuple[frozenset[str], tuple[SourceLocation, ...]]:
    tokens = tuple(name.casefold().replace("_", "-") for name in names)
    goals = frozenset(goal_id for goal_id, label in goal_labels.items() if any(token in label.casefold().replace("_", "-") for token in tokens))
    locations = tuple(span.location for span in spans if span.construct_kind.startswith("borrow:") and any(token in span.construct_kind.casefold().replace("_", "-") for token in tokens))
    return goals, locations


def detect_interactive_proof(
    source_tree: str | Path | Mapping[str, str],
    transformations: Sequence[Mapping[str, object]],
    *,
    automatic_transformations: frozenset[str],
    script_languages: Mapping[str, str],
) -> InteractiveProofInventory:
    transformed: list[TransformationEvidence] = []
    for item in transformations:
        name = str(item.get("name", ""))
        if not name:
            continue
        transformed.append(TransformationEvidence(
            root_goal_id=str(item.get("goal_id", "unknown")), name=name,
            origin="automatic-strategy" if name in automatic_transformations else "participant",
            applications=int(item.get("applications", 1)),
            **provenance("proof.json", "interactive-proof-rules"),
        ))
    scripts: list[ProofAssistantScript] = []
    for path, text in load_source_tree(source_tree).items():
        language = script_languages.get(Path(path).suffix.casefold())
        if not language:
            continue
        count = sum(1 for line in text.splitlines() if line.strip() and not line.lstrip().startswith(("//", "#", "(*")))
        scripts.append(ProofAssistantScript(
            path=path, language=language, nonblank_noncomment_lines=count, root_goal_ids=(),
            **provenance(path, "interactive-proof-rules", text.encode()),
        ))
    return InteractiveProofInventory(
        transformation_names=tuple(item.name for item in transformed),
        proof_script_paths=tuple(item.path for item in scripts),
        transformations=tuple(transformed), scripts=tuple(scripts),
    )


def generate_source_mutation(
    source_tree: str | Path | Mapping[str, str], kind: MutationKind, seed: int
) -> MutatedSource:
    files = load_source_tree(source_tree)
    resolved = load_resolved_output(files)
    rng = random.Random(seed)
    if kind == MutationKind.SOURCE_IDENTIFIER_RENAMING:
        names = resolved.get("renameable_identifiers")
        if not isinstance(names, list) or not names or not all(isinstance(name, str) and name for name in names):
            raise CompilerResolvedAnalysisError("compiler output lacks renameable_identifiers")
        unique_names = sorted(set(names))
        original = unique_names[rng.randrange(len(unique_names))]
        replacement = f"{original}_scbench_{seed & 0xffff:x}"
        pattern = re.compile(rf"\b{re.escape(original)}\b")
        mutated = dict(files)
        changed = False
        for path, text in files.items():
            if path.endswith(".rs"):
                mutated[path], count = pattern.subn(replacement, text)
                changed = changed or count > 0
        if not changed:
            raise CompilerResolvedAnalysisError("resolved rename target does not occur in Rust source")
        return MutatedSource(files=mutated, source_map={original: replacement}, generator_version="creusot-compiler-resolved-mutation-v1")
    if kind == MutationKind.SOURCE_DECLARATION_REORDERING:
        groups = resolved.get("reorderable_declarations")
        if not isinstance(groups, list) or not groups:
            raise CompilerResolvedAnalysisError("compiler output lacks reorderable_declarations")
        group = groups[rng.randrange(len(groups))]
        if not isinstance(group, list) or len(group) < 2:
            raise CompilerResolvedAnalysisError("resolved reorderable declaration group is invalid")
        first, second = sorted(rng.sample(group, 2), key=lambda item: int(item["line"]))
        if first.get("file") != second.get("file"):
            raise CompilerResolvedAnalysisError("declaration reorder must stay within one Rust file")
        path = str(first["file"])
        lines = files[path].splitlines(keepends=True)
        first_line, second_line = int(first["line"]) - 1, int(second["line"]) - 1
        lines[first_line], lines[second_line] = lines[second_line], lines[first_line]
        mutated = dict(files)
        mutated[path] = "".join(lines)
        return MutatedSource(files=mutated, source_map={"declaration-order": f"{path}:{first_line + 1}<->{second_line + 1}"}, generator_version="creusot-compiler-resolved-mutation-v1")
    raise ValueError(f"unsupported Creusot source mutation: {kind.value}")
