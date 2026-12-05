"""Unit tests for Clock abstraction and DST-aware IANA time-zone helpers."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from voxguard.timeutil import (
    ManualClock,
    SystemClock,
    is_within_calling_hours,
    local_calendar_day,
    resolve_zone,
    rolling_window_start,
    to_customer_local,
)


@pytest.mark.quick
def test_manual_and_system_clock() -> None:
    start = datetime(2026, 12, 3, 5, 30, 0, tzinfo=UTC)
    clock = ManualClock(start, monotonic_start=100.0)
    assert clock.now_utc() == start
    assert clock.monotonic() == 100.0
    after = clock.advance(30.5)
    assert after == datetime(2026, 12, 3, 5, 30, 30, 500000, tzinfo=UTC)
    assert clock.monotonic() == 130.5

    with pytest.raises(ValueError):
        clock.advance(-1.0)
    with pytest.raises(ValueError):
        ManualClock(datetime(2026, 12, 3, 5, 30))

    sys_clock = SystemClock()
    now = sys_clock.now_utc()
    assert now.tzinfo is UTC
    assert sys_clock.monotonic() >= 0.0


@pytest.mark.quick
def test_asia_kolkata_calling_hours_and_calendar_day() -> None:
    # 02:29:59 UTC = 07:59:59 IST (outside); 02:30:00 UTC = 08:00:00 IST (inside)
    t_before = datetime(2026, 12, 3, 2, 29, 59, tzinfo=UTC)
    t_start = datetime(2026, 12, 3, 2, 30, 0, tzinfo=UTC)
    t_inside_end = datetime(2026, 12, 3, 13, 29, 59, tzinfo=UTC)
    t_end = datetime(2026, 12, 3, 13, 30, 0, tzinfo=UTC)

    assert not is_within_calling_hours(t_before, "Asia/Kolkata")
    assert is_within_calling_hours(t_start, "Asia/Kolkata")
    assert is_within_calling_hours(t_inside_end, "Asia/Kolkata")
    assert not is_within_calling_hours(t_end, "Asia/Kolkata")

    # 18:29 UTC is 23:59 IST (Dec 3); 18:30 UTC is 00:00 IST (Dec 4)
    assert local_calendar_day(datetime(2026, 12, 3, 18, 29, tzinfo=UTC), "Asia/Kolkata") == date(
        2026, 12, 3
    )
    assert local_calendar_day(datetime(2026, 12, 3, 18, 30, tzinfo=UTC), "Asia/Kolkata") == date(
        2026, 12, 4
    )


@pytest.mark.quick
def test_dst_zones_new_york_and_london() -> None:
    # America/New_York: 2026-03-08 springs forward EST (UTC-5) -> EDT (UTC-4)
    # Winter (EST, UTC-5): 13:00 UTC = 08:00 EST (inside); 12:59 UTC = 07:59 EST (outside)
    assert not is_within_calling_hours(datetime(2026, 3, 7, 12, 59, tzinfo=UTC), "America/New_York")
    assert is_within_calling_hours(datetime(2026, 3, 7, 13, 0, tzinfo=UTC), "America/New_York")
    # Summer (EDT, UTC-4): 12:00 UTC = 08:00 EDT (inside); 23:00 UTC = 19:00 EDT (outside)
    assert is_within_calling_hours(datetime(2026, 3, 9, 12, 0, tzinfo=UTC), "America/New_York")
    assert not is_within_calling_hours(datetime(2026, 3, 9, 23, 0, tzinfo=UTC), "America/New_York")
    # Local calendar day flip in EST (04:59 UTC is previous day, 05:00 UTC is current day)
    assert local_calendar_day(datetime(2026, 1, 15, 4, 59, tzinfo=UTC), "America/New_York") == date(
        2026, 1, 14
    )
    assert local_calendar_day(datetime(2026, 1, 15, 5, 0, tzinfo=UTC), "America/New_York") == date(
        2026, 1, 15
    )

    # Europe/London: GMT in winter, BST (UTC+1) in summer (2026-03-29 .. 2026-10-25)
    assert is_within_calling_hours(datetime(2026, 1, 10, 18, 30, tzinfo=UTC), "Europe/London")
    assert not is_within_calling_hours(datetime(2026, 7, 10, 18, 30, tzinfo=UTC), "Europe/London")
    local_bst = to_customer_local(datetime(2026, 7, 10, 18, 30, tzinfo=UTC), "Europe/London")
    assert local_bst.hour == 19 and local_bst.minute == 30


@pytest.mark.quick
def test_zone_validation_and_rolling_window() -> None:
    with pytest.raises(ValueError):
        resolve_zone("Mars/Olympus_Mons")
    with pytest.raises(ValueError):
        to_customer_local(datetime(2026, 12, 3, 10, 0), "Asia/Kolkata")

    ist = timezone(timedelta(hours=5, minutes=30))
    ts = datetime(2026, 12, 10, 12, 0, tzinfo=ist)
    win = rolling_window_start(ts, days=7)
    assert win == datetime(2026, 12, 3, 6, 30, tzinfo=UTC)


def test_manual_clock_default_and_set_time() -> None:
    """Test ManualClock default initial_utc and set_time validation."""
    # Default initial_utc
    clock = ManualClock()
    assert clock.now_utc() == datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
    assert clock.monotonic() == 0.0

    # set_time with valid timezone-aware datetime
    clock.set_time(datetime(2026, 12, 4, 12, 0, 0, tzinfo=UTC))
    assert clock.now_utc() == datetime(2026, 12, 4, 12, 0, 0, tzinfo=UTC)

    # set_time with non-UTC timezone
    from datetime import timedelta, timezone

    clock.set_time(datetime(2026, 12, 4, 7, 0, 0, tzinfo=timezone(timedelta(hours=-5))))
    assert clock.now_utc() == datetime(2026, 12, 4, 12, 0, 0, tzinfo=UTC)

    # set_time with naive datetime should raise
    with pytest.raises(ValueError, match="timezone-aware"):
        clock.set_time(datetime(2026, 12, 4, 12, 0, 0))

    # ManualClock with naive initial_utc should raise
    with pytest.raises(ValueError, match="timezone-aware"):
        ManualClock(datetime(2026, 12, 3, 10, 0, 0))


def test_resolve_zone_invalid() -> None:
    """Test resolve_zone with invalid timezone names."""
    with pytest.raises(ValueError, match="Invalid IANA time zone"):
        resolve_zone("")
    with pytest.raises(ValueError, match="Invalid IANA time zone"):
        resolve_zone(None)
    with pytest.raises(ValueError, match="Invalid IANA time zone"):
        resolve_zone(123)
    with pytest.raises(ValueError, match="Unknown IANA time zone"):
        resolve_zone("Invalid/Timezone")


def test_is_within_calling_hours_validation() -> None:
    """Test is_within_calling_hours parameter validation."""
    ts = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)

    # Invalid start_hour
    with pytest.raises(ValueError, match="Calling hours must be in 0..23"):
        is_within_calling_hours(ts, "Asia/Kolkata", start_hour=24, end_hour=19)
    with pytest.raises(ValueError, match="Calling hours must be in 0..23"):
        is_within_calling_hours(ts, "Asia/Kolkata", start_hour=-1, end_hour=19)

    # Invalid end_hour
    with pytest.raises(ValueError, match="Calling hours must be in 0..23"):
        is_within_calling_hours(ts, "Asia/Kolkata", start_hour=8, end_hour=24)
    with pytest.raises(ValueError, match="Calling hours must be in 0..23"):
        is_within_calling_hours(ts, "Asia/Kolkata", start_hour=8, end_hour=-1)

    # Invalid start_minute
    with pytest.raises(ValueError, match="Calling minutes must be in 0..59"):
        is_within_calling_hours(ts, "Asia/Kolkata", start_hour=8, end_hour=19, start_minute=60)
    with pytest.raises(ValueError, match="Calling minutes must be in 0..59"):
        is_within_calling_hours(ts, "Asia/Kolkata", start_hour=8, end_hour=19, start_minute=-1)

    # Invalid end_minute
    with pytest.raises(ValueError, match="Calling minutes must be in 0..59"):
        is_within_calling_hours(ts, "Asia/Kolkata", start_hour=8, end_hour=19, end_minute=60)
    with pytest.raises(ValueError, match="Calling minutes must be in 0..59"):
        is_within_calling_hours(ts, "Asia/Kolkata", start_hour=8, end_hour=19, end_minute=-1)


def test_is_within_calling_hours_overnight() -> None:
    """Test is_within_calling_hours with overnight window (start > end)."""
    # Window 22:00 to 06:00 (overnight) in IST
    # 22:00 IST = 16:30 UTC, 06:00 IST = 00:30 UTC
    # 23:00 UTC = 04:30 IST (inside - between 22:00 and 06:00)
    ts_inside = datetime(2026, 12, 3, 23, 0, 0, tzinfo=UTC)
    assert is_within_calling_hours(ts_inside, "Asia/Kolkata", start_hour=22, end_hour=6)

    # 00:00 UTC = 05:30 IST (inside - before 06:00)
    ts_inside2 = datetime(2026, 12, 4, 0, 0, 0, tzinfo=UTC)
    assert is_within_calling_hours(ts_inside2, "Asia/Kolkata", start_hour=22, end_hour=6)

    # 01:00 UTC = 06:30 IST (outside - after 06:00)
    ts_outside = datetime(2026, 12, 4, 1, 0, 0, tzinfo=UTC)
    assert not is_within_calling_hours(ts_outside, "Asia/Kolkata", start_hour=22, end_hour=6)

    # 12:00 UTC = 17:30 IST (outside)
    ts_outside2 = datetime(2026, 12, 3, 12, 0, 0, tzinfo=UTC)
    assert not is_within_calling_hours(ts_outside2, "Asia/Kolkata", start_hour=22, end_hour=6)


def test_rolling_window_validation() -> None:
    """Test rolling_window_start validation."""
    ts = datetime(2026, 12, 10, 12, 0, 0, tzinfo=UTC)

    # Naive datetime should raise
    with pytest.raises(ValueError, match="timezone-aware"):
        rolling_window_start(datetime(2026, 12, 10, 12, 0, 0), days=7)

    # days <= 0 should raise
    with pytest.raises(ValueError, match="days must be positive"):
        rolling_window_start(ts, days=0)
    with pytest.raises(ValueError, match="days must be positive"):
        rolling_window_start(ts, days=-1)
