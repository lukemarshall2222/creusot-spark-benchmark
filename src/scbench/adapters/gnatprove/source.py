"""Libadalang-backed GNATprove source analysis and source mutations."""

from __future__ import annotations

import hashlib
import random
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from scbench.adapters.evidence import (
    ConstructSpan,
    EscapeHatchCandidate,
    ExtractedSpecification,
    ProofAssistantScript,
    ResolvedSpecificationElement,
    SpecificationDependency,
    TransformationEvidence,
)
from scbench.adapters.gnatprove.common import provenance
from scbench.adapters.gnatprove.parsers import parse_why3_session
from scbench.adapters.protocol import (
    InspectedProofSetting,
    InteractiveProofInventory,
    LineClassificationResult,
    MutatedSource,
)
from scbench.core import (
    Hash,
    LineClass,
    MutationKind,
    SourceLocation,
    Unavailable,
    canonical_payload_bytes,
    content_hash,
)


class LibadalangUnavailableError(RuntimeError):
    pass


class SourceAnalysisError(RuntimeError):
    pass


_ASPECT_CLASSES = {
    "pre": LineClass.SPECIFICATION,
    "pre'class": LineClass.SPECIFICATION,
    "post": LineClass.SPECIFICATION,
    "post'class": LineClass.SPECIFICATION,
    "type_invariant": LineClass.SPECIFICATION,
    "predicate": LineClass.SPECIFICATION,
    "dynamic_predicate": LineClass.SPECIFICATION,
    "global": LineClass.FLOW_CONTRACT,
    "depends": LineClass.FLOW_CONTRACT,
    "loop_invariant": LineClass.PROOF_ANNOTATION,
    "loop_variant": LineClass.PROOF_ANNOTATION,
    "ghost": LineClass.PROOF_ANNOTATION,
}
_IDENT = re.compile(r"\b[A-Za-z][A-Za-z0-9_]*\b")
_SPEC_WORDS = frozenset({"pre", "post", "type_invariant", "predicate", "dynamic_predicate", "global", "depends"})
_ADA_KEYWORDS = frozenset(
    "abort abs abstract accept access aliased all and array at begin body case constant declare delay delta digits do else elsif end entry exception exit for function generic goto if in interface is limited loop mod new not null of or others out overriding package parallel pragma private procedure protected raise range record rem renames requeue return reverse select separate some subtype synchronized tagged task terminate then type until use when while with xor true false".split()
)


def load_source_tree(source_tree: str | Path | Mapping[str, str]) -> dict[str, str]:
    if isinstance(source_tree, Mapping):
        return dict(sorted((str(path), text) for path, text in source_tree.items()))
    root = Path(source_tree)
    if root.is_file():
        return {root.name: root.read_text(encoding="utf-8")}
    suffixes = {".adb", ".ads", ".gpr", ".v", ".why"}
    return {
        path.relative_to(root).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(root.rglob("*"))
        if path.is_file() and path.suffix.casefold() in suffixes
    }


def _import_libadalang():
    try:
        import libadalang as lal  # type: ignore[import-not-found]
    except ImportError as error:
        raise LibadalangUnavailableError(
            "the pinned Libadalang Python module is unavailable; name-resolved GNATprove source analysis fails closed"
        ) from error
    return lal


def _balanced_extent(lines: Sequence[str], start: int) -> int:
    depth = 0
    seen = False
    for index in range(start, len(lines)):
        code = lines[index].split("--", 1)[0]
        depth += code.count("(") - code.count(")")
        seen = seen or "(" in code
        if seen and depth <= 0 and ("," in code or ";" in code or index > start):
            return index
    return start


def scan_construct_spans(source_tree: str | Path | Mapping[str, str]) -> tuple[ConstructSpan, ...]:
    """Scan configured constructs for line classification.

    This catalog scan does not claim name resolution.  Scored specification
    extraction separately requires ``extract_specification`` and Libadalang.
    """

    spans: list[ConstructSpan] = []
    for path, text in load_source_tree(source_tree).items():
        if Path(path).suffix.casefold() not in {".adb", ".ads"}:
            continue
        lines = text.splitlines()
        for index, line in enumerate(lines):
            code = line.split("--", 1)[0]
            lowered = code.casefold()
            for aspect, line_class in _ASPECT_CLASSES.items():
                if re.search(rf"\b{re.escape(aspect)}\b\s*(?:=>|\()", lowered):
                    end = _balanced_extent(lines, index)
                    spans.append(ConstructSpan(
                        construct_kind=aspect,
                        location=SourceLocation(repo_path=path, line=index + 1, end_line=end + 1),
                        matched_line_classes=(line_class,), selected_line_class=line_class,
                        **provenance(path, "libadalang-construct-catalog", text.encode()),
                    ))
            if re.search(r"\bpragma\s+(assert|assert_and_cut|loop_invariant|loop_variant)\b", lowered):
                spans.append(ConstructSpan(
                    construct_kind="pragma-proof-annotation",
                    location=SourceLocation(repo_path=path, line=index + 1, end_line=_balanced_extent(lines, index) + 1),
                    matched_line_classes=(LineClass.PROOF_ANNOTATION,), selected_line_class=LineClass.PROOF_ANNOTATION,
                    **provenance(path, "libadalang-construct-catalog", text.encode()),
                ))
    return tuple(spans)


def detect_escape_hatches(source_tree: str | Path | Mapping[str, str]) -> tuple[EscapeHatchCandidate, ...]:
    files = load_source_tree(source_tree)
    candidates: list[EscapeHatchCandidate] = []
    for path, text in files.items():
        if Path(path).suffix.casefold() not in {".adb", ".ads", ".gpr"}:
            continue
        lines = text.splitlines()
        spark_off_start: int | None = None
        for index, line in enumerate(lines):
            code = line.split("--", 1)[0]
            lowered = code.casefold()
            kind: str | None = None
            if re.search(r"\bpragma\s+assume\s*\(", lowered):
                kind = "pragma Assume"
            elif re.search(r"\bpragma\s+annotate\s*\(\s*gnatprove\s*,\s*false_positive\b", lowered):
                kind = "pragma Annotate False_Positive"
            elif re.search(r"\bpragma\s+annotate\s*\(\s*gnatprove\s*,\s*intentional\b", lowered):
                kind = "pragma Annotate Intentional"
            if kind:
                end = _balanced_extent(lines, index)
                candidates.append(EscapeHatchCandidate(
                    candidate_id=f"{path}:{index + 1}:{kind}", kind=kind,
                    locations=(SourceLocation(repo_path=path, line=index + 1, end_line=end + 1),),
                    origin="participant", declared=False,
                    **provenance(path, "escape-hatch-catalog", text.encode()),
                ))
            if re.search(r"\bspark_mode\s*(?:=>|\()\s*off\b", lowered) and spark_off_start is None:
                spark_off_start = index
            if spark_off_start is not None and re.search(r"\bspark_mode\s*(?:=>|\()\s*on\b", lowered):
                candidates.append(_spark_off_candidate(path, text, spark_off_start, index))
                spark_off_start = None
        if spark_off_start is not None:
            candidates.append(_spark_off_candidate(path, text, spark_off_start, max(spark_off_start, len(lines) - 1)))
    return tuple(candidates)


def _spark_off_candidate(path: str, text: str, start: int, end: int) -> EscapeHatchCandidate:
    return EscapeHatchCandidate(
        candidate_id=f"{path}:{start + 1}:SPARK_Mode Off", kind="SPARK_Mode Off",
        locations=(SourceLocation(repo_path=path, line=start + 1, end_line=end + 1),),
        origin="participant", declared=False,
        **provenance(path, "escape-hatch-catalog", text.encode()),
    )


def classify_lines(source_tree: str | Path | Mapping[str, str]) -> LineClassificationResult:
    files = load_source_tree(source_tree)
    spans = [*scan_construct_spans(files), *(
        ConstructSpan(
            construct_kind=item.kind,
            location=item.locations[0],
            matched_line_classes=(LineClass.TRUSTED_ESCAPE_HATCH,),
            selected_line_class=LineClass.TRUSTED_ESCAPE_HATCH,
            **provenance(item.locations[0].repo_path, "escape-hatch-catalog"),
        ) for item in detect_escape_hatches(files)
    )]
    precedence = {
        LineClass.TRUSTED_ESCAPE_HATCH: 0,
        LineClass.FLOW_CONTRACT: 1,
        LineClass.SPECIFICATION: 2,
        LineClass.PROOF_ANNOTATION: 3,
        LineClass.EXECUTABLE_CODE: 4,
    }
    result: dict[str, dict[int, LineClass]] = {}
    for path, text in files.items():
        if Path(path).suffix.casefold() not in {".adb", ".ads"}:
            continue
        classes: dict[int, LineClass] = {}
        for line_no, line in enumerate(text.splitlines(), 1):
            stripped = line.strip()
            if not stripped or stripped.startswith("--"):
                continue
            matches = [
                span.selected_line_class for span in spans
                if span.location.repo_path == path
                and span.location.line <= line_no <= (span.location.end_line or span.location.line)
            ]
            classes[line_no] = min(matches, key=precedence.get) if matches else LineClass.EXECUTABLE_CODE
        result[path] = classes
    return LineClassificationResult(spans=tuple(spans), line_classes=result)


def _analysis_units(files: Mapping[str, str]):
    lal = _import_libadalang()
    context = lal.AnalysisContext()
    units: dict[str, Any] = {}
    diagnostics: list[str] = []
    for path, text in files.items():
        if Path(path).suffix.casefold() not in {".adb", ".ads"}:
            continue
        unit = context.get_from_buffer(path, text)
        units[path] = unit
        diagnostics.extend(f"{path}: {diagnostic}" for diagnostic in unit.diagnostics)
    if diagnostics:
        raise SourceAnalysisError("Libadalang diagnostics prevent source analysis: " + "; ".join(diagnostics))
    if not units:
        raise SourceAnalysisError("no Ada source files were selected")
    return lal, units


def _walk(node: Any):
    yield node
    for child in getattr(node, "children", ()) or ():
        if child is not None:
            yield from _walk(child)


def _node_text(node: Any) -> str:
    return " ".join(str(getattr(node, "text", "")).split())


def _node_location(path: str, node: Any) -> SourceLocation:
    sloc = node.sloc_range
    return SourceLocation(
        repo_path=path,
        line=sloc.start.line,
        column=sloc.start.column,
        end_line=sloc.end.line,
        end_column=sloc.end.column,
    )


def _decl_name(node: Any) -> str | None:
    for attribute in ("f_name", "f_id", "f_subp_name"):
        value = getattr(node, attribute, None)
        text = _node_text(value) if value is not None else ""
        if text:
            return text
    match = re.search(r"\b(?:procedure|function|type|subtype|package)\s+([A-Za-z][A-Za-z0-9_.]*)", _node_text(node), re.I)
    return match.group(1) if match else None


def extract_specification(
    source_tree: str | Path | Mapping[str, str],
    *,
    declared_dependencies: frozenset[str] = frozenset(),
) -> ExtractedSpecification:
    """Extract selected elements after a successful Libadalang analysis.

    Name resolution failures and ambiguous declarations make the hash missing.
    Concrete compatibility remains disabled until the pinned Libadalang fixture
    proves this extractor against real Ada projects and imports.
    """

    files = load_source_tree(source_tree)
    _, units = _analysis_units(files)
    declarations: dict[str, list[tuple[str, Any]]] = {}
    selected_nodes: list[tuple[str, Any, str]] = []
    for path, unit in units.items():
        for node in _walk(unit.root):
            kind = type(node).__name__
            name = _decl_name(node)
            if name:
                declarations.setdefault(name.casefold(), []).append((path, node))
            text = _node_text(node)
            lowered = text.casefold()
            selected_kind = next((word for word in _SPEC_WORDS if re.search(rf"\b{re.escape(word)}\b\s*(?:=>|\()", lowered)), None)
            if selected_kind and len(text) < 100_000:
                selected_nodes.append((path, node, selected_kind))
    # Include explicitly declared helper dependencies as whole declarations.
    for dependency in sorted(declared_dependencies):
        matches = declarations.get(dependency.casefold(), [])
        if len(matches) == 1:
            selected_nodes.append((matches[0][0], matches[0][1], "declared-dependency"))

    unique: dict[tuple[str, int, int, str], tuple[str, Any, str]] = {}
    for path, node, kind in selected_nodes:
        sloc = node.sloc_range.start
        unique[(path, sloc.line, sloc.column, kind)] = (path, node, kind)
    selected_names = {
        name.casefold()
        for path, node, _ in unique.values()
        if (name := _decl_name(node)) is not None
    }
    unresolved: set[str] = set()
    elements: list[ResolvedSpecificationElement] = []
    for path, node, element_kind in unique.values():
        text = _node_text(node)
        identity_name = _decl_name(node) or f"{element_kind}@{node.sloc_range.start.line}:{node.sloc_range.start.column}"
        identity = f"{path}::{identity_name}::{element_kind}"
        dependencies: list[SpecificationDependency] = []
        seen_dependencies: set[str] = set()
        for child in _walk(node):
            if "Identifier" not in type(child).__name__:
                continue
            token = _node_text(child)
            if not token or token.casefold() in _ADA_KEYWORDS or token.casefold() in seen_dependencies:
                continue
            referenced = None
            try:
                referenced = child.p_referenced_decl
            except Exception:  # Libadalang property errors are fail-closed below.
                if token.casefold() in declarations:
                    unresolved.add(token)
            if referenced is None:
                continue
            target_name = _decl_name(referenced) or token
            seen_dependencies.add(target_name.casefold())
            resolved_matches = declarations.get(target_name.casefold(), [])
            resolved = len(resolved_matches) == 1 and (
                target_name.casefold() in selected_names or target_name in declared_dependencies
            )
            if not resolved:
                unresolved.add(target_name)
            dependencies.append(SpecificationDependency(
                target_identity=target_name,
                resolved=resolved,
                **provenance(path, "libadalang-name-resolution", files[path].encode()),
            ))
        element_hash = Hash.from_hex(hashlib.sha256(text.encode()).hexdigest())
        elements.append(ResolvedSpecificationElement(
            qualified_identity=identity,
            element_kind=element_kind,
            span=_node_location(path, node),
            canonical_resolved_token_tree=text,
            dependencies=tuple(dependencies),
            element_hash=element_hash,
            **provenance(path, "libadalang-specification-extractor", files[path].encode()),
        ))
    ordered = tuple(sorted(elements, key=lambda item: item.qualified_identity))
    if not ordered:
        specification_hash = Unavailable[Hash].unavailable("no-specification-elements", "Libadalang selected no configured specification element")
    elif unresolved:
        specification_hash = Unavailable[Hash].unavailable("unresolved-specification-dependency", ", ".join(sorted(unresolved)))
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
    evidence_path = next(iter(units))
    return ExtractedSpecification(
        elements=ordered,
        unresolved_dependencies=tuple(sorted(unresolved)),
        specification_hash=specification_hash,
        extraction_mode="name-resolved",
        **provenance(evidence_path, "libadalang-specification-extractor", files[evidence_path].encode()),
    )


def detect_interactive_proof(
    source_tree: str | Path | Mapping[str, str],
    session_artifacts: Sequence[tuple[str, bytes]],
    *,
    automatic_transformations: frozenset[str],
    participant_transformations: frozenset[str],
    script_languages: Mapping[str, str],
) -> InteractiveProofInventory:
    transformations: list[TransformationEvidence] = []
    scripts: list[ProofAssistantScript] = []
    for path, payload in session_artifacts:
        _, parsed, _ = parse_why3_session(payload, artifact=path)
        for item in parsed:
            if item.name in automatic_transformations:
                origin = "automatic-strategy"
            elif item.name in participant_transformations:
                origin = "participant"
            else:
                origin = "unclassified"
            transformations.append(TransformationEvidence(
                root_goal_id=item.native_goal_id,
                name=item.name,
                origin=origin,
                applications=item.applications,
                **provenance(path, "interactive-proof-rules", payload),
            ))
    for path, text in load_source_tree(source_tree).items():
        language = script_languages.get(Path(path).suffix.casefold())
        if not language:
            continue
        count = sum(1 for line in text.splitlines() if line.strip() and not line.lstrip().startswith(("--", "#", "(*")))
        goals_match = re.search(r"(?:goals|root_goals)\s*:\s*([^\n*)]+)", text, re.I)
        goal_ids = tuple(value.strip() for value in goals_match.group(1).split(",") if value.strip()) if goals_match else ()
        scripts.append(ProofAssistantScript(
            path=path, language=language, nonblank_noncomment_lines=count, root_goal_ids=goal_ids,
            **provenance(path, "interactive-proof-rules", text.encode()),
        ))
    return InteractiveProofInventory(
        transformation_names=tuple(item.name for item in transformations),
        proof_script_paths=tuple(item.path for item in scripts),
        transformations=tuple(transformations), scripts=tuple(scripts),
    )


def _mask_comments_and_strings(text: str) -> str:
    result: list[str] = []
    index = 0
    while index < len(text):
        if text.startswith("--", index):
            end = text.find("\n", index)
            end = len(text) if end < 0 else end
            result.append(" " * (end - index))
            index = end
        elif text[index] == '"':
            start = index
            index += 1
            while index < len(text):
                if text[index] == '"':
                    if index + 1 < len(text) and text[index + 1] == '"':
                        index += 2
                        continue
                    index += 1
                    break
                index += 1
            result.append(" " * (index - start))
        else:
            result.append(text[index])
            index += 1
    return "".join(result)


def generate_source_mutation(
    source_tree: str | Path | Mapping[str, str], kind: MutationKind, seed: int
) -> MutatedSource:
    files = load_source_tree(source_tree)
    # Parse before mutation and after mutation.  Absence of Libadalang is a hard failure.
    _analysis_units(files)
    rng = random.Random(seed)
    ada_files = {path: text for path, text in files.items() if Path(path).suffix.casefold() in {".adb", ".ads"}}
    if kind == MutationKind.SOURCE_IDENTIFIER_RENAMING:
        occurrences: list[tuple[str, str]] = []
        for path, text in ada_files.items():
            masked = _mask_comments_and_strings(text)
            occurrences.extend((path, match.group(0)) for match in _IDENT.finditer(masked) if match.group(0).casefold() not in _ADA_KEYWORDS)
        names = sorted({name for _, name in occurrences}, key=str.casefold)
        if not names:
            raise SourceAnalysisError("no Ada identifier is available for renaming")
        original = names[rng.randrange(len(names))]
        replacement = f"{original}_Mut_{seed & 0xffff:x}"
        pattern = re.compile(rf"\b{re.escape(original)}\b", re.I)
        mutated = dict(files)
        for path, text in ada_files.items():
            masked = _mask_comments_and_strings(text)
            replacements = [(match.start(), match.end()) for match in pattern.finditer(masked)]
            for start, end in reversed(replacements):
                text = text[:start] + replacement + text[end:]
            mutated[path] = text
        _analysis_units(mutated)
        return MutatedSource(files=mutated, source_map={original: replacement}, generator_version="gnatprove-libadalang-mutation-v1")
    if kind == MutationKind.SOURCE_DECLARATION_REORDERING:
        candidates: list[tuple[str, list[int]]] = []
        declaration = re.compile(r"^\s*(?:type|subtype|procedure|function|package)\s+[A-Za-z]", re.I)
        for path, text in ada_files.items():
            indices = [index for index, line in enumerate(text.splitlines()) if declaration.match(line) and ";" in line]
            if len(indices) >= 2:
                candidates.append((path, indices))
        if not candidates:
            raise SourceAnalysisError("no pair of one-line Ada declarations is available for safe reordering")
        path, indices = candidates[rng.randrange(len(candidates))]
        first, second = sorted(rng.sample(indices, 2))
        lines = files[path].splitlines(keepends=True)
        lines[first], lines[second] = lines[second], lines[first]
        mutated = dict(files)
        mutated[path] = "".join(lines)
        _analysis_units(mutated)
        return MutatedSource(files=mutated, source_map={"declaration-order": f"{path}:{first + 1}<->{second + 1}"}, generator_version="gnatprove-libadalang-mutation-v1")
    raise ValueError(f"unsupported GNATprove source mutation: {kind.value}")


def _switch_tokens(value: str) -> list[str]:
    return re.findall(r'"([^"]+)"', value)


def _parse_switches(tokens: Sequence[str], path: str, line: int) -> tuple[InspectedProofSetting, ...]:
    settings: list[InspectedProofSetting] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        name = token
        value: str | int | bool = True
        if token.startswith("--") and "=" in token:
            name, raw = token.split("=", 1)
            value = int(raw) if raw.isdigit() else raw
        elif token == "-j" and index + 1 < len(tokens):
            index += 1
            value = int(tokens[index]) if tokens[index].isdigit() else tokens[index]
        elif token.startswith("-j") and len(token) > 2:
            name, raw = "-j", token[2:]
            value = int(raw) if raw.isdigit() else raw
        settings.append(InspectedProofSetting(name=name, value=value, location=SourceLocation(repo_path=path, line=line)))
        index += 1
    return tuple(settings)


def inspect_project_switches(source_tree: str | Path | Mapping[str, str]) -> tuple[InspectedProofSetting, ...]:
    settings: list[InspectedProofSetting] = []
    pattern = re.compile(r"for\s+(?:Proof_)?Switches(?:\s*\([^)]*\))?\s+use\s*\((?P<body>.*?)\)\s*;", re.I | re.S)
    for path, text in load_source_tree(source_tree).items():
        if Path(path).suffix.casefold() != ".gpr":
            continue
        for match in pattern.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            settings.extend(_parse_switches(_switch_tokens(match.group("body")), path, line))
    return tuple(settings)


def resolve_switch_precedence(
    project_settings: Sequence[InspectedProofSetting],
    command_line: Sequence[str],
) -> dict[str, str | int | bool]:
    effective = {setting.name: setting.value for setting in project_settings}
    for setting in _parse_switches(tuple(command_line), "command-line", 1):
        effective[setting.name] = setting.value
    return effective
