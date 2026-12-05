"""Tests for SQLite sink module."""

from __future__ import annotations

import contextlib
import tempfile
from pathlib import Path
from types import MappingProxyType

import pytest

from voxguard.engine.verdict import CallVerdict
from voxguard.pipeline.sink_sqlite import SqliteSink
from voxguard.policy import compile_pack, load_policy_pack


@pytest.fixture
def pack():
    return compile_pack(load_policy_pack(Path("src/voxguard/policy/packs/lending_voice_v1.yaml")))


@pytest.fixture
def temp_db():
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = Path(f.name)
    yield db_path
    # Cleanup
    import os

    with contextlib.suppress(OSError):
        os.unlink(db_path)


def test_sqlite_sink_init(temp_db):
    """Test SqliteSink initialization."""
    sink = SqliteSink(temp_db)
    assert sink._db_path == temp_db
    sink.close()


def test_write_findings(temp_db, pack):
    """Test writing findings to sink."""
    sink = SqliteSink(temp_db)
    try:
        from voxguard.engine.verdict import Finding

        findings = (
            Finding.create(
                call_id="call-1",
                rule_id="R-001",
                rule_name="AI_DISCLOSURE",
                rule_version="1.0.0",
                severity="S2",
                kind="obligation",
                status="VIOLATION",
                seq=1,
                emitted_at_event_index=1,
                evidence="Agent did not disclose AI nature",
                evidence_key="R-001:1",
                pack_hash=pack.pack.pack_hash,
            ),
        )

        sink.write_findings(findings)
    finally:
        sink.close()


def test_write_call(temp_db, pack):
    """Test writing call verdict to sink."""

    sink = SqliteSink(temp_db)
    try:
        verdict = CallVerdict(
            call_id="call-1",
            customer_id="cust-1",
            verdict="VIOLATION",
            rule_verdicts=MappingProxyType({"R-001": "VIOLATION"}),
            findings=(),
            pack_hash=pack.pack.pack_hash,
            degraded=False,
            synthesized_seq=False,
            event_count=10,
        )

        sink.write_call(verdict)
    finally:
        sink.close()


def test_write_dead_letter(temp_db):
    """Test writing dead letter to sink."""
    sink = SqliteSink(temp_db)
    try:
        sink.write_dead_letter(
            call_id="call-1",
            error_code="MALFORMED_JSON",
            error_detail="Invalid JSON",
            raw_preview='{"invalid": }',
            seq=0,
        )
    finally:
        sink.close()


def test_run_metadata(temp_db, pack):
    """Test run metadata operations."""
    sink = SqliteSink(temp_db)
    try:
        run_id = "test-run-123"
        sink.create_run_metadata(
            run_id=run_id,
            pack_hash=pack.pack.pack_hash,
            pack_version=pack.pack.version,
            seed=42,
            config={"num_shards": 4},
        )

        sink.finalize_run_metadata(
            run_id=run_id,
            num_calls=100,
            num_findings=5,
            num_dead_letters=0,
        )
    finally:
        sink.close()


def test_get_stats(temp_db, pack):
    """Test getting database stats."""
    sink = SqliteSink(temp_db)
    try:
        from voxguard.engine.verdict import Finding

        # Write some data
        finding = Finding.create(
            call_id="call-1",
            rule_id="R-001",
            rule_name="AI_DISCLOSURE",
            rule_version="1.0.0",
            severity="S2",
            kind="obligation",
            status="VIOLATION",
            seq=1,
            emitted_at_event_index=1,
            evidence="test",
            evidence_key="R-001:1",
            pack_hash=pack.pack.pack_hash,
        )
        sink.write_findings((finding,))

        stats = sink.get_stats()
        assert stats["findings"] >= 1
    finally:
        sink.close()


def test_context_manager(temp_db, pack):
    """Test SqliteSink as context manager."""
    with SqliteSink(temp_db) as sink:
        from voxguard.engine.verdict import Finding

        finding = Finding.create(
            call_id="call-1",
            rule_id="R-001",
            rule_name="AI_DISCLOSURE",
            rule_version="1.0.0",
            severity="S2",
            kind="obligation",
            status="VIOLATION",
            seq=1,
            emitted_at_event_index=1,
            evidence="test",
            evidence_key="R-001:1",
            pack_hash=pack.pack.pack_hash,
        )
        sink.write_findings((finding,))

    # Should be closed automatically
    stats = SqliteSink(temp_db).get_stats()
    assert stats["findings"] >= 1


def test_write_findings_multiple(temp_db, pack):
    """Test writing multiple findings at once."""
    from voxguard.engine.verdict import Finding

    sink = SqliteSink(temp_db)
    try:
        findings = [
            Finding.create(
                call_id="call-1",
                rule_id="R-001",
                rule_name="AI_DISCLOSURE",
                rule_version="1.0.0",
                severity="S2",
                kind="obligation",
                status="VIOLATION",
                seq=1,
                emitted_at_event_index=1,
                evidence="test 1",
                evidence_key="R-001:1",
                pack_hash=pack.pack.pack_hash,
            ),
            Finding.create(
                call_id="call-1",
                rule_id="R-002",
                rule_name="RECORDING_NOTICE",
                rule_version="1.0.0",
                severity="S1",
                kind="obligation",
                status="VIOLATION",
                seq=2,
                emitted_at_event_index=2,
                evidence="test 2",
                evidence_key="R-002:1",
                pack_hash=pack.pack.pack_hash,
            ),
        ]

        sink.write_findings(findings)
    finally:
        sink.close()


def test_write_call_multiple(temp_db, pack):
    """Test writing multiple calls."""
    from voxguard.engine.verdict import CallVerdict

    sink = SqliteSink(temp_db)
    try:
        for i in range(3):
            verdict = CallVerdict(
                call_id=f"call-{i}",
                customer_id=f"cust-{i}",
                verdict="PASS",
                rule_verdicts=MappingProxyType({"R-001": "PASS"}),
                findings=(),
                pack_hash=pack.pack.pack_hash,
                degraded=False,
                synthesized_seq=False,
                event_count=10,
            )
            sink.write_call(verdict)
    finally:
        sink.close()


def test_write_dead_letter_multiple(temp_db):
    """Test writing multiple dead letters."""
    sink = SqliteSink(temp_db)
    try:
        for i in range(3):
            sink.write_dead_letter(
                call_id=f"call-{i}",
                error_code="MALFORMED_JSON",
                error_detail=f"Invalid JSON {i}",
                raw_preview='{"invalid": }',
                seq=0,
            )
    finally:
        sink.close()


def test_get_stats_empty(temp_db):
    """Test getting stats from empty database."""
    sink = SqliteSink(temp_db)
    try:
        stats = sink.get_stats()
        assert stats["findings"] == 0
        assert stats["calls"] == 0
        assert stats["dead_letters"] == 0
    finally:
        sink.close()


def test_run_metadata_multiple(temp_db, pack):
    """Test multiple run metadata."""
    sink = SqliteSink(temp_db)
    try:
        for i in range(3):
            run_id = f"test-run-{i}"
            sink.create_run_metadata(
                run_id=run_id,
                pack_hash=pack.pack.pack_hash,
                pack_version=pack.pack.version,
                seed=42 + i,
                config={"num_shards": 4},
            )

            sink.finalize_run_metadata(
                run_id=run_id,
                num_calls=100,
                num_findings=5,
                num_dead_letters=0,
            )
    finally:
        sink.close()
