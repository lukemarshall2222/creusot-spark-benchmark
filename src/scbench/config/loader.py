"""Strict YAML loading with aggregated, path-addressed diagnostics."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.error import MarkedYAMLError
from ruamel.yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode
from ruamel.yaml.tokens import AliasToken, AnchorToken

from scbench.config.models import ExperimentConfiguration, IEEE_754_SAFE_INTEGER


@dataclass(frozen=True, slots=True)
class ConfigurationError:
    path: str
    code: str
    message: str
    line: int | None = None
    column: int | None = None


@dataclass(frozen=True, slots=True)
class ConfigurationLoadResult:
    configuration: ExperimentConfiguration | None
    errors: tuple[ConfigurationError, ...]

    @property
    def ok(self) -> bool:
        return self.configuration is not None and not self.errors


def _child_path(path: str, key: str) -> str:
    if key.isidentifier():
        return f"{path}.{key}"
    escaped = key.replace("\\", "\\\\").replace('"', '\\"')
    return f'{path}["{escaped}"]'


def _location(node: Node) -> tuple[int | None, int | None]:
    mark = getattr(node, "start_mark", None)
    if mark is None:
        return None, None
    return mark.line + 1, mark.column + 1


def _node_errors(node: Node, path: str, errors: list[ConfigurationError]) -> None:
    line, column = _location(node)
    if isinstance(node, MappingNode):
        seen: dict[str, ScalarNode] = {}
        for key_node, value_node in node.value:
            if not isinstance(key_node, ScalarNode):
                key_path = path
                errors.append(
                    ConfigurationError(
                        path=key_path,
                        code="non-scalar-key",
                        message="mapping keys must be scalar strings",
                        line=line,
                        column=column,
                    )
                )
                _node_errors(value_node, key_path, errors)
                continue
            key = str(key_node.value)
            key_path = _child_path(path, key)
            if key in seen:
                duplicate_line, duplicate_column = _location(key_node)
                errors.append(
                    ConfigurationError(
                        path=key_path,
                        code="duplicate-key",
                        message=f"duplicate mapping key {key!r}",
                        line=duplicate_line,
                        column=duplicate_column,
                    )
                )
            else:
                seen[key] = key_node
            _node_errors(value_node, key_path, errors)
        return

    if isinstance(node, SequenceNode):
        for index, value_node in enumerate(node.value):
            _node_errors(value_node, f"{path}[{index}]", errors)
        return

    if not isinstance(node, ScalarNode) or node.style is not None:
        return

    tag = node.tag
    text = str(node.value)
    if tag == "tag:yaml.org,2002:timestamp":
        errors.append(
            ConfigurationError(
                path=path,
                code="implicit-timestamp",
                message="implicit timestamps are forbidden; quote this value as a string",
                line=line,
                column=column,
            )
        )
    elif tag == "tag:yaml.org,2002:float":
        lowered = text.lower().replace("_", "")
        if lowered in {".nan", ".inf", "+.inf", "-.inf"}:
            errors.append(
                ConfigurationError(
                    path=path,
                    code="non-finite-number",
                    message="non-finite numbers are forbidden",
                    line=line,
                    column=column,
                )
            )
    elif tag == "tag:yaml.org,2002:int":
        try:
            integer = int(text.replace("_", ""), 0)
        except ValueError:
            try:
                integer = int(text.replace("_", ""), 10)
            except ValueError:
                return
        if abs(integer) > IEEE_754_SAFE_INTEGER:
            errors.append(
                ConfigurationError(
                    path=path,
                    code="plain-large-integer",
                    message="integers outside the IEEE-754 exact range must be quoted decimal strings",
                    line=line,
                    column=column,
                )
            )


def _validation_path(location: tuple[Any, ...]) -> str:
    path = "$"
    for part in location:
        if part == "root":
            continue
        if isinstance(part, int):
            path += f"[{part}]"
        else:
            path = _child_path(path, str(part))
    return path


def _pydantic_errors(error: ValidationError) -> list[ConfigurationError]:
    return [
        ConfigurationError(
            path=_validation_path(tuple(item["loc"])),
            code=str(item["type"]),
            message=str(item["msg"]),
        )
        for item in error.errors(include_url=False, include_context=False, include_input=False)
    ]


def load_experiment_configuration(source_yaml: str | bytes) -> ConfigurationLoadResult:
    """Load configuration YAML without accepting YAML's ambiguous features.

    Structural and schema errors are accumulated whenever parsing can safely
    continue. Every diagnostic uses a JSONPath-like document path.
    """

    if isinstance(source_yaml, bytes):
        try:
            text = source_yaml.decode("utf-8")
        except UnicodeDecodeError as error:
            return ConfigurationLoadResult(
                configuration=None,
                errors=(
                    ConfigurationError(
                        path="$",
                        code="invalid-utf8",
                        message=str(error),
                    ),
                ),
            )
    elif isinstance(source_yaml, str):
        text = source_yaml
    else:
        raise TypeError("source_yaml must be str or UTF-8 bytes")

    yaml = YAML(typ="safe", pure=True)
    yaml.allow_duplicate_keys = True
    errors: list[ConfigurationError] = []

    try:
        for token in yaml.scan(text):
            if isinstance(token, (AnchorToken, AliasToken)):
                mark = token.start_mark
                kind = "anchor" if isinstance(token, AnchorToken) else "alias"
                errors.append(
                    ConfigurationError(
                        path="$",
                        code=f"yaml-{kind}",
                        message=f"YAML {kind}s are forbidden",
                        line=mark.line + 1,
                        column=mark.column + 1,
                    )
                )
        document = yaml.compose(text)
        if document is not None:
            _node_errors(document, "$", errors)
        raw = yaml.load(text)
    except MarkedYAMLError as error:
        mark = error.problem_mark or error.context_mark
        errors.append(
            ConfigurationError(
                path="$",
                code="invalid-yaml",
                message=error.problem or str(error),
                line=None if mark is None else mark.line + 1,
                column=None if mark is None else mark.column + 1,
            )
        )
        return ConfigurationLoadResult(configuration=None, errors=tuple(errors))

    if raw is None:
        errors.append(ConfigurationError(path="$", code="empty-document", message="configuration document is empty"))
        return ConfigurationLoadResult(configuration=None, errors=tuple(errors))
    if not isinstance(raw, dict):
        errors.append(ConfigurationError(path="$", code="invalid-root", message="configuration document must be a mapping"))
        return ConfigurationLoadResult(configuration=None, errors=tuple(errors))

    # Defense in depth for YAML implementations that spell non-finite values in
    # forms not visible through the scalar tag checks above.
    def find_non_finite(value: Any, path: str) -> None:
        if isinstance(value, float) and not math.isfinite(value):
            if not any(item.path == path and item.code == "non-finite-number" for item in errors):
                errors.append(ConfigurationError(path=path, code="non-finite-number", message="non-finite numbers are forbidden"))
        elif isinstance(value, dict):
            for key, item in value.items():
                find_non_finite(item, _child_path(path, str(key)))
        elif isinstance(value, list):
            for index, item in enumerate(value):
                find_non_finite(item, f"{path}[{index}]")

    find_non_finite(raw, "$")

    configuration: ExperimentConfiguration | None = None
    try:
        configuration = ExperimentConfiguration.model_validate(raw)
    except ValidationError as error:
        errors.extend(_pydantic_errors(error))

    if errors:
        configuration = None
    return ConfigurationLoadResult(configuration=configuration, errors=tuple(errors))
