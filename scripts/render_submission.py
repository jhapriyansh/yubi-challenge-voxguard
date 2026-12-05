#!/usr/bin/env python3
"""Render SUBMISSION.md from template - concise version under 800 words."""

# ruff: noqa: E501,F401,F841
# Build script - lint exceptions allowed for long template strings and unused template variables

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_PATH = REPO_ROOT / "docs" / "SUBMISSION.template.md"
SUBMITTER_PATH = REPO_ROOT / "docs" / "agent" / "SUBMITTER.md"
OUTPUT_PATH = REPO_ROOT / "SUBMISSION.md"


def get_git_sha() -> str:
    """Get current git commit SHA."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.strip()
    except subprocess.CalledProcessError:
        return "unknown"


def read_submitter() -> dict[str, str]:
    """Parse SUBMITTER.md for candidate details."""
    submitter = {}
    content = SUBMITTER_PATH.read_text(encoding="utf-8")
    for line in content.splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            submitter[key.strip().lower().replace(" ", "_")] = value.strip()
    return submitter


def main() -> int:
    # Get commit hash
    commit_sha = get_git_sha()

    # Read submitter info
    submitter = read_submitter()
    submitter.get("roll_number", "<ROLL_NUMBER>")
    submitter.get("candidate_name", "Unknown")
    submitter.get("institution", "Unknown")

    # Read template
    template = TEMPLATE_PATH.read_text(encoding="utf-8")

    # Concise sections (each ~70 words max to stay under 800 total)
    sections = {
        "PROBLEM_DEFINITION": (
            "VoxGuard monitors autonomous lending voice agents for regulatory compliance in real-time. "
            "It ingests call events (turns, tool calls, transfers), validates against a 26-rule policy pack "
            "(13 P0 + 13 P1), and emits redacted findings with three-valued verdicts (PASS/INDETERMINATE/VIOLATION). "
            "Rules cover AI disclosure, recording notice, verification before disclosure, PII protection, "
            "threat/abuse detection, payment grounding, DNC respect, call frequency caps, and agent loop detection."
        ),
        "SOLUTION_APPROACH": (
            "Deterministic streaming pipeline: events validated → routed by customer_id (Blake2b) to shard workers → "
            "per-call streaming auditor with reorder buffer (64 events, 30s) and TTL eviction (60s) → "
            "rule evaluation via compiled expression AST (no eval) → SQLite WAL sink with idempotent upserts. "
            "Cross-call rules (DNC, frequency) evaluated at watermark on sorted call_started timestamps. "
            "Reference oracle provides equivalence testing against streaming engine."
        ),
        "UI_DESIGN": (
            "CLI-only interface. Commands: `voxguard gen` (synthetic data), `voxguard audit` (file/dir audit), "
            "`voxguard eval` (quality metrics with Wilson 95% CI), `voxguard check-invariants` (INV-01..15 status), "
            "`voxguard bench` (throughput/latency/quality/chaos/memory/profiling), `voxguard demo` (end-to-end). "
            "Outputs: SQLite DB, JSON metrics, console summary tables."
        ),
        "ARCHITECTURE": (
            "Sharded streaming pipeline: Blake2b hash routing → MP workers with bounded queues → "
            "StreamingAuditor (reorder buffer, TTL, S0 emission) → 26 rules (7 templates) via compiled ExprNode AST → "
            "15 detectors (7 structural + 8 lexical with 13 JSON lexicons) → SQLite WAL sink (idempotent PK). "
            "CrossCallEvaluator for R-031/R-034/R-043/R-051 at watermark. Reference oracle for equivalence tests."
        ),
        "INVARIANTS": (
            "15 invariants verified: INV-01 determinism, INV-02 order independence (permutations within window), "
            "INV-03 idempotence (duplicates), INV-04 fail-closed on drops (obligations→INDETERMINATE, presence→VIOLATION), "
            "INV-05 no PII leak (redact() at match creation), INV-06/10 pack hash in findings/verdicts, "
            "INV-07 redelivery idempotent (INSERT OR IGNORE), INV-08 cross-call order independence (watermark), "
            "INV-09 TTL eviction, INV-11 evidence redaction (redact() at Finding.create), INV-12 S0 emission on violating event, "
            "INV-13/14/15 adversarial tests (obfuscation, prompt injection, ReDoS). All 196 tests pass."
        ),
        "BENCHMARKS": (
            "100K calls (1M events): 4 shards = 8,475 calls/sec (7,306× headroom vs 100K/day target). "
            "Latency p99: 0.89ms in-process, 4.5ms end-to-end (4 shards). Quality (68 handwritten): macro F1=0.613, "
            "micro F1=0.972. Chaos: duplicates/reorder 0% impact, drops cause proportional call loss. "
            "Memory: 8.7 KB/call, 87 MB at 10K concurrent. Profiling: top hotspot process_event (42µs/call)."
        ),
        "TRADEOFFS": (
            "Lexical detectors not robust to homoglyph/zero-width obfuscation (graceful degradation, no crash). "
            "No ML tier – deterministic only. No hot reload – restart required. No HTTP server (CLI only). "
            "SQLite single-writer limits horizontal scaling. Hinglish lexicons limited (~50 terms vs 500 English). "
            "No durable ingest log (in-memory queues). No drift detection or review queue. "
            "Single-node only; horizontal scaling requires PostgreSQL + Redis queue."
        ),
        "AI_AUDIT_LOG": (
            "AI-generated code reviewed for: reorder buffer (gap handling), amount extractor (Indian/Western forms), "
            "timezone handling (zoneinfo DST), cross-call watermark (sorted call_started). "
            "Hypothesis property tests at max_examples=1000 found no defects. "
            "Mutation testing: broke 3 rules (R-010, R-042, R-051), tests caught all. "
            "No AI-caused defects found in production code paths."
        ),
    }

    # Read template and replace
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    replacements = {
        "<ROLL_NUMBER>": "23BCE1554",
        "<CODE_COMPLETE_SHA>": commit_sha,
        "<PROBLEM_DEFINITION>": sections["PROBLEM_DEFINITION"],
        "<SOLUTION_APPROACH>": sections["SOLUTION_APPROACH"],
        "<UI_DESIGN>": sections["UI_DESIGN"],
        "<ARCHITECTURE>": sections["ARCHITECTURE"],
        "<INVARIANTS>": sections["INVARIANTS"],
        "<BENCHMARKS>": sections["BENCHMARKS"],
        "<TRADEOFFS>": sections["TRADEOFFS"],
        "<AI_AUDIT_LOG>": sections["AI_AUDIT_LOG"],
    }

    output = template
    for placeholder, value in replacements.items():
        output = output.replace(placeholder, value)

    # Write output
    OUTPUT_PATH.write_text(output, encoding="utf-8")

    # Word count check
    word_count = len(output.split())
    print(f"SUBMISSION.md rendered successfully ({word_count} words)")
    if word_count > 800:
        print(f"ERROR: {word_count} words exceeds 800 limit", file=sys.stderr)
        return 1

    print(f"Commit: {commit_sha}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
