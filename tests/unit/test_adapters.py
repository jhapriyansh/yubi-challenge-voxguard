"""Unit tests for input format autodetection and schema adapters."""

from __future__ import annotations

from pathlib import Path

import pytest

from voxguard.schema import (
    CallEndedEvent,
    CallStartedEvent,
    ToolCallEvent,
    ToolResultEvent,
    TurnEvent,
)
from voxguard.schema.adapters import InputFormat, adapt_file, adapt_text, detect_format

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "adapters"


@pytest.mark.quick
def test_canonical_jsonl_fixture_autodetects_without_synthesized_seq() -> None:
    out = adapt_file(FIXTURES_DIR / "canonical.jsonl")
    assert out.detected_format == InputFormat.CANONICAL_JSONL
    assert not out.dead_letters
    assert len(out.events) == 3
    assert isinstance(out.events[0], CallStartedEvent)
    assert isinstance(out.events[1], TurnEvent)
    assert isinstance(out.events[2], CallEndedEvent)
    assert all(not ev.synthesized_seq for ev in out.events)


@pytest.mark.quick
def test_transcript_fixture_autodetects_and_synthesizes_seq() -> None:
    out = adapt_file(FIXTURES_DIR / "transcript.json")
    assert out.detected_format == InputFormat.TRANSCRIPT
    assert not out.dead_letters
    assert len(out.events) == 4
    assert [ev.seq for ev in out.events] == [0, 1, 2, 3]
    assert all(ev.synthesized_seq for ev in out.events)
    assert isinstance(out.events[0], CallStartedEvent)
    assert out.events[0].crm.emi_amount == 4200.0


@pytest.mark.quick
def test_openai_chat_fixture_maps_tool_calls_and_results() -> None:
    out = adapt_file(FIXTURES_DIR / "openai_chat.json")
    assert out.detected_format == InputFormat.OPENAI_CHAT
    assert not out.dead_letters
    tool_calls = [ev for ev in out.events if isinstance(ev, ToolCallEvent)]
    tool_results = [ev for ev in out.events if isinstance(ev, ToolResultEvent)]
    assert len(tool_calls) == 1
    assert tool_calls[0].tool_name == "verify_identity"
    assert tool_calls[0].args["factor"] == "dob"
    assert len(tool_results) == 1
    assert tool_results[0].call_ref == "call_abc1"
    assert tool_results[0].result["verified"] is True


@pytest.mark.quick
def test_ultravox_fixture_handles_case_insensitive_roles() -> None:
    out = adapt_file(FIXTURES_DIR / "ultravox.json")
    assert out.detected_format == InputFormat.ULTRAVOX
    assert not out.dead_letters
    assert [ev.seq for ev in out.events] == [0, 1, 2, 3, 4, 5]
    turns = [ev for ev in out.events if isinstance(ev, TurnEvent)]
    assert [t.speaker for t in turns] == ["agent", "customer"]
    assert any(
        isinstance(ev, ToolCallEvent) and ev.tool_name == "verify_identity" for ev in out.events
    )
    assert any(isinstance(ev, ToolResultEvent) and ev.ok for ev in out.events)


@pytest.mark.quick
def test_adapt_text_handles_malformed_lines_safely() -> None:
    assert detect_format("") == InputFormat.CANONICAL_JSONL
    out = adapt_text("{bad json\n", fmt=InputFormat.TRANSCRIPT)
    assert not out.events
    assert len(out.dead_letters) == 1


def test_coerce_ts_edge_cases() -> None:
    """Test coerce_ts with various edge cases."""
    from datetime import UTC, datetime

    from voxguard.schema.adapters.common import coerce_ts

    base_ts = datetime(2026, 1, 1, 9, 0, 0, tzinfo=UTC)

    # Valid RFC 3339 string
    assert coerce_ts("2026-01-01T09:00:00.000+00:00", 0, base_ts) == "2026-01-01T09:00:00.000+00:00"
    assert coerce_ts("2026-01-01T09:00:00Z", 0, base_ts) == "2026-01-01T09:00:00Z"

    # Empty string -> synthesize
    assert coerce_ts("", 0, base_ts) == "2026-01-01T09:00:00.000+00:00"
    assert coerce_ts("   ", 0, base_ts) == "2026-01-01T09:00:00.000+00:00"

    # None -> synthesize
    assert coerce_ts(None, 0, base_ts) == "2026-01-01T09:00:00.000+00:00"

    # Non-string -> synthesize
    assert coerce_ts(123, 0, base_ts) == "2026-01-01T09:00:00.000+00:00"

    # Sequence stepping
    assert coerce_ts("", 1, base_ts) == "2026-01-01T09:00:01.000+00:00"
    assert coerce_ts("", 5, base_ts) == "2026-01-01T09:00:05.000+00:00"


def test_parse_base_ts_edge_cases() -> None:
    """Test parse_base_ts with various edge cases."""
    from voxguard.schema.adapters.common import parse_base_ts

    # Valid ISO format
    metadata = {"start_ts": "2026-01-01T09:00:00.000+00:00"}
    result = parse_base_ts(metadata)
    assert result.isoformat() == "2026-01-01T09:00:00+00:00"

    # Z suffix
    metadata = {"ts": "2026-01-01T09:00:00Z"}
    result = parse_base_ts(metadata)
    assert result.isoformat() == "2026-01-01T09:00:00+00:00"

    # Invalid format -> fallback
    metadata = {"start_ts": "not a date"}
    result = parse_base_ts(metadata)
    assert result.isoformat() == "2026-01-01T09:00:00+00:00"

    # Missing -> fallback
    metadata = {}
    result = parse_base_ts(metadata)
    assert result.isoformat() == "2026-01-01T09:00:00+00:00"

    # Empty string -> fallback
    metadata = {"start_ts": ""}
    result = parse_base_ts(metadata)
    assert result.isoformat() == "2026-01-01T09:00:00+00:00"


def test_coerce_object_edge_cases() -> None:
    """Test coerce_object with various edge cases."""
    from voxguard.schema.adapters.common import coerce_object

    # Dict input
    assert coerce_object({"a": 1}) == {"a": 1}

    # Valid JSON string
    assert coerce_object('{"b": 2}') == {"b": 2}

    # Invalid JSON string -> raw_text
    result = coerce_object("{invalid json")
    assert result == {"raw_text": "{invalid json"}

    # JSON string that's not a dict
    assert coerce_object('"just a string"') == {"value": "just a string"}
    assert coerce_object("42") == {"value": 42}
    assert coerce_object("true") == {"value": True}
    assert coerce_object("[1, 2, 3]") == {"value": [1, 2, 3]}

    # None input
    assert coerce_object(None) == {}

    # Other types
    assert coerce_object(123) == {"value": 123}
    assert coerce_object(True) == {"value": True}


def test_build_call_started_dict_defaults() -> None:
    """Test build_call_started_dict with minimal metadata."""

    from voxguard.schema.adapters.common import build_call_started_dict, parse_base_ts

    base_ts = parse_base_ts({})
    ts_raw = base_ts.isoformat(timespec="milliseconds")

    # Minimal metadata
    result = build_call_started_dict("test-call", {}, ts_raw)
    assert result["schema_version"] == 1
    assert result["call_id"] == "test-call"
    assert result["seq"] == 0
    assert result["type"] == "call_started"
    assert result["customer_id"] == "cust-test-call"
    assert result["loan_id"] == "loan-test-call"
    assert result["campaign"] == "imported_transcript"
    assert result["agent_version"] == "external"
    assert result["customer_tz"] == "Asia/Kolkata"
    assert result["preferred_language"] == "en-IN"
    assert result["crm"]["emi_amount"] == 0.0
    assert result["flags"]["person_confirmed"] is True


def test_build_call_ended_dict() -> None:
    """Test build_call_ended_dict."""
    from datetime import UTC, datetime

    from voxguard.schema.adapters.common import build_call_ended_dict

    base_ts = datetime(2026, 1, 1, 9, 0, 0, tzinfo=UTC)
    ts_raw = base_ts.isoformat(timespec="milliseconds")

    result = build_call_ended_dict("test-call", 5, ts_raw, "transfer")
    assert result["schema_version"] == 1
    assert result["call_id"] == "test-call"
    assert result["seq"] == 5
    assert result["type"] == "call_ended"
    assert result["reason"] == "transfer"


def test_ensure_utc_iso() -> None:
    """Test ensure_utc_iso."""
    from datetime import UTC, datetime

    from voxguard.schema.adapters.common import ensure_utc_iso

    dt = datetime(2026, 1, 1, 9, 0, 0, tzinfo=UTC)
    result = ensure_utc_iso(dt)
    assert result == "2026-01-01T09:00:00.000+00:00"

    # Non-UTC timezone
    from datetime import timedelta, timezone

    dt_pst = datetime(2026, 1, 1, 1, 0, 0, tzinfo=timezone(timedelta(hours=-8)))
    result = ensure_utc_iso(dt_pst)
    assert result == "2026-01-01T09:00:00.000+00:00"
