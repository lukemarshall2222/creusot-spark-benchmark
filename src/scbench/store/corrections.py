"""Validated Correction Records and deterministic effective-record folding."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from pydantic import Field

from scbench.core import ExclusionFlagReason, Hash, StrictModel, UtcInstant, canonical_payload_bytes, content_hash
from scbench.store.client import RecordEnvelope, RecordType, ResultsStore

if TYPE_CHECKING:
    from scbench.ops import OperationsStore

ORIGINAL_VALUE_HASH_DOMAIN = "correction-original-value-v1"
_FORBIDDEN_ENVELOPE_FIELDS = {
    "record_id",
    "id",
    "record_type",
    "schema_version",
    "write_sequence",
    "write_timestamp",
    "write_timestamp_utc",
    "payload_hash",
    "content_hash",
    "canonical_payload_bytes",
}
_EXPERIMENTAL_CONDITION_NAMES = {
    "experimental_condition",
    "experimental-condition",
    "Experimental_Condition",
}


class CorrectionChange(StrictModel):
    field: str = Field(min_length=1)
    original_value_hash: Hash
    replacement: Any


class CorrectionRecordPayload(StrictModel):
    target_record_id: UUID
    changes: tuple[CorrectionChange, ...] = Field(min_length=1)
    reason: str = Field(min_length=1)
    corrector: str = Field(min_length=1)
    authorization: str | None = None


class CorrectionValidationIssue(StrictModel):
    field: str
    code: str
    message: str


class CorrectionRejected(ValueError):
    def __init__(self, issues: tuple[CorrectionValidationIssue, ...]):
        self.issues = issues
        super().__init__("; ".join(f"{issue.field}: {issue.message}" for issue in issues))


class EffectiveRecord(StrictModel):
    original_record_id: UUID
    original_payload: Any
    effective_payload: Any
    original_values: dict[str, Any]
    correction_ids: tuple[UUID, ...]


def original_value_hash(value: Any) -> Hash:
    return Hash.from_hex(
        content_hash(ORIGINAL_VALUE_HASH_DOMAIN, canonical_payload_bytes(value))
    )


def _pointer_parts(pointer: str) -> tuple[str, ...]:
    if pointer == "":
        return ()
    if not pointer.startswith("/"):
        raise ValueError("field must be an RFC 6901 JSON Pointer")
    parts: list[str] = []
    for token in pointer[1:].split("/"):
        index = 0
        decoded = ""
        while index < len(token):
            if token[index] != "~":
                decoded += token[index]
                index += 1
                continue
            if index + 1 >= len(token) or token[index + 1] not in "01":
                raise ValueError("field contains an invalid JSON Pointer escape")
            decoded += "~" if token[index + 1] == "0" else "/"
            index += 2
        parts.append(decoded)
    return tuple(parts)


def _get_pointer(document: Any, pointer: str) -> Any:
    current = document
    for token in _pointer_parts(pointer):
        if isinstance(current, dict):
            if token not in current:
                raise KeyError(pointer)
            current = current[token]
        elif isinstance(current, list):
            if token == "-" or not token.isdigit() or int(token) >= len(current):
                raise KeyError(pointer)
            current = current[int(token)]
        else:
            raise KeyError(pointer)
    return current


def _set_pointer(document: Any, pointer: str, replacement: Any) -> None:
    parts = _pointer_parts(pointer)
    if not parts:
        raise ValueError("a Correction cannot replace the entire payload")
    parent = document
    for token in parts[:-1]:
        if isinstance(parent, dict):
            parent = parent[token]
        elif isinstance(parent, list):
            parent = parent[int(token)]
        else:  # validated before folding
            raise KeyError(pointer)
    final = parts[-1]
    if isinstance(parent, dict):
        if final not in parent:
            raise KeyError(pointer)
        parent[final] = deepcopy(replacement)
    elif isinstance(parent, list):
        parent[int(final)] = deepcopy(replacement)
    else:
        raise KeyError(pointer)


def _condition_forbidden(parts: tuple[str, ...]) -> bool:
    return any(part in _EXPERIMENTAL_CONDITION_NAMES for part in parts)


def _envelope_forbidden(parts: tuple[str, ...]) -> bool:
    return bool(parts) and parts[0] in _FORBIDDEN_ENVELOPE_FIELDS


def _exclusion_codes(value: Any) -> list[str]:
    codes: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"reason", "reason_code"} and isinstance(item, str):
                codes.append(item)
            else:
                codes.extend(_exclusion_codes(item))
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, str):
                codes.append(item)
            else:
                codes.extend(_exclusion_codes(item))
    return codes


def _correction_payloads(
    store: ResultsStore,
    target_id: UUID,
    *,
    before: UtcInstant | datetime | None = None,
) -> list[tuple[RecordEnvelope[Any], CorrectionRecordPayload]]:
    cutoff = before.root if isinstance(before, UtcInstant) else before
    found: list[tuple[RecordEnvelope[Any], CorrectionRecordPayload]] = []
    for envelope in store.records(RecordType.CORRECTION):
        if cutoff is not None and envelope.write_timestamp_utc.root >= cutoff:
            continue
        try:
            payload = CorrectionRecordPayload.model_validate(envelope.decoded_payload())
        except ValueError:
            continue
        if payload.target_record_id == target_id:
            found.append((envelope, payload))
    return sorted(found, key=lambda item: item[0].write_sequence)


def effective_record(
    store: ResultsStore,
    record_id: UUID | str,
    *,
    before: UtcInstant | datetime | None = None,
) -> EffectiveRecord:
    """Fold applicable Corrections in write order, optionally before an instant."""

    original = store.get(record_id)
    original_payload = original.decoded_payload()
    effective_payload = deepcopy(original_payload)
    original_values: dict[str, Any] = {}
    correction_ids: list[UUID] = []
    for envelope, correction in _correction_payloads(
        store, original.record_id, before=before
    ):
        correction_ids.append(envelope.record_id)
        for change in correction.changes:
            if change.field not in original_values:
                original_values[change.field] = deepcopy(
                    _get_pointer(original_payload, change.field)
                )
            _set_pointer(effective_payload, change.field, change.replacement)
    return EffectiveRecord(
        original_record_id=original.record_id,
        original_payload=original_payload,
        effective_payload=effective_payload,
        original_values=original_values,
        correction_ids=tuple(correction_ids),
    )


class CorrectionService:
    """Validate, append, reject, and audit field-level Corrections."""

    def __init__(
        self,
        store: ResultsStore,
        *,
        allow_corrections_to_corrections: bool = False,
        operations: "OperationsStore | None" = None,
    ) -> None:
        self.store = store
        self.allow_corrections_to_corrections = allow_corrections_to_corrections
        self.operations = operations

    def submit(
        self,
        correction: CorrectionRecordPayload | dict[str, Any],
        *,
        idempotency_key: str,
        requester: str | None = None,
    ) -> RecordEnvelope[Any]:
        issues: list[CorrectionValidationIssue] = []
        try:
            candidate = CorrectionRecordPayload.model_validate(correction)
        except ValueError as error:
            issue = CorrectionValidationIssue(
                field="$",
                code="invalid-correction",
                message=str(error),
            )
            self._reject((issue,), requester or "unknown", correction)
            raise CorrectionRejected((issue,)) from error

        try:
            target = self.store.get(candidate.target_record_id)
        except KeyError:
            issues.append(
                CorrectionValidationIssue(
                    field="target_record_id",
                    code="target-absent",
                    message="target record does not exist",
                )
            )
            target = None

        if target is not None and target.record_type == RecordType.CORRECTION and not self.allow_corrections_to_corrections:
            issues.append(
                CorrectionValidationIssue(
                    field="target_record_id",
                    code="correction-target-disabled",
                    message="corrections to Correction Records are disabled",
                )
            )
        if not candidate.reason.strip():
            issues.append(CorrectionValidationIssue(field="reason", code="missing-reason", message="reason is required"))
        if not candidate.corrector.strip():
            issues.append(CorrectionValidationIssue(field="corrector", code="missing-corrector", message="corrector is required"))

        current_payload = None
        if target is not None:
            current_payload = effective_record(self.store, target.record_id).effective_payload
        seen_fields: set[str] = set()
        for index, change in enumerate(candidate.changes):
            field_name = f"changes[{index}].field"
            try:
                parts = _pointer_parts(change.field)
            except ValueError as error:
                issues.append(CorrectionValidationIssue(field=field_name, code="invalid-field", message=str(error)))
                continue
            if change.field in seen_fields:
                issues.append(CorrectionValidationIssue(field=field_name, code="duplicate-field", message="a Correction may change a field only once"))
            seen_fields.add(change.field)
            if not parts:
                issues.append(CorrectionValidationIssue(field=field_name, code="whole-payload-forbidden", message="the whole payload cannot be corrected"))
                continue
            if _envelope_forbidden(parts):
                issues.append(CorrectionValidationIssue(field=field_name, code="envelope-field-forbidden", message="envelope-assigned fields cannot be corrected"))
            if _condition_forbidden(parts):
                issues.append(CorrectionValidationIssue(field=field_name, code="experimental-condition-forbidden", message="Experimental_Condition cannot be corrected"))
            if current_payload is not None:
                try:
                    current_value = _get_pointer(current_payload, change.field)
                except (KeyError, ValueError):
                    issues.append(CorrectionValidationIssue(field=field_name, code="field-absent", message="target payload does not contain the field"))
                else:
                    current_hash = original_value_hash(current_value)
                    if current_hash != change.original_value_hash:
                        issues.append(CorrectionValidationIssue(field=field_name, code="stale-original-value", message="original-value hash does not match the current effective value"))
            if "exclusion" in change.field.lower():
                for code in _exclusion_codes(change.replacement):
                    try:
                        ExclusionFlagReason(code)
                    except ValueError:
                        issues.append(CorrectionValidationIssue(field=field_name, code="unknown-exclusion-flag", message=f"unknown Exclusion_Flag reason code {code!r}"))

        if issues:
            rejection = tuple(issues)
            self._reject(rejection, requester or candidate.corrector, candidate.model_dump(mode="python"))
            raise CorrectionRejected(rejection)

        appended = self.store.append(
            RecordType.CORRECTION,
            "correction-record-v1",
            candidate,
            idempotency_key=idempotency_key,
        )
        if self.operations is not None and target is not None and target.record_type in {
            RecordType.RUN,
            RecordType.TASK_START,
        }:
            configuration = (
                effective_record(self.store, target.record_id).effective_payload.get("configuration", {})
                if isinstance(effective_record(self.store, target.record_id).effective_payload, dict)
                else {}
            )
            digest = configuration.get("content_hash")
            if isinstance(digest, dict):
                digest = digest.get("hex")
            self.operations.enqueue_derivation(
                trigger="correction-appended",
                source_record_id=target.record_id,
                correction_record_id=appended.record_id,
                configuration_version=configuration.get("version"),
                configuration_hash=digest,
                idempotency_key=f"metric-derivation:correction:{appended.record_id}",
            )
        return appended

    def _reject(self, issues: tuple[CorrectionValidationIssue, ...], requester: str, submitted: Any) -> None:
        target = None
        if isinstance(submitted, dict):
            target = submitted.get("target_record_id")
        self.store.append(
            RecordType.AUDIT,
            "audit-record-v1",
            {
                "event": "correction-rejected",
                "requester": requester,
                "target_record_id": str(target) if target is not None else None,
                "issues": [issue.model_dump(mode="python") for issue in issues],
            },
            idempotency_key=f"correction-rejection:{uuid4()}",
        )
