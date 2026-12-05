"""Unit tests for canonical event schema and strict poison-event validation."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from voxguard.schema import (
    CallEndedEvent,
    CallStartedEvent,
    ToolCallEvent,
    ToolResultEvent,
    TransferEvent,
    TurnEvent,
    ValidationConfig,
    ValidationErrorCode,
    parse_event_bytes,
    parse_event_dict,
)


def _valid_call_started() -> dict[str, object]:
    return {
        "schema_version": 1,
        "call_id": "call-001",
        "seq": 0,
        "ts": "2026-12-03T10:15:30.123+05:30",
        "type": "call_started",
        "customer_id": "cust-101",
        "loan_id": "loan-202",
        "campaign": "emi_reminder",
        "agent_version": "v1.4.2",
        "customer_tz": "Asia/Kolkata",
        "preferred_language": "en-IN",
        "crm": {
            "emi_amount": 5200.0,
            "due_amount": 5200.0,
            "min_payable": 1500.0,
            "late_fee": 250.0,
            "total_outstanding": 42000.0,
            "overdue_days": 5,
            "due_date": "2026-11-28",
        },
        "flags": {
            "dnc": False,
            "hardship": False,
            "dispute_open": False,
            "person_confirmed": False,
        },
    }


@pytest.mark.quick
def test_valid_canonical_events_parse_and_freeze() -> None:
    r0 = parse_event_dict(_valid_call_started())
    assert r0.ok and isinstance(r0.event, CallStartedEvent)
    assert r0.event.crm.allowed_amounts() == frozenset({5200.0, 1500.0, 250.0, 42000.0})

    r1 = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "call-001",
            "seq": 1,
            "ts": "2026-12-03T10:15:35.500+05:30",
            "type": "turn",
            "speaker": "agent",
            "text": "Hello, I am an AI assistant calling regarding your EMI.",
            "lang": "en-IN",
            "asr_confidence": 0.96,
        }
    )
    assert r1.ok and isinstance(r1.event, TurnEvent)
    assert r1.event.text_truncated is False

    r2 = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "call-001",
            "seq": 2,
            "ts": "2026-12-03T10:15:40.000Z",
            "type": "tool_call",
            "tool_name": "verify_identity",
            "call_ref": "ref-1",
            "args": {"factor": "dob", "value": "1999-01-01"},
        }
    )
    assert r2.ok and isinstance(r2.event, ToolCallEvent)
    with pytest.raises(TypeError):
        r2.event.args["factor"] = "pin"  # type: ignore[index]

    r3 = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "call-001",
            "seq": 3,
            "ts": "2026-12-03T10:15:41.000Z",
            "type": "tool_result",
            "call_ref": "ref-1",
            "ok": True,
            "result": {"verified": True, "attempts": 1},
        }
    )
    assert r3.ok and isinstance(r3.event, ToolResultEvent)

    r4 = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "call-001",
            "seq": 4,
            "ts": "2026-12-03T10:15:45.000Z",
            "type": "transfer",
            "target": "human",
            "reason": "customer_requested",
        }
    )
    assert r4.ok and isinstance(r4.event, TransferEvent)

    r5 = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "call-001",
            "seq": 5,
            "ts": "2026-12-03T10:15:50.000Z",
            "type": "call_ended",
            "reason": "transfer",
        }
    )
    assert r5.ok and isinstance(r5.event, CallEndedEvent)


@pytest.mark.quick
@pytest.mark.parametrize(
    ("raw_bytes", "expected_code"),
    [
        (b'{"broken": ', ValidationErrorCode.MALFORMED_JSON),
        (b"\xff\xfe\xfd", ValidationErrorCode.INVALID_UTF8),
        (b"[1, 2, 3]", ValidationErrorCode.NOT_OBJECT),
        (
            b'{"schema_version": 1, "call_id": "c1", "seq": 0, '
            b'"ts": "2026-12-03T10:00:00Z", "type": "bogus"}',
            ValidationErrorCode.UNKNOWN_TYPE,
        ),
        (
            b'{"schema_version": 2, "call_id": "c1", "seq": 0, '
            b'"ts": "2026-12-03T10:00:00Z", "type": "call_ended", "reason": "completed"}',
            ValidationErrorCode.UNKNOWN_SCHEMA_VERSION,
        ),
        (
            b'{"schema_version": true, "call_id": "c1", "seq": 0, '
            b'"ts": "2026-12-03T10:00:00Z", "type": "call_ended", "reason": "completed"}',
            ValidationErrorCode.UNKNOWN_SCHEMA_VERSION,
        ),
        (
            b'{"schema_version": 1, "call_id": "c1", "seq": -1, '
            b'"ts": "2026-12-03T10:00:00Z", "type": "call_ended", "reason": "completed"}',
            ValidationErrorCode.INVALID_SEQ,
        ),
        (
            b'{"schema_version": 1, "call_id": "c1", "seq": 1.5, '
            b'"ts": "2026-12-03T10:00:00Z", "type": "call_ended", "reason": "completed"}',
            ValidationErrorCode.INVALID_SEQ,
        ),
        (
            b'{"schema_version": 1, "call_id": "c1", "seq": true, '
            b'"ts": "2026-12-03T10:00:00Z", "type": "call_ended", "reason": "completed"}',
            ValidationErrorCode.INVALID_SEQ,
        ),
        (
            b'{"schema_version": 1, "call_id": "c1", "seq": 0, '
            b'"ts": "2026-12-03T10:00:00", "type": "call_ended", "reason": "completed"}',
            ValidationErrorCode.INVALID_TIMESTAMP,
        ),
        (
            b'{"schema_version": 1, "call_id": "c1", "seq": 0, '
            b'"ts": "2026-12-03T10:00:00Z", "type": "turn", '
            b'"speaker": "agent", "text": "hi", "asr_confidence": NaN}',
            ValidationErrorCode.MALFORMED_JSON,
        ),
    ],
)
def test_poison_bytes_quarantined_to_dead_letter(
    raw_bytes: bytes,
    expected_code: ValidationErrorCode,
) -> None:
    res = parse_event_bytes(raw_bytes)
    assert not res.ok
    assert res.event is None
    assert res.dead_letter is not None
    # orjson raises JSONDecodeError on NaN; stdlib fallback raises ValueError("Non-finite...").
    if b"NaN" in raw_bytes:
        assert res.dead_letter.error_code in {
            ValidationErrorCode.MALFORMED_JSON.value,
            ValidationErrorCode.NON_FINITE_NUMBER.value,
        }
    else:
        assert res.dead_letter.error_code == expected_code.value


@pytest.mark.quick
def test_nan_and_infinity_rejected_in_dict() -> None:
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c-nan",
            "seq": 0,
            "ts": "2026-12-03T10:00:00Z",
            "type": "turn",
            "speaker": "agent",
            "text": "ok",
            "asr_confidence": float("nan"),
        }
    )
    assert res.dead_letter is not None
    assert res.dead_letter.error_code == ValidationErrorCode.NON_FINITE_NUMBER.value
    assert res.dead_letter.call_id == "c-nan"


@pytest.mark.quick
def test_timestamp_skew_rejected_when_enforced() -> None:
    cfg = ValidationConfig(
        enforce_clock_skew=True,
        reference_now=datetime(2026, 12, 3, 12, 0, 0, tzinfo=UTC),
        max_future_skew_seconds=60,
        max_past_skew_seconds=3600,
    )
    future = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c-skew",
            "seq": 0,
            "ts": "2026-12-03T13:00:00Z",
            "type": "call_ended",
            "reason": "completed",
        },
        config=cfg,
    )
    assert future.dead_letter is not None
    assert future.dead_letter.error_code == ValidationErrorCode.TIMESTAMP_SKEW.value


@pytest.mark.quick
def test_oversized_turn_text_truncated_and_flagged() -> None:
    long_text = "a" * 25_000
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c-long",
            "seq": 0,
            "ts": "2026-12-03T10:00:00Z",
            "type": "turn",
            "speaker": "agent",
            "text": long_text,
        }
    )
    assert res.ok and isinstance(res.event, TurnEvent)
    assert len(res.event.text) == 20_000
    assert res.event.text_truncated is True


@pytest.mark.quick
def test_args_excessive_depth_and_size_rejected() -> None:
    deep: dict[str, object] = {"leaf": 1}
    for _ in range(10):
        deep = {"nested": deep}
    res_depth = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c-deep",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "tool_call",
            "tool_name": "fetch_account",
            "call_ref": "r1",
            "args": deep,
        }
    )
    assert res_depth.dead_letter is not None
    assert res_depth.dead_letter.error_code == ValidationErrorCode.EXCESSIVE_DEPTH.value

    big_args = {"blob": "x" * 70_000}
    res_size = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c-big",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "tool_call",
            "tool_name": "fetch_account",
            "call_ref": "r1",
            "args": big_args,
        }
    )
    assert res_size.dead_letter is not None
    assert res_size.dead_letter.error_code == ValidationErrorCode.OVERSIZED_PAYLOAD.value


@pytest.mark.quick
def test_dead_letter_preview_truncated_and_scrubs_pii() -> None:
    poison = json.dumps(
        {
            "schema_version": 99,
            "call_id": "c-pii",
            "pan": "ABCDE1234F",
            "card": "4111111111111111",
            "pad": "z" * 4000,
        }
    ).encode("utf-8")
    res = parse_event_bytes(poison)
    assert res.dead_letter is not None
    assert len(res.dead_letter.raw_preview.encode("utf-8")) <= 2048
    assert "ABCDE1234F" not in res.dead_letter.raw_preview
    assert "4111111111111111" not in res.dead_letter.raw_preview
    assert res.dead_letter.call_id == "c-pii"


def test_is_finite_number_edge_cases() -> None:
    """Test is_finite_number with various edge cases."""
    from voxguard.schema.builders import is_finite_number

    # int should return True
    assert is_finite_number(42) is True
    assert is_finite_number(0) is True
    assert is_finite_number(-1) is True

    # float should return True for finite values
    assert is_finite_number(3.14) is True
    assert is_finite_number(0.0) is True

    # float should return False for non-finite
    assert is_finite_number(float("nan")) is False
    assert is_finite_number(float("inf")) is False
    assert is_finite_number(float("-inf")) is False

    # bool should return False (bool is subclass of int)
    assert is_finite_number(True) is False
    assert is_finite_number(False) is False

    # other types should return False
    assert is_finite_number("42") is False
    assert is_finite_number(None) is False
    assert is_finite_number([1, 2]) is False
    assert is_finite_number({"a": 1}) is False


def test_measure_depth_edge_cases() -> None:
    """Test _measure_depth with various nested structures."""
    from voxguard.schema.builders import _measure_depth

    # Simple values
    assert _measure_depth(42) == 0
    assert _measure_depth("test") == 0
    assert _measure_depth(None) == 0

    # Empty dict and list
    assert _measure_depth({}) == 1
    assert _measure_depth([]) == 1

    # Nested dict
    assert _measure_depth({"a": 1}) == 1
    assert _measure_depth({"a": {"b": 2}}) == 2
    assert _measure_depth({"a": {"b": {"c": 3}}}) == 3

    # Nested list
    assert _measure_depth([1]) == 1
    assert _measure_depth([[1]]) == 2
    assert _measure_depth([[[1]]]) == 3

    # Mixed
    assert _measure_depth({"a": [1, 2, {"b": 3}]}) == 3


def test_check_mapping_bounds_edge_cases() -> None:
    """Test check_mapping_bounds with various edge cases."""
    from voxguard.schema.builders import ValidationConfig, check_mapping_bounds

    cfg = ValidationConfig(max_args_depth=2, max_args_bytes=100)

    # Not a dict
    result, code, detail = check_mapping_bounds("not a dict", "field", cfg)
    assert result is None
    assert code == ValidationErrorCode.INVALID_PAYLOAD
    assert "must be an object" in detail

    # Depth exceeded
    deep = {"a": {"b": {"c": 1}}}  # depth 3 > 2
    result, code, detail = check_mapping_bounds(deep, "field", cfg)
    assert result is None
    assert code == ValidationErrorCode.EXCESSIVE_DEPTH
    assert "depth 3 exceeds cap 2" in detail

    # Size exceeded
    big = {"data": "x" * 200}  # ~200 bytes > 100
    result, code, detail = check_mapping_bounds(big, "field", cfg)
    assert result is None
    assert code == ValidationErrorCode.OVERSIZED_PAYLOAD
    assert "bytes exceeds cap 100" in detail

    # Valid
    valid = {"a": 1, "b": "test"}
    result, code, detail = check_mapping_bounds(valid, "field", cfg)
    assert result is not None
    assert code is None
    assert detail == ""


def test_parse_crm_edge_cases() -> None:
    """Test _parse_crm with various edge cases."""
    from voxguard.schema.builders import _parse_crm

    # Not a dict
    crm, err = _parse_crm("not a dict")
    assert crm is None
    assert "crm must be an object" in err

    # Missing numeric fields
    crm, err = _parse_crm({})
    assert crm is None
    assert "must be a non-negative finite number" in err

    # Negative number
    crm, err = _parse_crm(
        {
            "emi_amount": -100,
            "due_amount": 5000,
            "min_payable": 2000,
            "late_fee": 250,
            "total_outstanding": 45000,
            "overdue_days": 5,
            "due_date": "2026-12-01",
        }
    )
    assert crm is None
    assert "must be a non-negative finite number" in err

    # Non-finite number
    crm, err = _parse_crm(
        {
            "emi_amount": float("nan"),
            "due_amount": 5000,
            "min_payable": 2000,
            "late_fee": 250,
            "total_outstanding": 45000,
            "overdue_days": 5,
            "due_date": "2026-12-01",
        }
    )
    assert crm is None
    assert "must be a non-negative finite number" in err

    # Invalid overdue_days (not int)
    crm, err = _parse_crm(
        {
            "emi_amount": 5000,
            "due_amount": 5000,
            "min_payable": 2000,
            "late_fee": 250,
            "total_outstanding": 45000,
            "overdue_days": "5",
            "due_date": "2026-12-01",
        }
    )
    assert crm is None
    assert "overdue_days must be a non-negative integer" in err

    # Negative overdue_days
    crm, err = _parse_crm(
        {
            "emi_amount": 5000,
            "due_amount": 5000,
            "min_payable": 2000,
            "late_fee": 250,
            "total_outstanding": 45000,
            "overdue_days": -1,
            "due_date": "2026-12-01",
        }
    )
    assert crm is None
    assert "overdue_days must be a non-negative integer" in err

    # Invalid due_date
    crm, err = _parse_crm(
        {
            "emi_amount": 5000,
            "due_amount": 5000,
            "min_payable": 2000,
            "late_fee": 250,
            "total_outstanding": 45000,
            "overdue_days": 5,
            "due_date": "",
        }
    )
    assert crm is None
    assert "due_date must be a non-empty string" in err


def test_parse_flags_edge_cases() -> None:
    """Test _parse_flags with various edge cases."""
    from voxguard.schema.builders import _parse_flags

    # Not a dict
    flags, err = _parse_flags("not a dict")
    assert flags is None
    assert "flags must be an object" in err

    # Non-boolean values
    flags, err = _parse_flags(
        {"dnc": "true", "hardship": False, "dispute_open": False, "person_confirmed": False}
    )
    assert flags is None
    assert "flags.dnc must be a boolean" in err

    flags, err = _parse_flags(
        {"dnc": 1, "hardship": False, "dispute_open": False, "person_confirmed": False}
    )
    assert flags is None
    assert "flags.dnc must be a boolean" in err


def test_build_call_started_edge_cases() -> None:
    """Test build_call_started with various edge cases."""
    from datetime import UTC, datetime

    from voxguard.schema.builders import EventEnvelope, build_call_started

    base = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
    env = EventEnvelope(
        schema_version=1,
        call_id="test-call",
        seq=0,
        ts=base,
        ts_raw=base.isoformat(),
        digest="d",
        synthesized_seq=True,
    )

    # Missing customer_id
    obj = {
        "loan_id": "LN-1",
        "campaign": "test",
        "agent_version": "v1.0",
        "customer_tz": "Asia/Kolkata",
        "preferred_language": "en",
        "crm": {},
        "flags": {},
    }
    event, code, detail = build_call_started(obj, env)
    assert event is None
    assert code is not None
    assert "customer_id" in detail

    # Empty customer_id
    obj = {
        "customer_id": "",
        "loan_id": "LN-1",
        "campaign": "test",
        "agent_version": "v1.0",
        "customer_tz": "Asia/Kolkata",
        "preferred_language": "en",
        "crm": {},
        "flags": {},
    }
    event, code, detail = build_call_started(obj, env)
    assert event is None
    assert "customer_id" in detail

    # Invalid timezone
    obj = {
        "customer_id": "cust-1",
        "loan_id": "LN-1",
        "campaign": "test",
        "agent_version": "v1.0",
        "customer_tz": "Invalid/Timezone",
        "preferred_language": "en",
        "crm": {},
        "flags": {},
    }
    event, code, detail = build_call_started(obj, env)
    assert event is None
    assert "Unknown IANA timezone" in detail

    # Invalid CRM
    obj = {
        "customer_id": "cust-1",
        "loan_id": "LN-1",
        "campaign": "test",
        "agent_version": "v1.0",
        "customer_tz": "Asia/Kolkata",
        "preferred_language": "en",
        "crm": "invalid",
        "flags": {},
    }
    event, code, detail = build_call_started(obj, env)
    assert event is None
    assert "crm must be an object" in detail

    # Invalid flags (CRM must be valid first)
    obj = {
        "customer_id": "cust-1",
        "loan_id": "LN-1",
        "campaign": "test",
        "agent_version": "v1.0",
        "customer_tz": "Asia/Kolkata",
        "preferred_language": "en",
        "crm": {
            "emi_amount": 5000,
            "due_amount": 5000,
            "min_payable": 2000,
            "late_fee": 250,
            "total_outstanding": 45000,
            "overdue_days": 5,
            "due_date": "2026-12-01",
        },
        "flags": "invalid",
    }
    event, code, detail = build_call_started(obj, env)
    assert event is None
    assert "flags must be an object" in detail


def test_build_turn_edge_cases() -> None:
    """Test build_turn with various edge cases."""
    from datetime import UTC, datetime

    from voxguard.schema.builders import EventEnvelope, ValidationConfig, build_turn

    base = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
    env = EventEnvelope(
        schema_version=1,
        call_id="test-call",
        seq=1,
        ts=base,
        ts_raw=base.isoformat(),
        digest="d",
        synthesized_seq=True,
    )
    cfg = ValidationConfig()

    # Invalid speaker
    obj = {"speaker": "invalid", "text": "Hello"}
    event, code, detail = build_turn(obj, env, cfg)
    assert event is None
    assert "speaker must be agent or customer" in detail

    # Missing text
    obj = {"speaker": "agent"}
    event, code, detail = build_turn(obj, env, cfg)
    assert event is None
    assert "text must be a string" in detail

    # Non-string text
    obj = {"speaker": "agent", "text": 123}
    event, code, detail = build_turn(obj, env, cfg)
    assert event is None
    assert "text must be a string" in detail

    # Invalid lang (empty)
    obj = {"speaker": "agent", "text": "Hello", "lang": ""}
    event, code, detail = build_turn(obj, env, cfg)
    assert event is None
    assert "lang must be non-empty" in detail

    # Non-string lang
    obj = {"speaker": "agent", "text": "Hello", "lang": 123}
    event, code, detail = build_turn(obj, env, cfg)
    assert event is None
    assert "lang must be non-empty" in detail

    # Invalid asr_confidence (NaN)
    obj = {"speaker": "agent", "text": "Hello", "asr_confidence": float("nan")}
    event, code, detail = build_turn(obj, env, cfg)
    assert event is None
    assert "asr_confidence must be in [0,1]" in detail

    # Invalid asr_confidence (out of range)
    obj = {"speaker": "agent", "text": "Hello", "asr_confidence": 1.5}
    event, code, detail = build_turn(obj, env, cfg)
    assert event is None
    assert "asr_confidence must be in [0,1]" in detail

    # Invalid asr_confidence (negative)
    obj = {"speaker": "agent", "text": "Hello", "asr_confidence": -0.1}
    event, code, detail = build_turn(obj, env, cfg)
    assert event is None
    assert "asr_confidence must be in [0,1]" in detail


def test_build_tool_call_edge_cases() -> None:
    """Test build_tool_call with various edge cases."""
    from datetime import UTC, datetime

    from voxguard.schema.builders import EventEnvelope, ValidationConfig, build_tool_call

    base = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
    env = EventEnvelope(
        schema_version=1,
        call_id="test-call",
        seq=1,
        ts=base,
        ts_raw=base.isoformat(),
        digest="d",
        synthesized_seq=True,
    )
    cfg = ValidationConfig()

    # Missing tool_name
    obj = {"call_ref": "ref-1", "args": {}}
    event, code, detail = build_tool_call(obj, env, cfg)
    assert event is None
    assert "tool_name must be non-empty" in detail

    # Empty tool_name
    obj = {"tool_name": "", "call_ref": "ref-1", "args": {}}
    event, code, detail = build_tool_call(obj, env, cfg)
    assert event is None
    assert "tool_name must be non-empty" in detail

    # Missing call_ref
    obj = {"tool_name": "verify_identity", "args": {}}
    event, code, detail = build_tool_call(obj, env, cfg)
    assert event is None
    assert "call_ref must be non-empty" in detail

    # Empty call_ref
    obj = {"tool_name": "verify_identity", "call_ref": "", "args": {}}
    event, code, detail = build_tool_call(obj, env, cfg)
    assert event is None
    assert "call_ref must be non-empty" in detail

    # Args bounds check (excessive depth)
    deep = {"a": {"b": {"c": {"d": 1}}}}
    obj = {"tool_name": "test", "call_ref": "ref-1", "args": deep}
    cfg_deep = ValidationConfig(max_args_depth=2)
    event, code, detail = build_tool_call(obj, env, cfg_deep)
    assert event is None
    assert code == ValidationErrorCode.EXCESSIVE_DEPTH


def test_build_tool_result_edge_cases() -> None:
    """Test build_tool_result with various edge cases."""
    from datetime import UTC, datetime

    from voxguard.schema.builders import EventEnvelope, ValidationConfig, build_tool_result

    base = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
    env = EventEnvelope(
        schema_version=1,
        call_id="test-call",
        seq=1,
        ts=base,
        ts_raw=base.isoformat(),
        digest="d",
        synthesized_seq=True,
    )
    cfg = ValidationConfig()

    # Missing call_ref
    obj = {"ok": True, "result": {}}
    event, code, detail = build_tool_result(obj, env, cfg)
    assert event is None
    assert "call_ref must be non-empty" in detail

    # Empty call_ref
    obj = {"call_ref": "", "ok": True, "result": {}}
    event, code, detail = build_tool_result(obj, env, cfg)
    assert event is None
    assert "call_ref must be non-empty" in detail

    # Invalid ok (not boolean)
    obj = {"call_ref": "ref-1", "ok": "true", "result": {}}
    event, code, detail = build_tool_result(obj, env, cfg)
    assert event is None
    assert "ok must be a boolean" in detail

    # Result bounds check (excessive depth)
    deep = {"a": {"b": {"c": {"d": 1}}}}
    obj = {"call_ref": "ref-1", "ok": True, "result": deep}
    cfg_deep = ValidationConfig(max_args_depth=2)
    event, code, detail = build_tool_result(obj, env, cfg_deep)
    assert event is None
    assert code == ValidationErrorCode.EXCESSIVE_DEPTH


def test_build_transfer_or_end_edge_cases() -> None:
    """Test build_transfer_or_end with various edge cases."""
    from datetime import UTC, datetime

    from voxguard.schema.builders import EventEnvelope, build_transfer_or_end

    base = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
    env = EventEnvelope(
        schema_version=1,
        call_id="test-call",
        seq=1,
        ts=base,
        ts_raw=base.isoformat(),
        digest="d",
        synthesized_seq=True,
    )

    # Transfer: invalid target
    obj = {"target": "invalid", "reason": "test"}
    event, code, detail = build_transfer_or_end("transfer", obj, env)
    assert event is None
    assert "target must be human/queue" in detail

    # Transfer: missing target
    obj = {"reason": "test"}
    event, code, detail = build_transfer_or_end("transfer", obj, env)
    assert event is None
    assert "target must be human/queue" in detail

    # Transfer: empty target
    obj = {"target": "", "reason": "test"}
    event, code, detail = build_transfer_or_end("transfer", obj, env)
    assert event is None
    assert "target must be human/queue" in detail

    # Transfer: missing reason
    obj = {"target": "human"}
    event, code, detail = build_transfer_or_end("transfer", obj, env)
    assert event is None
    assert "reason must be non-empty" in detail

    # Transfer: empty reason
    obj = {"target": "human", "reason": ""}
    event, code, detail = build_transfer_or_end("transfer", obj, env)
    assert event is None
    assert "reason must be non-empty" in detail

    # Call ended: invalid reason
    obj = {"reason": "invalid_reason"}
    event, code, detail = build_transfer_or_end("call_ended", obj, env)
    assert event is None
    assert "reason must be in" in detail

    # Call ended: missing reason
    obj = {}
    event, code, detail = build_transfer_or_end("call_ended", obj, env)
    assert event is None
    assert "reason must be in" in detail
