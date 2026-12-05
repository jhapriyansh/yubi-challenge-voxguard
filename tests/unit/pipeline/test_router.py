"""Tests for pipeline router module."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from voxguard.pipeline.router import ShardRouter, compute_shard_key
from voxguard.schema.events import CallStartedEvent


def test_compute_shard_key_deterministic():
    """Shard key should be deterministic for same customer_id."""
    key1 = compute_shard_key("cust-123", 4)
    key2 = compute_shard_key("cust-123", 4)
    assert key1 == key2


def test_compute_shard_key_different_customers():
    """Different customers should get different shard keys (usually)."""
    keys = {compute_shard_key(f"cust-{i}", 8) for i in range(100)}
    # With 8 shards and 100 customers, we should see multiple shards
    assert len(keys) > 1


def test_compute_shard_key_range():
    """Shard key should be in valid range."""
    for i in range(100):
        key = compute_shard_key(f"cust-{i}", 4)
        assert 0 <= key < 4


def test_shard_router_init():
    """Test ShardRouter initialization."""
    router = ShardRouter(num_shards=4, queue_maxsize=100)
    assert router.num_shards == 4
    assert len(router.queues) == 4


def test_shard_router_invalid_shards():
    """ShardRouter should reject invalid shard count."""
    with pytest.raises(ValueError):
        ShardRouter(num_shards=0)
    with pytest.raises(ValueError):
        ShardRouter(num_shards=-1)


def test_shard_router_configure_worker():
    """Test configuring worker function."""
    router = ShardRouter(num_shards=2)

    def dummy_worker(*args, **kwargs):
        pass

    router.configure_worker(dummy_worker, "arg1", kwarg1="value")
    assert router._worker_fn is not None


def test_shard_router_start_without_worker():
    """Starting router without worker should raise error."""
    router = ShardRouter(num_shards=2)
    with pytest.raises(RuntimeError):
        router.start()


def test_compute_shard_key_consistency():
    """Shard key should be consistent across calls."""
    customer_id = "test-customer-12345"
    num_shards = 8

    keys = [compute_shard_key(customer_id, num_shards) for _ in range(100)]
    assert all(k == keys[0] for k in keys)


def _dummy_worker(*args, **kwargs):
    pass


def test_shard_router_route_event():
    """Test routing a single event."""
    router = ShardRouter(num_shards=4, queue_maxsize=10)

    router.configure_worker(_dummy_worker)

    with router:
        event = CallStartedEvent(
            schema_version=1,
            call_id="test-call",
            seq=0,
            ts=datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC),
            ts_raw="2026-12-03T10:00:00+05:30",
            body_digest="d",
            type="call_started",
            customer_id="cust-test",
            loan_id="LN-1",
            campaign="test",
            agent_version="v1.0",
            customer_tz="Asia/Kolkata",
            preferred_language="en",
            crm={
                "emi_amount": 5000.0,
                "due_amount": 5000.0,
                "min_payable": 2000.0,
                "late_fee": 250.0,
                "total_outstanding": 45000.0,
                "overdue_days": 5,
                "due_date": "2026-12-01",
            },
            flags={
                "dnc": False,
                "hardship": False,
                "dispute_open": False,
                "person_confirmed": True,
            },
            synthesized_seq=True,
        )
        router.route(event)

    # If we get here without exception, routing worked


def test_compute_shard_key_distribution():
    """Shard keys should be reasonably distributed."""
    num_shards = 8
    keys = [compute_shard_key(f"cust-{i}", num_shards) for i in range(1000)]

    # Check all shards are used
    unique_shards = set(keys)
    assert len(unique_shards) == num_shards

    # Check rough uniformity (each shard should get ~125 keys)
    from collections import Counter

    counts = Counter(keys)
    for count in counts.values():
        assert 80 < count < 180  # Allow some variance


def test_get_customer_id():
    """Test _get_customer_id extracts customer_id from CallStartedEvent."""
    from datetime import UTC, datetime

    from voxguard.pipeline.router import _get_customer_id
    from voxguard.schema.events import CallStartedEvent, TurnEvent

    base = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)

    # CallStartedEvent has customer_id
    event = CallStartedEvent(
        schema_version=1,
        call_id="test-call",
        seq=0,
        ts=base,
        ts_raw=base.isoformat(),
        body_digest="d",
        type="call_started",
        customer_id="cust-123",
        loan_id="LN-1",
        campaign="test",
        agent_version="v1.0",
        customer_tz="Asia/Kolkata",
        preferred_language="en",
        crm={},
        flags={},
        synthesized_seq=True,
    )
    assert _get_customer_id(event) == "cust-123"

    # Other events fall back to call_id
    turn_event = TurnEvent(
        schema_version=1,
        call_id="call-456",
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
    assert _get_customer_id(turn_event) == "call-456"


def test_shard_router_configure_worker_after_start():
    """Test configure_worker raises error after router started."""
    router = ShardRouter(num_shards=2)

    # Configure before start - should work
    router.configure_worker(_dummy_worker)
    router.start()

    # Configure after start - should raise error
    with pytest.raises(RuntimeError, match="Cannot configure worker after router has started"):
        router.configure_worker(_dummy_worker)

    router.shutdown()


def test_shard_router_route_not_started():
    """Test route raises error when router not started."""
    router = ShardRouter(num_shards=2)

    router.configure_worker(_dummy_worker)

    from datetime import UTC, datetime

    from voxguard.schema.events import CallStartedEvent

    base = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
    event = CallStartedEvent(
        schema_version=1,
        call_id="test-call",
        seq=0,
        ts=base,
        ts_raw=base.isoformat(),
        body_digest="d",
        type="call_started",
        customer_id="cust-123",
        loan_id="LN-1",
        campaign="test",
        agent_version="v1.0",
        customer_tz="Asia/Kolkata",
        preferred_language="en",
        crm={},
        flags={},
        synthesized_seq=True,
    )

    with pytest.raises(RuntimeError, match="Router not started"):
        router.route(event)


def test_shard_router_route_batch():
    """Test route_batch routes multiple events."""
    router = ShardRouter(num_shards=2)

    router.configure_worker(_dummy_worker)

    # Don't start - just test that route_batch calls route for each event
    # We can't test actual routing without starting, but we can verify the method exists
    assert hasattr(router, "route_batch")

    # Test route_batch with empty list (should not raise)
    router.route_batch([])


def test_shard_router_double_start():
    """Test start is idempotent."""
    router = ShardRouter(num_shards=2)

    router.configure_worker(_dummy_worker)
    router.start()
    # Second start should be no-op
    router.start()

    router.shutdown()


def test_shard_router_shutdown_not_started():
    """Test shutdown is no-op when not started."""
    router = ShardRouter(num_shards=2)
    # Should not raise
    router.shutdown()


def test_shard_router_context_manager():
    """Test context manager protocol."""
    router = ShardRouter(num_shards=2)

    router.configure_worker(_dummy_worker)

    # Test __enter__ returns self
    entered = router.__enter__()
    assert entered is router

    # Test __exit__ calls shutdown
    router.__exit__(None, None, None)

    # Should be able to use again
    router.__enter__()
    router.__exit__(None, None, None)
