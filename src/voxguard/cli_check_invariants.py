"""CLI subcommand for checking invariant status."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from voxguard.logging_config import get_logger

_log = get_logger(__name__)


def _get_invariants() -> list[tuple[str, str, str]]:
    """Return list of invariants with their test targets and descriptions."""
    return [
        ("INV-01", "tests/invariants/", "Deterministic output for same input"),
        (
            "INV-02",
            "tests/invariants/test_oracle_equivalence.py::test_oracle_equivalence_permutations",
            "Order independence within reorder window",
        ),
        (
            "INV-03",
            "tests/invariants/test_oracle_equivalence.py::test_oracle_equivalence_duplicates",
            "Duplicate events don't change output",
        ),
        (
            "INV-04",
            "tests/invariants/test_oracle_equivalence.py::test_oracle_equivalence_drops",
            "Fail-closed on event drops",
        ),
        ("INV-05", "tests/unit/test_pii.py", "No PII leak in findings"),
        ("INV-06", "tests/unit/test_streaming_engine.py", "Pack hash in every finding"),
        (
            "INV-07",
            "tests/invariants/test_oracle_equivalence.py::test_oracle_equivalence_duplicates",
            "Redelivery is no-op",
        ),
        (
            "INV-08",
            "tests/unit/test_streaming_engine.py::test_streaming_s0_emission_index_and_order_independence",
            "Cross-call order independence",
        ),
        (
            "INV-09",
            "tests/unit/test_streaming_engine.py::test_dedupe_conflict_reorder_overflow_ttl_and_dead_letter",
            "TTL eviction of stale state",
        ),
        ("INV-10", "tests/unit/test_streaming_engine.py", "Pack hash in every finding"),
        ("INV-11", "tests/unit/test_pii.py", "Evidence redaction"),
        (
            "INV-12",
            "tests/unit/test_streaming_engine.py::test_streaming_s0_emission_index_and_order_independence",
            "S0 emission on violating event",
        ),
        ("INV-13", "tests/unit/gen/test_gen_obfuscate.py", "Obfuscation invariance"),
        ("INV-14", "tests/unit/test_schema_validation.py", "Prompt injection inertness"),
        ("INV-15", "tests/unit/test_normalize.py", "ReDoS linear time budget"),
    ]


def _run_single_test(repo_root: Path, target: str) -> int:
    """Run a single test and return exit code."""
    result = subprocess.run(
        [sys.executable, "-m", "pytest", target, "-q", "--tb=no"],
        cwd=repo_root,
        capture_output=True,
        text=True,
    )
    return result.returncode


def _print_header() -> None:
    """Print the table header."""
    _log.info("=" * 100)
    _log.info("VOXGUARD INVARIANT STATUS")
    _log.info("=" * 100)
    _log.info(f"{'ID':<10} {'Test Target':<55} {'Description':<35} {'Status':<10}")
    _log.info("-" * 100)


def _print_footer(all_passed: bool) -> None:
    """Print the table footer."""
    _log.info("-" * 100)
    _log.info(f"Overall: {'✅ ALL PASSED' if all_passed else '❌ SOME FAILED'}")
    _log.info("=" * 100)


def check_invariants() -> int:
    """Run invariant checks and print status table."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    invariants = _get_invariants()

    _print_header()

    all_passed = True
    for inv_id, target, desc in invariants:
        returncode = _run_single_test(repo_root, target)
        if returncode != 0:
            all_passed = False
        status = "✅ PASS" if returncode == 0 else "❌ FAIL"
        _log.info(f"{inv_id:<10} {target:<55} {desc:<35} {status:<10}")

    _print_footer(all_passed)

    return 0 if all_passed else 1
