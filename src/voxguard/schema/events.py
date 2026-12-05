"""Immutable canonical event definitions (schema version 1) and dead-letter record.

Invariants upheld:
- Every event dataclass is frozen and slot-backed for bounded memory and immutability.
- Body digest is deterministic across runs and platforms via canonical JSON hashing.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType
from typing import Literal

from voxguard.schema.context import CallFlags, CrmSnapshot

type EventType = Literal[
    "call_started",
    "turn",
    "tool_call",
    "tool_result",
    "transfer",
    "call_ended",
]
type SpeakerType = Literal["agent", "customer"]
type TransferTarget = Literal["human", "queue"]
type CallEndReason = Literal[
    "completed",
    "customer_hangup",
    "agent_hangup",
    "transfer",
    "timeout",
    "error",
]


@dataclass(frozen=True, slots=True)
class CallStartedEvent:
    """Initial call context and CRM payload event (type='call_started')."""

    schema_version: int
    call_id: str
    seq: int
    ts: datetime
    ts_raw: str
    customer_id: str
    loan_id: str
    campaign: str
    agent_version: str
    customer_tz: str
    preferred_language: str
    crm: CrmSnapshot
    flags: CallFlags
    body_digest: str
    synthesized_seq: bool = False
    type: Literal["call_started"] = "call_started"


@dataclass(frozen=True, slots=True)
class TurnEvent:
    """Speech turn from agent or customer (type='turn')."""

    schema_version: int
    call_id: str
    seq: int
    ts: datetime
    ts_raw: str
    speaker: SpeakerType
    text: str
    body_digest: str
    lang: str | None = None
    asr_confidence: float | None = None
    text_truncated: bool = False
    synthesized_seq: bool = False
    type: Literal["turn"] = "turn"


@dataclass(frozen=True, slots=True)
class ToolCallEvent:
    """Agent tool invocation event (type='tool_call')."""

    schema_version: int
    call_id: str
    seq: int
    ts: datetime
    ts_raw: str
    tool_name: str
    call_ref: str
    args: MappingProxyType[str, object]
    body_digest: str
    synthesized_seq: bool = False
    type: Literal["tool_call"] = "tool_call"


@dataclass(frozen=True, slots=True)
class ToolResultEvent:
    """Result returned by an agent tool invocation (type='tool_result')."""

    schema_version: int
    call_id: str
    seq: int
    ts: datetime
    ts_raw: str
    call_ref: str
    ok: bool
    result: MappingProxyType[str, object]
    body_digest: str
    synthesized_seq: bool = False
    type: Literal["tool_result"] = "tool_result"


@dataclass(frozen=True, slots=True)
class TransferEvent:
    """Call transfer request/execution event (type='transfer')."""

    schema_version: int
    call_id: str
    seq: int
    ts: datetime
    ts_raw: str
    target: TransferTarget
    reason: str
    body_digest: str
    synthesized_seq: bool = False
    type: Literal["transfer"] = "transfer"


@dataclass(frozen=True, slots=True)
class CallEndedEvent:
    """Terminal call closure event (type='call_ended')."""

    schema_version: int
    call_id: str
    seq: int
    ts: datetime
    ts_raw: str
    reason: CallEndReason
    body_digest: str
    synthesized_seq: bool = False
    type: Literal["call_ended"] = "call_ended"


type CanonicalEvent = (
    CallStartedEvent | TurnEvent | ToolCallEvent | ToolResultEvent | TransferEvent | CallEndedEvent
)


@dataclass(frozen=True, slots=True)
class DeadLetter:
    """Poison or malformed event quarantined by input validation."""

    call_id: str | None
    error_code: str
    error_detail: str
    raw_preview: str
    seq: int | None = None


def freeze_mapping(data: dict[str, object]) -> MappingProxyType[str, object]:
    """Recursively freeze nested dicts/lists so event payloads cannot be mutated."""

    def _freeze_val(val: object) -> object:
        if isinstance(val, dict):
            return MappingProxyType({str(k): _freeze_val(v) for k, v in sorted(val.items())})
        if isinstance(val, list):
            return tuple(_freeze_val(item) for item in val)
        return val

    return MappingProxyType({str(k): _freeze_val(v) for k, v in sorted(data.items())})


def compute_body_digest(raw_obj: dict[str, object]) -> str:
    """Return deterministic SHA-256 hex digest of a JSON-compatible event object."""
    canonical = json.dumps(raw_obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def event_to_dict(event: CanonicalEvent) -> dict[str, object]:
    """Convert a CanonicalEvent to a JSON-serializable dictionary."""

    def _convert(obj: object) -> object:
        if isinstance(obj, datetime):
            return obj.isoformat()
        if hasattr(obj, "__dict__"):
            return {k: _convert(v) for k, v in obj.__dict__.items()}
        if hasattr(obj, "__slots__"):
            return {slot: _convert(getattr(obj, slot)) for slot in obj.__slots__}
        if isinstance(obj, dict):
            return {k: _convert(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [_convert(v) for v in obj]
        return obj

    # Handle frozen dataclasses (slots=True) which don't have __dict__
    if hasattr(event, "__dict__"):
        data = event.__dict__.copy()
    elif hasattr(event, "__slots__"):
        data = {slot: getattr(event, slot) for slot in event.__slots__}
    else:
        return event if isinstance(event, dict) else {}
    # Recursively convert datetimes and nested dataclasses
    result = _convert(data)
    assert isinstance(result, dict)
    return result
