"""SQLite WAL mode sink with idempotent upserts for call findings and dead letters.

Invariants upheld:
- INV-07: Redelivery is a no-op via PRIMARY KEY + INSERT OR IGNORE on findings.
- INV-10: Pack hash recorded in every finding row.
- INV-11: Evidence redacted via Finding.create() before reaching sink.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from voxguard.engine.verdict import CallVerdict, Finding

if TYPE_CHECKING:
    pass

SCHEMA_VERSION = 1


def _init_db(conn: sqlite3.Connection) -> None:
    """Create tables if not exist. Must be called on every connection."""
    _set_pragmas(conn)
    _create_calls_table(conn)
    _create_findings_table(conn)
    _create_dead_letters_table(conn)
    _create_run_metadata_table(conn)
    _create_indexes(conn)


def _set_pragmas(conn: sqlite3.Connection) -> None:
    """Set SQLite pragmas for WAL mode and performance."""
    conn.executescript(
        """
        PRAGMA journal_mode = WAL;
        PRAGMA synchronous = NORMAL;
        PRAGMA busy_timeout = 5000;
    """
    )


def _create_calls_table(conn: sqlite3.Connection) -> None:
    """Create calls table."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS calls (
            call_id TEXT PRIMARY KEY,
            customer_id TEXT,
            loan_id TEXT,
            campaign TEXT,
            agent_version TEXT,
            customer_tz TEXT,
            preferred_language TEXT,
            crm_json TEXT,
            flags_json TEXT,
            call_started_ts TEXT,
            call_ended_ts TEXT,
            event_count INTEGER DEFAULT 0,
            synthesized_seq INTEGER DEFAULT 0,
            pack_hash TEXT,
            degraded INTEGER DEFAULT 0,
            verdict TEXT,
            created_at TEXT DEFAULT (datetime('now'))
        )
    """
    )


def _create_findings_table(conn: sqlite3.Connection) -> None:
    """Create findings table with idempotent PK."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS findings (
            call_id TEXT NOT NULL,
            rule_id TEXT NOT NULL,
            rule_name TEXT NOT NULL,
            rule_version TEXT NOT NULL,
            severity TEXT NOT NULL,
            kind TEXT NOT NULL,
            status TEXT NOT NULL,
            seq INTEGER NOT NULL,
            emitted_at_event_index INTEGER NOT NULL,
            evidence TEXT NOT NULL,
            evidence_key TEXT NOT NULL,
            pack_hash TEXT NOT NULL,
            tier TEXT NOT NULL DEFAULT 'deterministic',
            confidence REAL NOT NULL DEFAULT 1.0,
            span_start INTEGER,
            span_end INTEGER,
            PRIMARY KEY (call_id, rule_id, evidence_key)
        )
    """
    )


def _create_dead_letters_table(conn: sqlite3.Connection) -> None:
    """Create dead_letters table."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS dead_letters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            call_id TEXT,
            error_code TEXT NOT NULL,
            error_detail TEXT NOT NULL,
            raw_preview TEXT NOT NULL,
            seq INTEGER,
            received_at TEXT DEFAULT (datetime('now'))
        )
    """
    )


def _create_run_metadata_table(conn: sqlite3.Connection) -> None:
    """Create run_metadata table."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS run_metadata (
            run_id TEXT PRIMARY KEY,
            pack_hash TEXT NOT NULL,
            pack_version TEXT NOT NULL,
            schema_version INTEGER NOT NULL,
            seed INTEGER NOT NULL,
            started_at TEXT DEFAULT (datetime('now')),
            finished_at TEXT,
            num_calls INTEGER DEFAULT 0,
            num_findings INTEGER DEFAULT 0,
            num_dead_letters INTEGER DEFAULT 0,
            config_json TEXT
        )
    """
    )


def _create_indexes(conn: sqlite3.Connection) -> None:
    """Create indexes for query performance."""
    conn.executescript(
        """
        CREATE INDEX IF NOT EXISTS idx_findings_rule ON findings(rule_id);
        CREATE INDEX IF NOT EXISTS idx_findings_status ON findings(status);
        CREATE INDEX IF NOT EXISTS idx_calls_customer ON calls(customer_id);
        CREATE INDEX IF NOT EXISTS idx_calls_verdict ON calls(verdict);
        CREATE INDEX IF NOT EXISTS idx_dead_letters_call ON dead_letters(call_id);
    """
    )


class SqliteSink:
    """Thread-local SQLite sink with WAL mode and idempotent upserts."""

    def __init__(self, db_path: Path | str) -> None:
        self._db_path = Path(db_path)
        self._local = threading.local()

    def _get_conn(self) -> sqlite3.Connection:
        """Get or create thread-local connection with WAL mode."""
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self._db_path, timeout=30.0, isolation_level=None)
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            conn.execute("PRAGMA busy_timeout = 5000")
            conn.row_factory = sqlite3.Row
            _init_db(conn)
            self._local.conn = conn
        return conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Context manager for explicit transactions."""
        conn = self._get_conn()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    def write_call(self, verdict: CallVerdict) -> None:
        """Insert or update call record with final verdict."""
        conn = self._get_conn()
        json.dumps(dict(verdict.rule_verdicts))  # We don't have full CRM in verdict
        # We need to extract call_started info from findings or pass separately
        # For now, store what we have in the verdict
        conn.execute(
            """
            INSERT OR REPLACE INTO calls (
                call_id, customer_id, pack_hash, degraded, verdict,
                event_count, synthesized_seq
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                verdict.call_id,
                verdict.customer_id,
                verdict.pack_hash,
                1 if verdict.degraded else 0,
                verdict.verdict,
                verdict.event_count,
                1 if verdict.synthesized_seq else 0,
            ),
        )

    def write_findings(self, findings: tuple[Finding, ...]) -> None:
        """Insert findings with idempotent upsert (INSERT OR IGNORE on PK)."""
        if not findings:
            return
        conn = self._get_conn()
        data = []
        for f in findings:
            data.append(
                (
                    f.call_id,
                    f.rule_id,
                    f.rule_name,
                    f.rule_version,
                    f.severity,
                    f.kind,
                    f.status,
                    f.seq,
                    f.emitted_at_event_index,
                    f.evidence,
                    f.evidence_key,
                    f.pack_hash,
                    f.tier,
                    f.confidence,
                    f.span[0] if f.span else None,
                    f.span[1] if f.span else None,
                )
            )
        conn.executemany(
            """
            INSERT OR IGNORE INTO findings (
                call_id, rule_id, rule_name, rule_version, severity, kind, status,
                seq, emitted_at_event_index, evidence, evidence_key, pack_hash,
                tier, confidence, span_start, span_end
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            data,
        )

    def write_dead_letter(
        self,
        call_id: str | None,
        error_code: str,
        error_detail: str,
        raw_preview: str,
        seq: int | None = None,
    ) -> None:
        """Insert a dead letter record."""
        conn = self._get_conn()
        conn.execute(
            """
            INSERT INTO dead_letters (call_id, error_code, error_detail, raw_preview, seq)
            VALUES (?, ?, ?, ?, ?)
            """,
            (call_id, error_code, error_detail, raw_preview[:500], seq),
        )

    def create_run_metadata(
        self,
        run_id: str,
        pack_hash: str,
        pack_version: str,
        seed: int,
        config: MappingProxyType[str, Any] | dict[str, Any] | None = None,
    ) -> None:
        """Create a new run metadata record."""
        conn = self._get_conn()
        config_json = json.dumps(dict(config) if config else {})
        conn.execute(
            """
            INSERT OR REPLACE INTO run_metadata (
                run_id, pack_hash, pack_version, schema_version, seed, config_json
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (run_id, pack_hash, pack_version, SCHEMA_VERSION, seed, config_json),
        )

    def finalize_run_metadata(
        self, run_id: str, num_calls: int, num_findings: int, num_dead_letters: int
    ) -> None:
        """Update run metadata with final counts."""
        conn = self._get_conn()
        conn.execute(
            """
            UPDATE run_metadata
            SET finished_at = datetime('now'), num_calls = ?, num_findings = ?, num_dead_letters = ?
            WHERE run_id = ?
            """,
            (num_calls, num_findings, num_dead_letters, run_id),
        )

    def get_stats(self) -> dict[str, int]:
        """Get quick stats from the database."""
        conn = self._get_conn()
        calls = conn.execute("SELECT COUNT(*) FROM calls").fetchone()[0]
        findings = conn.execute("SELECT COUNT(*) FROM findings").fetchone()[0]
        dead = conn.execute("SELECT COUNT(*) FROM dead_letters").fetchone()[0]
        return {"calls": calls, "findings": findings, "dead_letters": dead}

    def close(self) -> None:
        """Close thread-local connection if open."""
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None

    def __enter__(self) -> SqliteSink:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: Any | None,
    ) -> None:
        self.close()
