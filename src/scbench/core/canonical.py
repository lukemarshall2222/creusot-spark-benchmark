"""Canonical JSON payloads and domain-separated content hashing."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any, TypeVar
from uuid import UUID

from pydantic import BaseModel

IEEE_754_SAFE_INTEGER = (1 << 53) - 1
T = TypeVar("T")


def _validate_unicode(value: str) -> str:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ValueError("canonical JSON strings must contain valid Unicode") from error
    return value


def _canonical_decimal(value: Decimal) -> str:
    if not value.is_finite():
        raise ValueError("canonical JSON does not permit non-finite decimals")
    if value.is_zero():
        return "0"
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def _normalize(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return _normalize(value.model_dump(mode="python"))
    if isinstance(value, Enum):
        return _normalize(value.value)
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        if abs(value) > IEEE_754_SAFE_INTEGER:
            return str(value)
        return value
    if isinstance(value, Decimal):
        return _canonical_decimal(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("canonical JSON does not permit NaN or infinity")
        return value
    if isinstance(value, str):
        return _validate_unicode(value)
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() != timezone.utc.utcoffset(value):
            raise ValueError("canonical datetimes must be UTC")
        if value.microsecond % 1_000:
            raise ValueError("canonical datetimes must have millisecond precision")
        return value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace(
            "+00:00", "Z"
        )
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (UUID, Path)):
        return str(value)
    if isinstance(value, Mapping):
        normalized: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("canonical JSON object keys must be strings")
            normalized[_validate_unicode(key)] = _normalize(item)
        return {
            key: normalized[key]
            for key in sorted(normalized, key=lambda item: item.encode("utf-16be"))
        }
    if isinstance(value, (list, tuple)):
        return [_normalize(item) for item in value]
    if isinstance(value, (set, frozenset)):
        raise TypeError("sets must be normalized with sort_set_like before serialization")
    raise TypeError(f"unsupported canonical JSON value: {type(value).__name__}")


def canonical_payload_bytes(value: Any) -> bytes:
    """Return deterministic UTF-8 JSON bytes suitable for verbatim storage."""
    normalized = _normalize(value)
    return json.dumps(
        normalized,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")


def canonical_json_bytes(value: Any) -> bytes:
    """Alias that emphasizes the payload's canonical JSON representation."""
    return canonical_payload_bytes(value)


def sort_set_like(
    values: Iterable[T], *, key: Callable[[T], Any] | None = None
) -> list[T]:
    """Sort a collection whose schema defines order as semantically irrelevant."""
    if key is not None:
        return sorted(values, key=key)
    return sorted(values, key=canonical_payload_bytes)


def content_hash(domain: str | bytes, payload_bytes: bytes) -> str:
    """Hash ``domain || NUL || payload`` with SHA-256."""
    domain_bytes = domain.encode("utf-8") if isinstance(domain, str) else domain
    if not domain_bytes:
        raise ValueError("hash domain cannot be empty")
    if b"\0" in domain_bytes:
        raise ValueError("hash domain cannot contain NUL")
    if not isinstance(payload_bytes, bytes):
        raise TypeError("payload_bytes must be bytes")
    return hashlib.sha256(domain_bytes + b"\0" + payload_bytes).hexdigest()
