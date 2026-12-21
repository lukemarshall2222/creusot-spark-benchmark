"""A tiny source language used by fake-adapter capability fixtures.

Declarations use one line each::

    contract demo uses helper: result >= 0
    lemma helper: true
    trusted-region bypass
    external-spec libc_copy uses missing_symbol: trusted
    transformation goal-1 split

Dependencies are explicit after ``uses`` so tests exercise name resolution rather
than syntax-only extraction.
"""

from __future__ import annotations

import random
import re
from collections.abc import Mapping
from pathlib import Path

from scbench.adapters.evidence import (
    ConstructSpan,
    EscapeHatchCandidate,
    ExtractedSpecification,
    ResolvedSpecificationElement,
    SpecificationDependency,
)
from scbench.adapters.fake.common import fake_hash, provenance
from scbench.adapters.protocol import LineClassificationResult, MutatedSource
from scbench.core import (
    Hash,
    LineClass,
    MutationKind,
    SourceLocation,
    Unavailable,
    canonical_payload_bytes,
    content_hash,
)

TOY_PARSER_VERSION = "toy-source-parser-v1"
_DECLARATION = re.compile(
    r"^(?P<kind>contract|invariant|assertion|lemma|trusted-region|external-spec|transformation)"
    r"\s+(?P<name>[A-Za-z_][A-Za-z0-9_.-]*)"
    r"(?:\s+uses\s+(?P<deps>[A-Za-z_][A-Za-z0-9_.-]*(?:\s*,\s*[A-Za-z_][A-Za-z0-9_.-]*)*))?"
    r"(?:\s*:\s*(?P<body>.*))?$"
)
_TRANSFORMATION = re.compile(
    r"^transformation\s+(?P<name>[A-Za-z_][A-Za-z0-9_.-]*)"
    r"\s+(?P<body>[A-Za-z_][A-Za-z0-9_.-]*)$"
)
_SPEC_KINDS = {"contract", "invariant", "lemma", "external-spec"}
_CLASS_BY_KIND = {
    "contract": LineClass.SPECIFICATION,
    "invariant": LineClass.PROOF_ANNOTATION,
    "assertion": LineClass.PROOF_ANNOTATION,
    "lemma": LineClass.PROOF_ANNOTATION,
    "trusted-region": LineClass.TRUSTED_ESCAPE_HATCH,
    "external-spec": LineClass.TRUSTED_ESCAPE_HATCH,
    "transformation": LineClass.PROOF_ANNOTATION,
}


def load_source_tree(source_tree: str | Path | Mapping[str, str]) -> dict[str, str]:
    if isinstance(source_tree, Mapping):
        return dict(sorted(source_tree.items()))
    root = Path(source_tree)
    if root.is_file():
        return {root.name: root.read_text(encoding="utf-8")}
    return {
        path.relative_to(root).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(root.rglob("*.toy"))
        if path.is_file()
    }


def _parse(source_tree: str | Path | Mapping[str, str]) -> list[dict[str, object]]:
    parsed: list[dict[str, object]] = []
    for path, text in load_source_tree(source_tree).items():
        for line_number, line in enumerate(text.splitlines(), 1):
            match = _DECLARATION.fullmatch(line.strip())
            transformation_match = None
            if match is None:
                transformation_match = _TRANSFORMATION.fullmatch(line.strip())
                if transformation_match is None:
                    continue
            if transformation_match is not None:
                parsed.append(
                    {
                        "path": path,
                        "line": line_number,
                        "kind": "transformation",
                        "name": transformation_match.group("name"),
                        "dependencies": (),
                        "body": transformation_match.group("body"),
                        "text": line.strip(),
                    }
                )
                continue
            dependencies = tuple(
                dependency.strip()
                for dependency in (match.group("deps") or "").split(",")
                if dependency.strip()
            )
            parsed.append(
                {
                    "path": path,
                    "line": line_number,
                    "kind": match.group("kind"),
                    "name": match.group("name"),
                    "dependencies": dependencies,
                    "body": match.group("body") or "",
                    "text": line.strip(),
                }
            )
    return parsed


def extract_specification(
    source_tree: str | Path | Mapping[str, str],
    *,
    declared_dependencies: frozenset[str] = frozenset(),
    extraction_mode: str = "name-resolved",
) -> ExtractedSpecification:
    files = load_source_tree(source_tree)
    declarations = _parse(files)
    definitions = {str(item["name"]): item for item in declarations}
    elements: list[ResolvedSpecificationElement] = []
    unresolved: set[str] = set()

    for item in declarations:
        if item["kind"] not in _SPEC_KINDS and item["name"] not in declared_dependencies:
            continue
        path = str(item["path"])
        location = SourceLocation(repo_path=path, line=int(item["line"]))
        dependencies: list[SpecificationDependency] = []
        for target in item["dependencies"]:  # type: ignore[union-attr]
            resolved = str(target) in definitions
            if not resolved:
                unresolved.add(str(target))
            dependencies.append(
                SpecificationDependency(
                    target_identity=str(target),
                    resolved=resolved,
                    **provenance(path, "fake-toy-name-resolution"),
                )
            )
        token_tree = " ".join(str(item["text"]).split())
        elements.append(
            ResolvedSpecificationElement(
                qualified_identity=str(item["name"]),
                element_kind=str(item["kind"]),
                span=location,
                canonical_resolved_token_tree=token_tree,
                dependencies=tuple(dependencies),
                element_hash=fake_hash(token_tree),
                **provenance(path, TOY_PARSER_VERSION, files[path].encode()),
            )
        )

    ordered = tuple(sorted(elements, key=lambda element: element.qualified_identity))
    if unresolved:
        specification_hash = Unavailable[Hash].unavailable(
            "unresolved-specification-dependency",
            ", ".join(sorted(unresolved)),
        )
    else:
        payload = canonical_payload_bytes(
            [
                {
                    "identity": element.qualified_identity,
                    "kind": element.element_kind,
                    "tokens": element.canonical_resolved_token_tree,
                    "dependencies": [dependency.target_identity for dependency in element.dependencies],
                }
                for element in ordered
            ]
        )
        specification_hash = Unavailable[Hash].with_value(
            Hash.from_hex(content_hash("specification-v1", payload))
        )
    evidence_path = next(iter(files), "source.toy")
    return ExtractedSpecification(
        elements=ordered,
        unresolved_dependencies=tuple(sorted(unresolved)),
        specification_hash=specification_hash,
        extraction_mode=extraction_mode,
        **provenance(evidence_path, "fake-specification-extractor"),
    )


def classify_lines(
    source_tree: str | Path | Mapping[str, str],
) -> LineClassificationResult:
    files = load_source_tree(source_tree)
    parsed_by_location = {
        (str(item["path"]), int(item["line"])): item for item in _parse(files)
    }
    spans: list[ConstructSpan] = []
    result: dict[str, dict[int, LineClass]] = {}
    for path, text in files.items():
        classes: dict[int, LineClass] = {}
        for line_number, line in enumerate(text.splitlines(), 1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            item = parsed_by_location.get((path, line_number))
            selected = (
                _CLASS_BY_KIND[str(item["kind"])]
                if item is not None
                else LineClass.EXECUTABLE_CODE
            )
            classes[line_number] = selected
            if item is not None:
                spans.append(
                    ConstructSpan(
                        construct_kind=str(item["kind"]),
                        location=SourceLocation(repo_path=path, line=line_number),
                        matched_line_classes=(selected,),
                        selected_line_class=selected,
                        **provenance(path, "fake-toy-classification"),
                    )
                )
        result[path] = classes
    return LineClassificationResult(spans=tuple(spans), line_classes=result)


def detect_escape_hatches(
    source_tree: str | Path | Mapping[str, str],
) -> tuple[EscapeHatchCandidate, ...]:
    files = load_source_tree(source_tree)
    candidates: list[EscapeHatchCandidate] = []
    for item in _parse(files):
        if item["kind"] not in {"trusted-region", "external-spec"}:
            continue
        path = str(item["path"])
        kind = "trusted-region" if item["kind"] == "trusted-region" else "external-specification"
        locations = [SourceLocation(repo_path=path, line=int(item["line"]))]
        extent = re.search(
            r"\bexcludes\s+(?P<path>[^:\s]+):(?P<start>[0-9]+)(?:-(?P<end>[0-9]+))?",
            str(item["body"]),
        )
        if extent is not None and extent.group("path") in files:
            locations.append(
                SourceLocation(
                    repo_path=extent.group("path"),
                    line=int(extent.group("start")),
                    end_line=int(extent.group("end") or extent.group("start")),
                )
            )
        candidates.append(
            EscapeHatchCandidate(
                candidate_id=f"{path}:{item['line']}:{item['name']}",
                kind=kind,
                locations=tuple(locations),
                origin="participant",
                declared=False,
                **provenance(path, "fake-toy-escape-hatch-catalog"),
            )
        )
    return tuple(candidates)


def mutate_source(
    source_tree: str | Path | Mapping[str, str], kind: MutationKind, seed: int
) -> MutatedSource:
    files = load_source_tree(source_tree)
    declarations = _parse(files)
    generator = random.Random(seed)
    if kind == MutationKind.SOURCE_IDENTIFIER_RENAMING:
        names = sorted({str(item["name"]) for item in declarations})
        if not names:
            raise ValueError("toy source has no identifier to rename")
        original = names[generator.randrange(len(names))]
        replacement = f"{original}_mut_{seed & 0xffff:x}"
        pattern = re.compile(rf"(?<![A-Za-z0-9_.-]){re.escape(original)}(?![A-Za-z0-9_.-])")
        mutated = {path: pattern.sub(replacement, text) for path, text in files.items()}
        return MutatedSource(
            files=mutated,
            source_map={original: replacement},
            generator_version="fake-toy-mutation-v1",
        )
    if kind == MutationKind.SOURCE_DECLARATION_REORDERING:
        mutated: dict[str, str] = {}
        for path, text in files.items():
            lines = text.splitlines()
            indices = [
                index for index, line in enumerate(lines) if _DECLARATION.fullmatch(line.strip())
            ]
            declaration_lines = [lines[index] for index in indices]
            generator.shuffle(declaration_lines)
            for index, replacement in zip(indices, declaration_lines, strict=True):
                lines[index] = replacement
            suffix = "\n" if text.endswith("\n") else ""
            mutated[path] = "\n".join(lines) + suffix
        return MutatedSource(
            files=mutated,
            source_map={"declaration-order": f"seed:{seed}"},
            generator_version="fake-toy-mutation-v1",
        )
    raise ValueError(f"unsupported toy source mutation: {kind.value}")
