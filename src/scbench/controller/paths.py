"""Deterministic path portability validation for Controller inputs."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from typing import Self

from pydantic import Field, model_validator

from scbench.config.models import PathPortabilityRules
from scbench.core import StrictModel


class PathViolation(StrictModel):
    code: str = Field(min_length=1)
    path: str
    message: str = Field(min_length=1)
    segment: str | None = None
    counterparts: tuple[str, ...] = ()


class PortablePath(StrictModel):
    original_path: str = Field(min_length=1)
    canonical_key: str = Field(min_length=1)


class PathValidationResult(StrictModel):
    rule_id: str = Field(min_length=1)
    rule_version: str = Field(min_length=1)
    paths: tuple[PortablePath, ...] = ()
    violations: tuple[PathViolation, ...] = ()

    @property
    def valid(self) -> bool:
        return not self.violations

    def require_valid(self) -> tuple[PortablePath, ...]:
        if self.violations:
            detail = "; ".join(
                f"{item.code}: {item.path!r}: {item.message}" for item in self.violations
            )
            raise PathPortabilityError(detail, self)
        return self.paths


class PathPortabilityError(ValueError):
    def __init__(self, message: str, result: PathValidationResult) -> None:
        super().__init__(message)
        self.result = result


class PathPortabilityService:
    """Validate complete path sets without consulting the host filesystem."""

    def __init__(self, rules: PathPortabilityRules) -> None:
        self.rules = rules
        self._forbidden_keys = {
            self._canonical_segment(value) for value in rules.linux_incompatible_names
        }

    def _canonical_segment(self, value: str) -> str:
        return unicodedata.normalize(self.rules.unicode_normalization.value, value).casefold()

    def canonical_key(self, path: str) -> str:
        """Return the comparison-only key; never use it as a stored path."""

        return "/".join(self._canonical_segment(segment) for segment in path.split("/"))

    def validate(self, paths: Iterable[str]) -> PathValidationResult:
        values = tuple(paths)
        portable: list[PortablePath] = []
        violations: list[PathViolation] = []
        keys: dict[str, list[str]] = {}

        for value in values:
            path_violations = self._validate_one(value)
            violations.extend(path_violations)
            if path_violations:
                continue
            key = self.canonical_key(value)
            portable.append(PortablePath(original_path=value, canonical_key=key))
            keys.setdefault(key, []).append(value)

        for key in sorted(keys):
            originals = keys[key]
            if len(originals) < 2:
                continue
            for index, original in enumerate(originals):
                counterparts = tuple(
                    candidate for other_index, candidate in enumerate(originals)
                    if other_index != index
                )
                violations.append(PathViolation(
                    code="portable-path-collision",
                    path=original,
                    message=(
                        f"path collides under {self.rules.unicode_normalization.value} "
                        f"normalization and Unicode case folding"
                    ),
                    counterparts=counterparts,
                ))

        return PathValidationResult(
            rule_id=self.rules.rule_id,
            rule_version=self.rules.version,
            paths=tuple(portable),
            violations=tuple(sorted(
                violations,
                key=lambda item: (item.path, item.code, item.segment or "", item.counterparts),
            )),
        )

    def _validate_one(self, value: str) -> list[PathViolation]:
        failures: list[PathViolation] = []
        if not isinstance(value, str):
            return [PathViolation(
                code="path-not-text",
                path=repr(value),
                message="path must be UTF-8 text",
            )]
        try:
            value.encode("utf-8", errors="strict")
        except UnicodeEncodeError:
            failures.append(PathViolation(
                code="path-not-utf8",
                path=value,
                message="path contains text that cannot be encoded as UTF-8",
            ))
        if not value:
            failures.append(PathViolation(
                code="path-empty",
                path=value,
                message="path must not be empty",
            ))
            return failures
        if "\x00" in value:
            failures.append(PathViolation(
                code="path-nul",
                path=value,
                message="path must not contain NUL",
            ))
        if "\\" in value:
            failures.append(PathViolation(
                code="path-backslash",
                path=value,
                message="path must use POSIX '/' separators only",
            ))
        if value.startswith("/") or re.match(r"^[A-Za-z]:[/\\]", value):
            failures.append(PathViolation(
                code="path-absolute",
                path=value,
                message="path must be repository-relative",
            ))

        segments = value.split("/")
        for segment in segments:
            if segment == "":
                failures.append(PathViolation(
                    code="path-empty-segment",
                    path=value,
                    segment=segment,
                    message="path must not contain empty segments",
                ))
                continue
            if segment in {".", ".."}:
                failures.append(PathViolation(
                    code="path-traversal-segment",
                    path=value,
                    segment=segment,
                    message="path must not contain '.' or '..' segments",
                ))
            try:
                segment_size = len(segment.encode("utf-8", errors="strict"))
            except UnicodeEncodeError:
                segment_size = 0
            if segment_size > self.rules.maximum_segment_utf8_bytes:
                failures.append(PathViolation(
                    code="path-segment-too-long",
                    path=value,
                    segment=segment,
                    message=(
                        "path segment exceeds the configured Linux UTF-8 byte limit "
                        f"of {self.rules.maximum_segment_utf8_bytes}"
                    ),
                ))
            if self._canonical_segment(segment) in self._forbidden_keys:
                failures.append(PathViolation(
                    code="linux-incompatible-name",
                    path=value,
                    segment=segment,
                    message="path segment is forbidden by the declared Linux environment",
                ))
        return failures


class AtomicPathSet(StrictModel):
    """A validated complete object; construction fails rather than partially accepting."""

    paths: tuple[PortablePath, ...]

    @model_validator(mode="after")
    def unique_originals_and_keys(self) -> Self:
        originals = [item.original_path for item in self.paths]
        keys = [item.canonical_key for item in self.paths]
        if len(originals) != len(set(originals)) or len(keys) != len(set(keys)):
            raise ValueError("an atomic portable path set requires unique paths and keys")
        return self

    @classmethod
    def validate_complete(
        cls, service: PathPortabilityService, paths: Iterable[str]
    ) -> AtomicPathSet:
        return cls(paths=service.validate(paths).require_valid())
