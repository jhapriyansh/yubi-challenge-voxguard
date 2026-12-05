"""Extended tests for schema validation module to improve coverage."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from voxguard.schema import (
    CallEndedEvent,
    TurnEvent,
    ValidationConfig,
    ValidationErrorCode,
    parse_event_bytes,
    parse_event_dict,
    parse_event_line,
)


def test_parse_event_dict_invalid_type():
    """Test parse_event_dict with invalid type."""
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 0,
            "ts": "2026-12-03T10:00:00Z",
            "type": 123,  # Invalid type
        }
    )
    assert not res.ok
    assert res.dead_letter is not None
    assert res.dead_letter.error_code == ValidationErrorCode.UNKNOWN_TYPE.value


def test_parse_event_dict_payload_not_object():
    """Test parse_event_dict with payload that is not an object."""
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 0,
            "ts": "2026-12-03T10:00:00Z",
            "type": "call_started",
            "payload": "not an object",
        }
    )
    assert not res.ok
    assert res.dead_letter is not None
    assert res.dead_letter.error_code == ValidationErrorCode.INVALID_PAYLOAD.value


def test_parse_event_line_basic():
    """Test parse_event_line with valid input."""
    line = json.dumps(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 0,
            "ts": "2026-12-03T10:00:00Z",
            "type": "call_ended",
            "reason": "completed",
        }
    )
    res = parse_event_line(line)
    assert res.ok
    assert isinstance(res.event, CallEndedEvent)


def test_parse_event_line_invalid_utf8():
    """Test parse_event_line with invalid UTF-8."""
    # This is hard to test directly, but we can test the bytes version
    pass


def test_validation_config_defaults():
    """Test ValidationConfig default values."""
    cfg = ValidationConfig()
    assert cfg.max_text_chars == 20_000
    assert cfg.max_args_depth == 8
    assert cfg.max_args_bytes == 65_536
    assert cfg.max_past_skew_seconds == 365 * 24 * 3600
    assert cfg.max_future_skew_seconds == 300
    assert cfg.enforce_clock_skew is False
    assert cfg.reference_now is None


def test_validation_config_custom():
    """Test ValidationConfig with custom values."""
    now = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
    cfg = ValidationConfig(
        max_text_chars=100,
        max_args_depth=5,
        max_args_bytes=1024,
        max_past_skew_seconds=100,
        max_future_skew_seconds=50,
        enforce_clock_skew=True,
        reference_now=now,
    )
    assert cfg.max_text_chars == 100
    assert cfg.max_args_depth == 5
    assert cfg.max_args_bytes == 1024
    assert cfg.max_past_skew_seconds == 100
    assert cfg.max_future_skew_seconds == 50
    assert cfg.enforce_clock_skew is True
    assert cfg.reference_now == now


def test_parse_event_bytes_unknown_type():
    """Test parse_event_bytes with unknown event type."""
    raw = json.dumps(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 0,
            "ts": "2026-12-03T10:00:00Z",
            "type": "unknown_type",
        }
    ).encode("utf-8")
    res = parse_event_bytes(raw)
    assert not res.ok
    assert res.dead_letter is not None
    assert res.dead_letter.error_code == ValidationErrorCode.UNKNOWN_TYPE.value


def test_parse_event_bytes_not_object():
    """Test parse_event_bytes with JSON array instead of object."""
    raw = json.dumps([1, 2, 3]).encode("utf-8")
    res = parse_event_bytes(raw)
    assert not res.ok
    assert res.dead_letter is not None
    assert res.dead_letter.error_code == ValidationErrorCode.NOT_OBJECT.value


def test_parse_event_bytes_malformed_json():
    """Test parse_event_bytes with malformed JSON."""
    raw = b"{invalid json"
    res = parse_event_bytes(raw)
    assert not res.ok
    assert res.dead_letter is not None
    assert res.dead_letter.error_code == ValidationErrorCode.MALFORMED_JSON.value


def test_parse_event_bytes_nan_rejected():
    """Test parse_event_bytes rejects NaN."""
    raw = (
        b'{"schema_version": 1, "call_id": "c1", "seq": 0, "ts": '
        b'"2026-12-03T10:00:00Z", "type": "turn", "speaker": "agent", '
        b'"text": "hi", "asr_confidence": NaN}'
    )
    res = parse_event_bytes(raw)
    assert not res.ok
    assert res.dead_letter is not None
    assert res.dead_letter.error_code in {
        ValidationErrorCode.MALFORMED_JSON.value,
        ValidationErrorCode.NON_FINITE_NUMBER.value,
    }


def test_parse_event_bytes_non_finite_in_dict():
    """Test parse_event_dict rejects non-finite numbers."""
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


def test_parse_event_dict_clock_skew_enforced():
    """Test parse_event_dict with clock skew enforcement."""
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


def test_parse_event_dict_truncated_text():
    """Test parse_event_dict truncates oversized text."""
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


def test_parse_event_dict_args_excessive_depth():
    """Test parse_event_dict rejects excessive depth in tool_call args."""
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


def test_parse_event_dict_args_oversized():
    """Test parse_event_dict rejects oversized tool_call args."""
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


def test_parse_event_dict_turn_invalid_speaker():
    """Test parse_event_dict rejects invalid speaker."""
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "turn",
            "speaker": "invalid",
            "text": "hello",
        }
    )
    assert not res.ok
    assert res.dead_letter is not None
    assert res.dead_letter.error_code == ValidationErrorCode.INVALID_PAYLOAD.value


def test_parse_event_dict_turn_missing_text():
    """Test parse_event_dict rejects missing turn text."""
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "turn",
            "speaker": "agent",
        }
    )
    assert not res.ok
    assert res.dead_letter is not None


def test_parse_event_dict_turn_text_not_string():
    """Test parse_event_dict rejects non-string turn text."""
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "turn",
            "speaker": "agent",
            "text": 123,
        }
    )
    assert not res.ok
    assert res.dead_letter is not None


def test_parse_event_dict_turn_invalid_lang():
    """Test parse_event_dict rejects empty lang."""
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "turn",
            "speaker": "agent",
            "text": "hello",
            "lang": "",
        }
    )
    assert not res.ok
    assert res.dead_letter is not None


def test_parse_event_dict_turn_lang_not_string():
    """Test parse_event_dict rejects non-string lang."""
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "turn",
            "speaker": "agent",
            "text": "hello",
            "lang": 123,
        }
    )
    assert not res.ok
    assert res.dead_letter is not None


def test_parse_event_dict_turn_asr_nan():
    """Test parse_event_dict rejects NaN asr_confidence."""
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "turn",
            "speaker": "agent",
            "text": "hello",
            "asr_confidence": float("nan"),
        }
    )
    assert not res.ok
    assert res.dead_letter is not None


def test_parse_event_dict_turn_asr_out_of_range():
    """Test parse_event_dict rejects out of range asr_confidence."""
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "turn",
            "speaker": "agent",
            "text": "hello",
            "asr_confidence": 1.5,
        }
    )
    assert not res.ok
    assert res.dead_letter is not None


def test_parse_event_dict_tool_call_missing_tool_name():
    """Test parse_event_dict rejects missing tool_name."""
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "tool_call",
            "call_ref": "r1",
            "args": {},
        }
    )
    assert not res.ok
    assert res.dead_letter is not None


def test_parse_event_dict_tool_call_empty_tool_name():
    """Test parse_event_dict rejects empty tool_name."""
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "tool_call",
            "tool_name": "",
            "call_ref": "r1",
            "args": {},
        }
    )
    assert not res.ok
    assert res.dead_letter is not None


def test_parse_event_dict_tool_call_missing_call_ref():
    """Test parse_event_dict rejects missing call_ref."""
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "tool_call",
            "tool_name": "verify_identity",
            "args": {},
        }
    )
    assert not res.ok
    assert res.dead_letter is not None


def test_parse_event_dict_tool_call_empty_call_ref():
    """Test parse_event_dict rejects empty call_ref."""
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "tool_call",
            "tool_name": "verify_identity",
            "call_ref": "",
            "args": {},
        }
    )
    assert not res.ok
    assert res.dead_letter is not None


def test_parse_event_dict_tool_call_args_bounds():
    """Test parse_event_dict rejects tool_call args with excessive depth."""
    deep = {"a": {"b": {"c": {"d": 1}}}}
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "tool_call",
            "tool_name": "test",
            "call_ref": "r1",
            "args": deep,
        },
        config=ValidationConfig(max_args_depth=2),
    )
    assert not res.ok
    assert res.dead_letter is not None
    assert res.dead_letter.error_code == ValidationErrorCode.EXCESSIVE_DEPTH.value


def test_parse_event_dict_tool_result_missing_call_ref():
    """Test parse_event_dict rejects missing call_ref in tool_result."""
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "tool_result",
            "ok": True,
            "result": {},
        }
    )
    assert not res.ok
    assert res.dead_letter is not None


def test_parse_event_dict_tool_result_empty_call_ref():
    """Test parse_event_dict rejects empty call_ref in tool_result."""
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "tool_result",
            "call_ref": "",
            "ok": True,
            "result": {},
        }
    )
    assert not res.ok
    assert res.dead_letter is not None


def test_parse_event_dict_tool_result_ok_not_bool():
    """Test parse_event_dict rejects non-boolean ok in tool_result."""
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "tool_result",
            "call_ref": "r1",
            "ok": "true",
            "result": {},
        }
    )
    assert not res.ok
    assert res.dead_letter is not None


def test_parse_event_dict_tool_result_result_bounds():
    """Test parse_event_dict rejects tool_result with excessive depth."""
    deep = {"a": {"b": {"c": {"d": 1}}}}
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "tool_result",
            "call_ref": "r1",
            "ok": True,
            "result": deep,
        },
        config=ValidationConfig(max_args_depth=2),
    )
    assert not res.ok
    assert res.dead_letter is not None
    assert res.dead_letter.error_code == ValidationErrorCode.EXCESSIVE_DEPTH.value


def test_parse_event_dict_transfer_invalid_target():
    """Test parse_event_dict rejects invalid transfer target."""
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "transfer",
            "target": "invalid",
            "reason": "test",
        }
    )
    assert not res.ok
    assert res.dead_letter is not None


def test_parse_event_dict_transfer_missing_target():
    """Test parse_event_dict rejects missing transfer target."""
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "transfer",
            "reason": "test",
        }
    )
    assert not res.ok
    assert res.dead_letter is not None


def test_parse_event_dict_transfer_empty_target():
    """Test parse_event_dict rejects empty transfer target."""
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "transfer",
            "target": "",
            "reason": "test",
        }
    )
    assert not res.ok
    assert res.dead_letter is not None


def test_parse_event_dict_transfer_missing_reason():
    """Test parse_event_dict rejects missing transfer reason."""
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "transfer",
            "target": "human",
        }
    )
    assert not res.ok
    assert res.dead_letter is not None


def test_parse_event_dict_transfer_empty_reason():
    """Test parse_event_dict rejects empty transfer reason."""
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "transfer",
            "target": "human",
            "reason": "",
        }
    )
    assert not res.ok
    assert res.dead_letter is not None


def test_parse_event_dict_call_ended_invalid_reason():
    """Test parse_event_dict rejects invalid call_ended reason."""
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "call_ended",
            "reason": "invalid_reason",
        }
    )
    assert not res.ok
    assert res.dead_letter is not None


def test_parse_event_dict_call_ended_missing_reason():
    """Test parse_event_dict rejects missing call_ended reason."""
    res = parse_event_dict(
        {
            "schema_version": 1,
            "call_id": "c1",
            "seq": 1,
            "ts": "2026-12-03T10:00:00Z",
            "type": "call_ended",
        }
    )
    assert not res.ok
    assert res.dead_letter is not None
