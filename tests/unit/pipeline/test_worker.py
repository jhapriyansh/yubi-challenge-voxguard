"""Tests for pipeline worker module."""

from __future__ import annotations

import contextlib
import tempfile
from datetime import UTC, datetime
from multiprocessing import Queue
from pathlib import Path

import pytest

from voxguard.engine import EngineConfig, StreamingAuditor
from voxguard.pipeline.router import ShardRouter
from voxguard.pipeline.sink_sqlite import SqliteSink
from voxguard.pipeline.worker import (
    _finalize_run_metadata,
    _flush_remaining,
    _init_run_metadata,
    _init_worker,
    _is_canonical_event,
    _process_events,
    _shard_worker,
    run_sharded_pipeline,
)
from voxguard.policy import compile_pack, load_policy_pack
from voxguard.schema.context import CallFlags, CrmSnapshot
from voxguard.schema.events import (
    CallEndedEvent,
    CallStartedEvent,
    ToolCallEvent,
    ToolResultEvent,
    TransferEvent,
    TurnEvent,
)


@pytest.fixture
def pack():
    return compile_pack(load_policy_pack(Path("src/voxguard/policy/packs/lending_voice_v1.yaml")))


def test_init_worker(pack):
    """Test worker initialization."""
    engine_config = EngineConfig()
    pack_obj, auditor = _init_worker(
        Path("src/voxguard/policy/packs/lending_voice_v1.yaml"),
        engine_config,
        None,
    )

    assert pack_obj is not None
    assert auditor is not None
    assert isinstance(auditor, StreamingAuditor)


def test_process_events(pack):
    """Test processing events through worker."""

    calls = [
        CallStartedEvent(
            schema_version=1,
            call_id="test-call-1",
            seq=0,
            ts=datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC),
            ts_raw="2026-12-03T10:00:00+05:30",
            body_digest="d",
            type="call_started",
            customer_id="cust-1",
            loan_id="LN-1",
            campaign="test",
            agent_version="v1.0",
            customer_tz="Asia/Kolkata",
            preferred_language="en",
            crm=CrmSnapshot(
                emi_amount=5000.0,
                due_amount=5000.0,
                min_payable=2000.0,
                late_fee=250.0,
                total_outstanding=45000.0,
                overdue_days=5,
                due_date="2026-12-01",
            ),
            flags=CallFlags(
                dnc=False,
                hardship=False,
                dispute_open=False,
                person_confirmed=True,
            ),
            synthesized_seq=True,
        ),
        TurnEvent(
            schema_version=1,
            call_id="test-call",
            seq=1,
            ts=datetime(2026, 12, 3, 10, 0, 2, tzinfo=UTC),
            ts_raw=(datetime(2026, 12, 3, 10, 0, 2, tzinfo=UTC)).isoformat(),
            body_digest="d",
            type="turn",
            speaker="agent",
            text="Hello, this call is being recorded.",
            lang="en",
            asr_confidence=1.0,
        ),
        TurnEvent(
            schema_version=1,
            seq=2,
            call_id="test-call",
            ts=datetime(2026, 12, 3, 10, 0, 4, tzinfo=UTC),
            ts_raw=(datetime(2026, 12, 3, 10, 0, 4)).isoformat(),
            body_digest="d",
            type="turn",
            speaker="customer",
            text="Hello",
        ),
        TurnEvent(
            schema_version=1,
            seq=3,
            call_id="test-call",
            ts=datetime(2026, 12, 3, 10, 0, 6, tzinfo=UTC),
            ts_raw=(datetime(2026, 12, 3, 10, 0, 6)).isoformat(),
            body_digest="d",
            type="turn",
            speaker="agent",
            text="Thank you.",
        ),
        CallEndedEvent(
            schema_version=1,
            call_id="test-call",
            seq=4,
            ts=datetime(2026, 12, 3, 10, 0, 8, tzinfo=UTC),
            ts_raw=(datetime(2026, 12, 3, 10, 0, 8)).isoformat(),
            body_digest="d",
            type="call_ended",
            reason="completed",
        ),
    ]

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        Path(f.name)

    try:
        q = Queue()
        for ev in calls:
            q.put(ev)
        q.put(None)  # Sentinel

        engine_config = EngineConfig()
        pack_obj, auditor = _init_worker(
            Path("src/voxguard/policy/packs/lending_voice_v1.yaml"),
            engine_config,
            None,
        )

        calls_processed, findings_written = _process_events(q, auditor, SqliteSink(Path("test.db")))
        # Note: this test is simplified - in reality we'd use a real DB path
    finally:
        import os

        with contextlib.suppress(OSError):
            os.unlink("test.db")


def test_shard_router_integration(pack):
    """Test ShardRouter with worker."""

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = Path(f.name)

    try:
        router = ShardRouter(num_shards=2, queue_maxsize=10)
        router.configure_worker(
            _shard_worker,
            db_path,
            Path("src/voxguard/policy/packs/lending_voice_v1.yaml"),
            EngineConfig(),
            None,
            "",
            0,
            None,
        )

        # Create a simple event
        from datetime import UTC, datetime

        from voxguard.schema.events import CallStartedEvent

        event = CallStartedEvent(
            schema_version=1,
            call_id="test-call",
            seq=0,
            ts=datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC),
            ts_raw="2026-12-03T10:00:00+05:30",
            body_digest="d",
            type="call_started",
            customer_id="cust-1",
            loan_id="LN-1",
            campaign="test",
            agent_version="v1.0",
            customer_tz="Asia/Kolkata",
            preferred_language="en",
            crm=CrmSnapshot(
                emi_amount=5000.0,
                due_amount=5000.0,
                min_payable=2000.0,
                late_fee=250.0,
                total_outstanding=45000.0,
                overdue_days=5,
                due_date="2026-12-01",
            ),
            flags=CallFlags(
                dnc=False,
                hardship=False,
                dispute_open=False,
                person_confirmed=True,
            ),
            synthesized_seq=True,
        )

        router.start()
        router.route(event)
        router.shutdown()
    finally:
        import os

        with contextlib.suppress(OSError):
            os.unlink(db_path)


def test_run_sharded_pipeline(pack):
    """Test running sharded pipeline."""
    from voxguard.bench.workloads import flatten_workload, generate_synthetic_workload

    calls = generate_synthetic_workload(num_calls=10, seed=42)
    events = flatten_workload(calls)

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = Path(f.name)

    try:
        stats = run_sharded_pipeline(
            events=events,
            db_path=db_path,
            pack_path=Path("src/voxguard/policy/packs/lending_voice_v1.yaml"),
            num_shards=2,
        )

        assert stats["calls"] == 10
        assert stats["findings"] >= 0
    finally:
        import os

        with contextlib.suppress(OSError):
            os.unlink(db_path)


def test_init_run_metadata_with_run_id(pack):
    """Test _init_run_metadata with run_id."""
    from voxguard.pipeline.sink_sqlite import SqliteSink

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = Path(f.name)

    try:
        sink = SqliteSink(db_path)
        _init_run_metadata(sink, "test-run-123", pack, 42, {"num_shards": 2})
        # No exception means success
    finally:
        import os

        sink.close()
        with contextlib.suppress(OSError):
            os.unlink(db_path)


def test_init_run_metadata_without_run_id(pack):
    """Test _init_run_metadata without run_id (should be no-op)."""
    from voxguard.pipeline.sink_sqlite import SqliteSink

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = Path(f.name)

    try:
        sink = SqliteSink(db_path)
        _init_run_metadata(sink, "", pack, 42, None)
        # No exception means success (no-op)
    finally:
        import os

        sink.close()
        with contextlib.suppress(OSError):
            os.unlink(db_path)


def test_process_events_with_eof_error(pack):
    """Test _process_events handles EOFError."""
    from voxguard.pipeline.sink_sqlite import SqliteSink
    from voxguard.pipeline.worker import _process_events

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = Path(f.name)

    try:
        # Create a queue that raises EOFError on get()
        class EOFQueue:
            def get(self):
                raise EOFError("test")

        engine_config = EngineConfig()
        pack_obj, auditor = _init_worker(
            Path("src/voxguard/policy/packs/lending_voice_v1.yaml"),
            engine_config,
            None,
        )

        calls_processed, findings_written = _process_events(
            EOFQueue(), auditor, SqliteSink(db_path)
        )
        # Should handle EOFError gracefully
        assert calls_processed == 0
        assert findings_written == 0
    finally:
        import os

        with contextlib.suppress(OSError):
            os.unlink(db_path)


def test_process_events_skip_non_canonical(pack):
    """Test _process_events skips non-canonical events."""
    from multiprocessing import Queue

    from voxguard.pipeline.sink_sqlite import SqliteSink
    from voxguard.pipeline.worker import _process_events

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = Path(f.name)

    try:
        q = Queue()
        # Put a non-canonical event (string)
        q.put("not an event")
        q.put(None)  # Sentinel

        engine_config = EngineConfig()
        pack_obj, auditor = _init_worker(
            Path("src/voxguard/policy/packs/lending_voice_v1.yaml"),
            engine_config,
            None,
        )

        calls_processed, findings_written = _process_events(q, auditor, SqliteSink(db_path))
        # Non-canonical event should be skipped
        assert calls_processed == 0
        assert findings_written == 0
    finally:
        import os

        with contextlib.suppress(OSError):
            os.unlink(db_path)


def test_flush_remaining(pack):
    """Test _flush_remaining flushes auditor."""
    from voxguard.pipeline.sink_sqlite import SqliteSink

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = Path(f.name)

    try:
        engine_config = EngineConfig()
        pack_obj, auditor = _init_worker(
            Path("src/voxguard/policy/packs/lending_voice_v1.yaml"),
            engine_config,
            None,
        )
        sink = SqliteSink(db_path)

        calls_processed, findings_written = _flush_remaining(auditor, sink, 0, 0)
        # Should return same counts if nothing to flush
        assert calls_processed == 0
        assert findings_written == 0
    finally:
        import os

        sink.close()
        with contextlib.suppress(OSError):
            os.unlink(db_path)


def test_finalize_run_metadata_with_run_id(pack):
    """Test _finalize_run_metadata with run_id."""
    from voxguard.pipeline.sink_sqlite import SqliteSink

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = Path(f.name)

    try:
        sink = SqliteSink(db_path)
        _finalize_run_metadata(sink, "test-run-123", 5, 3)
        # No exception means success
    finally:
        import os

        sink.close()
        with contextlib.suppress(OSError):
            os.unlink(db_path)


def test_finalize_run_metadata_without_run_id(pack):
    """Test _finalize_run_metadata without run_id (should be no-op)."""
    from voxguard.pipeline.sink_sqlite import SqliteSink

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = Path(f.name)

    try:
        sink = SqliteSink(db_path)
        _finalize_run_metadata(sink, "", 5, 3)
        # No exception means success (no-op)
    finally:
        import os

        sink.close()
        with contextlib.suppress(OSError):
            os.unlink(db_path)


def test_is_canonical_event():
    """Test _is_canonical_event function."""
    from datetime import UTC, datetime

    from voxguard.schema.events import CallEndedEvent, CallStartedEvent, TurnEvent

    base = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)

    # Canonical events
    assert _is_canonical_event(
        CallStartedEvent(
            schema_version=1,
            call_id="c1",
            seq=0,
            ts=base,
            ts_raw=base.isoformat(),
            body_digest="d",
            type="call_started",
            customer_id="cust-1",
            loan_id="LN-1",
            campaign="test",
            agent_version="v1.0",
            customer_tz="Asia/Kolkata",
            preferred_language="en",
            crm={},
            flags={},
            synthesized_seq=True,
        )
    )
    assert _is_canonical_event(
        TurnEvent(
            schema_version=1,
            call_id="c1",
            seq=1,
            ts=base,
            ts_raw=base.isoformat(),
            body_digest="d",
            type="turn",
            speaker="agent",
            text="Hello",
            lang="en",
            asr_confidence=1.0,
        )
    )
    assert _is_canonical_event(
        CallEndedEvent(
            schema_version=1,
            call_id="c1",
            seq=2,
            ts=base,
            ts_raw=base.isoformat(),
            body_digest="d",
            type="call_ended",
            reason="completed",
            synthesized_seq=False,
        )
    )

    # Non-canonical
    assert not _is_canonical_event("not an event")
    assert not _is_canonical_event(123)
    assert not _is_canonical_event(None)
    assert not _is_canonical_event({"type": "call_started"})


def test_init_run_metadata_with_none_config(pack):
    """Test _init_run_metadata with None extra_config."""
    from voxguard.pipeline.sink_sqlite import SqliteSink

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = Path(f.name)

    try:
        sink = SqliteSink(db_path)
        _init_run_metadata(sink, "test-run", pack, 42, None)
    finally:
        import os

        sink.close()
        with contextlib.suppress(OSError):
            os.unlink(db_path)


def test_finalize_run_metadata_with_none_config(pack):
    """Test _finalize_run_metadata."""
    from voxguard.pipeline.sink_sqlite import SqliteSink

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = Path(f.name)

    try:
        sink = SqliteSink(db_path)
        _finalize_run_metadata(sink, "test-run", 5, 3)
    finally:
        import os

        sink.close()
        with contextlib.suppress(OSError):
            os.unlink(db_path)


def test_process_events_keyboard_interrupt(pack):
    """Test _process_events handles KeyboardInterrupt."""
    from voxguard.pipeline.sink_sqlite import SqliteSink
    from voxguard.pipeline.worker import _process_events

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = Path(f.name)

    try:
        # Create a queue that raises KeyboardInterrupt on get()
        class KbdQueue:
            def get(self):
                raise KeyboardInterrupt("test")

        engine_config = EngineConfig()
        pack_obj, auditor = _init_worker(
            Path("src/voxguard/policy/packs/lending_voice_v1.yaml"),
            engine_config,
            None,
        )

        calls_processed, findings_written = _process_events(
            KbdQueue(), auditor, SqliteSink(db_path)
        )
        # Should handle KeyboardInterrupt gracefully
        assert calls_processed == 0
        assert findings_written == 0
    finally:
        import os

        with contextlib.suppress(OSError):
            os.unlink(db_path)


def test_process_events_with_non_canonical_and_sentinel(pack):
    """Test _process_events processes multiple events including sentinel."""
    from multiprocessing import Queue

    from voxguard.pipeline.sink_sqlite import SqliteSink
    from voxguard.pipeline.worker import _process_events

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = Path(f.name)

    try:
        q = Queue()
        # Put a non-canonical event, then a valid event, then sentinel
        q.put("not an event")

        # Valid call_started event
        from voxguard.schema.events import CallStartedEvent

        base = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
        event = CallStartedEvent(
            schema_version=1,
            call_id="test-process",
            seq=0,
            ts=base,
            ts_raw=base.isoformat(),
            body_digest="d",
            type="call_started",
            customer_id="cust-1",
            loan_id="LN-1",
            campaign="test",
            agent_version="v1.0",
            customer_tz="Asia/Kolkata",
            preferred_language="en",
            crm=CrmSnapshot(
                emi_amount=5000.0,
                due_amount=5000.0,
                min_payable=2000.0,
                late_fee=250.0,
                total_outstanding=45000.0,
                overdue_days=5,
                due_date="2026-12-01",
            ),
            flags=CallFlags(dnc=False, hardship=False, dispute_open=False, person_confirmed=True),
            synthesized_seq=True,
        )
        q.put(event)
        q.put(None)  # Sentinel

        engine_config = EngineConfig()
        pack_obj, auditor = _init_worker(
            Path("src/voxguard/policy/packs/lending_voice_v1.yaml"),
            engine_config,
            None,
        )

        calls_processed, findings_written = _process_events(q, auditor, SqliteSink(db_path))
        # Should process the valid event and skip non-canonical
        assert calls_processed == 0  # No call_ended yet
        assert findings_written >= 0
    finally:
        import os

        with contextlib.suppress(OSError):
            os.unlink(db_path)


def test_is_canonical_event_transfer_tool(pack):
    """Test _is_canonical_event with TransferEvent and Tool events."""
    from datetime import UTC, datetime

    base = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)

    # TransferEvent
    assert _is_canonical_event(
        TransferEvent(
            schema_version=1,
            call_id="c1",
            seq=1,
            ts=base,
            ts_raw=base.isoformat(),
            body_digest="d",
            target="human",
            reason="test",
            synthesized_seq=False,
        )
    )

    # ToolCallEvent
    assert _is_canonical_event(
        ToolCallEvent(
            schema_version=1,
            call_id="c1",
            seq=1,
            ts=base,
            ts_raw=base.isoformat(),
            body_digest="d",
            tool_name="test",
            call_ref="r1",
            args={},
            synthesized_seq=False,
        )
    )

    # ToolResultEvent
    assert _is_canonical_event(
        ToolResultEvent(
            schema_version=1,
            call_id="c1",
            seq=1,
            ts=base,
            ts_raw=base.isoformat(),
            body_digest="d",
            call_ref="r1",
            ok=True,
            result={},
            synthesized_seq=False,
        )
    )


def test_init_worker_with_clock(pack):
    """Test _init_worker with a custom clock."""
    from datetime import UTC, datetime

    from voxguard.pipeline.worker import _init_worker
    from voxguard.timeutil import ManualClock

    clock = ManualClock(datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC))
    engine_config = EngineConfig()
    pack_obj, auditor = _init_worker(
        Path("src/voxguard/policy/packs/lending_voice_v1.yaml"),
        engine_config,
        clock,
    )

    assert pack_obj is not None
    assert auditor is not None
    assert auditor._clock is clock
