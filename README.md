# VoxGuard

**Deterministic, fail-closed streaming compliance auditor for AI voice agents.**

VoxGuard monitors autonomous lending voice agents for regulatory compliance in real-time. It processes call events through a sharded streaming pipeline, applies a compiled policy pack of 26 rules (13 P0 + 13 P1), and emits redacted findings with three-valued verdicts (PASS / INDETERMINATE / VIOLATION).

## Architecture

```mermaid
graph TD
    A[Input Events] --> B[Schema Validation]
    B --> C{Valid?}
    C -->|No| D[Dead Letter Queue]
    C -->|Yes| E[Shard Router<br/>Blake2b hash on customer_id]
    E --> F[Shard 0] & G[Shard 1] & H[Shard N]
    F --> I[Streaming Auditor<br/>Reorder Buffer + TTL]
    G --> I
    H --> I
    I --> J[Rule Evaluation<br/>26 Rules: Presence/Obligation/Precedence]
    J --> K[SQLite Sink<br/>WAL mode, idempotent upserts]
    J --> L[Cross-Call Evaluator<br/>R-031, R-034, R-043, R-051]
    K --> M[Findings + Verdicts]
    L --> M
    M --> N[Evaluation Harness<br/>Wilson 95% CI]
```

## Scale Math

- **Target**: 100,000 calls/day = 1.16 calls/sec average
- **Peak**: 10× = 11.6 calls/sec (46 events/sec avg, 460 events/sec peak)
- **Shards**: 1–8 (deterministic Blake2b routing)
- **Latency**: Sub-millisecond per event in-process; end-to-end p99 < 50ms at 4 shards
- **Memory**: ~2 KB per active call; < 100 MB RSS at 10,000 concurrent calls

## Quick Start

```bash
# Build and run in Docker
docker build -t voxguard .
docker run --rm -v "$(pwd)/out:/app/out" voxguard

# Or run locally
make run
```

The single command `make run` executes the full pipeline:
1. Generate 100 synthetic calls (`voxguard gen`)
2. Audit them through the sharded pipeline (`voxguard audit`)
3. Evaluate quality metrics (`voxguard eval`)
4. Check invariants (`voxguard check-invariants`)

## Outputs

- **SQLite database** (`out/voxguard.db`): Calls, findings, dead letters, run metadata
- **JSON metrics** (`out/eval.json`): Per-rule TP/FP/FN/TN, Wilson 95% CI, macro/micro metrics
- **Summary table**: Printed to stdout with per-rule precision/recall/F1
- **Invariant status**: `voxguard check-invariants` prints INV-01 through INV-15 status

## Test Commands

```bash
# Fast verification (ruff + mypy + unit tests)
make verify-fast

# Full verification (includes hypothesis tests)
make verify

# Run specific test suites
pytest tests/unit/ -v
pytest tests/invariants/ -v
pytest tests/unit/test_adversarial.py -v
```

## Audit Your Own Data

```bash
# Audit a directory of canonical JSONL files
voxguard audit path/to/calls/ --pack src/voxguard/policy/packs/lending_voice_v1.yaml --output findings.json

# Audit a single file
voxguard audit call.jsonl --output findings.json
```

## Repository Layout

```
src/voxguard/
├── bench/          # Benchmark runner (throughput, latency, quality, chaos, memory, profiling)
├── chaos/          # Chaos harness (duplicates, reorder, drops, poison)
├── crosscall/      # Cross-call rules (R-031, R-034, R-043, R-051)
├── detectors/      # Structural + lexical detectors (15 detectors, 13 lexicons)
├── engine/         # Streaming engine (reorder buffer, TTL, verdicts)
├── eval/           # Evaluation harness (Wilson CI, 3 splits, baseline/ablation)
├── gen/            # Synthetic data generator (6 families, 8 scenarios, 11 personas)
├── lexicons/       # 13 JSON lexicons (threat, abuse, PII, etc.)
├── pipeline/       # Sharded pipeline (router, worker, SQLite WAL sink)
├── policy/         # Policy loader, linter, expression parser, rule templates
├── schema/         # Event schemas, validation, adapters
├── text/           # Normalization, amounts, PII, homoglyphs
├── cli*.py         # CLI subcommands (audit, demo, eval, gen, check-invariants)
└── logging_config.py

tests/
├── unit/           # Unit tests (196 tests)
├── invariants/     # Oracle equivalence (INV-02/03/04/12)
└── fixtures/       # 68 frozen handwritten calls (commit 89def0c)

docs/
├── ARCHITECTURE.md     # Dataflow, state machines, shard design
├── POLICIES.md         # All 26 rules with examples
├── INVARIANTS.md       # INV-01 through INV-15
├── LIMITATIONS.md      # Honest limitations
├── BENCHMARKS.md       # Generated from JSON
├── DEFENSE.md          # Anticipated Q&A
├── INVARIANTS.md       # INV-01 through INV-15
└── agent/              # Agent protocol (PROGRESS.md, TASKS.md, etc.)
```