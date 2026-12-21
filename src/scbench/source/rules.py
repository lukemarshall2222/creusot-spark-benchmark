"""Resolve concrete source-analysis rules selected by the configuration."""

from __future__ import annotations

from typing import Any, TypeVar

from pydantic import ValidationError

from scbench.adapters.protocol import AdapterManifest
from scbench.config.models import ExperimentConfiguration
from scbench.core import Tool, VersionedRuleRef
from scbench.source.models import (
    ClassificationRules,
    EscapeHatchCatalog,
    InteractiveProofRules,
    SourceRuleSet,
    SpecificationExtractionRules,
)

RuleModel = TypeVar(
    "RuleModel",
    SpecificationExtractionRules,
    ClassificationRules,
    EscapeHatchCatalog,
    InteractiveProofRules,
)


def _selected(
    values: dict[str, VersionedRuleRef], tool: Tool, version: str
) -> VersionedRuleRef | None:
    for key in (f"{tool.value}:{version}", f"{tool.value}/{version}", version):
        if key in values:
            return values[key]
    return None


def _resolve(
    reference: VersionedRuleRef | None,
    category: str,
    manifest: AdapterManifest,
    model: type[RuleModel],
) -> RuleModel | None:
    if reference is None:
        return None
    category_values = manifest.source_analysis_rule_definitions.get(category, {})
    raw = category_values.get(reference.id)
    if raw is None:
        return None
    values = dict(raw)
    values["rule"] = reference.model_dump(mode="python")
    try:
        return model.model_validate(values)
    except ValidationError:
        return None


def resolve_source_rule_set(
    configuration: ExperimentConfiguration,
    tool: Tool,
    manifest: AdapterManifest,
) -> SourceRuleSet:
    pin = configuration.tools.get(tool)
    if pin is None:
        return SourceRuleSet()
    version = pin.tool_version
    configured = configuration.rules
    return SourceRuleSet(
        specification=_resolve(
            _selected(configured.specification_extraction_rules, tool, version),
            "specification",
            manifest,
            SpecificationExtractionRules,
        ),
        classification=_resolve(
            _selected(configured.classification_rules, tool, version),
            "classification",
            manifest,
            ClassificationRules,
        ),
        escape_hatches=_resolve(
            _selected(configured.escape_hatch_catalogs, tool, version),
            "escape_hatches",
            manifest,
            EscapeHatchCatalog,
        ),
        interactive=_resolve(
            _selected(configured.interactive_proof_rules, tool, version),
            "interactive",
            manifest,
            InteractiveProofRules,
        ),
    )
