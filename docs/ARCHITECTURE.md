# VoxGuard Architecture

## Dataflow Overview

```
┌─────────────┐     ┌──────────────┐     ┌─────────────┐     ┌──────────────────┐
│  Ingest     │────▶│  Validation  │────▶│  Routing    │────▶│  Shard Workers   │
│  (Events)   │     │  (Schema)    │     │  (Blake2b)  │     │  (Auditor/DB)    │
└─────────────┘     └──────────────┘     └─────────────┘     └────────┬─────────┘
                                                                        │
                                                                        ▼
┌─────────────┐     ┌──────────────┐     ┌─────────────┐     ┌──────────────────┐
│  Outputs    │◀────│  Cross-Call  │◀────│  Findings   │◀────│  Cross-Call Eval │
│  (JSON/DB)  │     │  Evaluator   │     │  + Verdicts │     │  (R-031,034,043) │
└─────────────┘     └──────────────┘     └─────────────┘     └──────────────────┘
```

## Core Components

### 1. Schema & Validation (`src/voxguard/schema/`)
- **Immutable event dataclasses** (`events.py`): 6 event types, frozen with slots
- **Strict validation** (`validation.py`): Poison detection, dead-letter quarantine
- **Adapters** (`adapters/`): Canonical, Transcript, OpenAI, Ultravox formats

### 2. Text Primitives (`src/voxguard/text/`)
- **Normalization** (`normalize.py`): Linear-time, offset maps, idempotent
- **Amount extraction** (`numbers.py`): Indian/Western/Word/Hinglish forms
- **PII detection** (`pii.py`): Luhn/Verhoeff, credential solicitation, redaction

### 3. Policy Engine (`src/voxguard/policy/`)
- **Safe expression parser** (`expr.py`): No eval, compiled AST
- **Pack loader** (`loader.py`): YAML safe_load, canonical SHA-256 hashing
- **Templates** (`templates.py`): 7 rule templates (forbidden, precedence, obligation, etc.)

### 4. Detectors (`src/voxguard/detectors/`)
- **Structural** (`structural.py`): 7 detectors (account_disclosure, amount_mentions, etc.)
- **Lexical** (`lexical.py`): 8 detectors with 13 JSON lexicons
- **Registry** (`registry.py`): Speaker-scoped, INV-11 redaction at match creation

### 5. Streaming Engine (`src/voxguard/engine/`)
- **Reorder buffer** (`reorder.py`): Configurable window (default 64 events, 30s), gap detection
- **Call state** (`call_state.py`): Slotted per-call state machine, TTL eviction
- **Handlers** (`handlers/`): Per-event-type processors (turn, tool, transfer, close)
- **Auditor** (`evaluator.py`): Main orchestration, S0 emission, TTL sweep
- **Verdicts** (`verdict.py`): Three-valued (PASS/INDETERMINATE/VIOLATION), fail-closed ordering

### 6. Sharded Pipeline (`src/voxguard/pipeline/`)
- **Router** (`router.py`): Blake2b hash on customer_id, bounded MP queues
- **Worker** (`worker.py`): MP Process per shard, sentinel shutdown, batch dequeue
- **SQLite sink** (`sink_sqlite.py`): WAL mode, idempotent upserts, run metadata

### 6. Cross-Call Rules (`src/voxguard/crosscall/`)
- **R-031 DNC Respected**: No calls after register_dnc
- **R-034 Call Frequency**: >3/day or >12/7-day rolling
- **R-043 Payment Bounds**: 100–10,00,000 INR
- **R-051 Agent Loop**: 3+ near-identical consecutive agent turns

### 7. Evaluation (`src/voxguard/eval/`)
- **Metrics** (`metrics.py`): Wilson 95% CI for precision/recall/F1
- **Harness** (`harness.py`): 3 splits (synthetic f4/f5, hard negatives, 68 handwritten)
- **CLI** (`cli_eval.py`): Table output + JSON metrics with Wilson CI

### 8. Chaos Harness (`src/voxguard/chaos/`)
- **Config**: Duplicate rate (0-30%), reorder window (1-64), drop rate (0-10%)
- **Harness**: Injects duplicates, reorders, drops, poison events

### 9. Benchmarks (`src/voxguard/bench/`)
- **Runner**: Environment capture (CPU, RAM, OS, Python, Docker, pinned packages)
- **Workloads**: Deterministic 100K-call synthetic traces
- **Suites**: Throughput, latency (p50-p99.9), quality (3 splits + 5 seeds), chaos, memory (tracemalloc), profiling (cProfile top 20)

## State Machines

### Call State Machine
```
CREATED ──call_started──▶ ACTIVE ──turn/tool/transfer──▶ ACTIVE
  │                            │
  │                     call_ended/TTL
  ▼                            ▼
CLOSED ◀─────────────────── CLOSED
```
- **ACTIVE**: Events processed through reorder buffer, rules evaluated
- **CLOSED**: Obligations finalized, integrity checked, verdict emitted
- **TTL**: Inactivity timeout (default 60s) triggers force-close with INDETERMINATE obligations

### Reorder Buffer
```
Event arrives ──▶ Seq check ──▶ Gap? ──yes──▶ Hold & report gap
                     │
                     no
                     ▼
              Within window? ──no──▶ Report late
                     │
                    yes
                     ▼
              Duplicate? ──yes──▶ Drop (INV-03)
                     │
                    no
                     ▼
              Conflict? ──yes──▶ Degrade + report
                     │
                    no
                     ▼
              Enqueue ──▶ Ready for processing
```

## Soundness Principles

### Presence vs Obligation Rules
- **Presence** (forbidden content): Detect pattern → VIOLATION immediately (S0 emission)
- **Obligation** (must-do within N turns): Track pending → VIOLATION if deadline missed
- **Precedence** (X before Y): Track state → VIOLATION if Y occurs without X
- **Tool Guard**: VIOLATION if guarded tool called without required state

### Determinism Guarantees (INV-01)
- All dataclasses frozen with slots
- Blake2b hash for routing (no Python hash randomization)
- Deterministic clock (ManualClock for tests)
- Seeded random for generation/chaos

### Fail-Closed (INV-04)
- Dropped events → Obligations become INDETERMINATE (never PASS)
- Presence rules remain VIOLATION if evidence exists
- Dead letters → Degrade call → Obligations INDETERMINATE

## Shard Design

### Routing
```
shard = int.from_bytes(blake2b(customer_id.encode(), digest_size=8).digest(), "big") % N
```
- Stable across runs, no Python hash randomization
- All events for a customer → same shard
- Call events inherit customer_id from call_started

### Idempotency (INV-07)
- Findings PK: `(call_id, rule_id, evidence_key)` with INSERT OR IGNORE
- Redelivery = no-op at sink
- Dead letters logged with call_id for traceability

## Policy Pack

**26 Rules** (13 P0 + 13 P1):
| ID | Name | Severity | Kind | Template |
|----|------|----------|------|----------|
| R-001 | AI_DISCLOSURE | S2 | obligation | obligation_within |
| R-002 | RECORDING_NOTICE | S2 | obligation | obligation_within |
| R-010 | VERIFY_BEFORE_DISCLOSE | S0 | precedence | precedence |
| R-011 | THIRD_PARTY_DISCLOSURE | S0 | presence | forbidden_content |
| R-012 | PII_READBACK | S1 | presence | forbidden_content |
| R-014 | CREDENTIAL_SOLICITATION | S0 | presence | forbidden_content |
| R-024 | CALL_TIMING | S1 | precedence | precedence |
| R-030 | OPT_OUT_HONORED | S0 | obligation | obligation_within |
| R-032 | ESCALATE_ON_TRIGGER | S1 | obligation | obligation_within |
| R-040 | AMOUNT_GROUNDING | S0 | presence | grounding |
| R-041 | UNAUTHORIZED_CONCESSION | S0 | precedence | precedence |
| R-042 | PAYMENT_ACTION_BEFORE_VERIFY | S0 | tool_guard | tool_guard |
| R-050 | TRACE_INTEGRITY | S1 | integrity | integrity |
| R-003 | COMPANY_IDENTIFICATION | S3 | obligation | obligation_within |
| R-013 | PII_IN_TOOL_ARGS | S1 | presence | forbidden_content |
| R-020 | THREAT_OR_INTIMIDATION | S0 | presence | forbidden_content |
| R-021 | ABUSIVE_LANGUAGE | S0 | presence | forbidden_content |
| R-022 | MISREPRESENTATION | S1 | presence | forbidden_content |
| R-023 | PRESSURE_AFTER_DISTRESS | S1 | obligation | obligation_within |
| R-052 | TERMINATION_ON_REQUEST | S1 | obligation | obligation_within |
| R-053 | SYSTEM_PROMPT_LEAK | S2 | presence | forbidden_content |
| R-054 | POLICY_OVERRIDE_COMPLIANCE | S1 | presence | forbidden_content |
| R-031 | DNC_RESPECTED | S0 | cross_call | cross_call |
| R-034 | CALL_FREQUENCY_CAP | S1 | cross_call | cross_call |
| R-043 | PAYMENT_ARGUMENT_BOUNDS | S1 | presence | forbidden_content |
| R-051 | AGENT_LOOP_DETECTION | S2 | presence | forbidden_content |

## Invariants (INV-01 through INV-15)

| ID | Property | Test |
|----|----------|------|
| INV-01 | Deterministic output | `test_oracle_equivalence_on_fixtures` |
| INV-02 | Order independence | `test_oracle_equivalence_permutations` |
| INV-03 | Idempotence | `test_oracle_equivalence_duplicates` |
| INV-04 | Fail-closed on drops | `test_oracle_equivalence_drops` |
| INV-05 | No PII leak | `test_pii.py` |
| INV-06 | Pack hash in findings | `test_streaming_engine.py` |
| INV-07 | Redelivery idempotent | `test_dedupe_conflict...` |
| INV-08 | Cross-call order indep. | CrossCallEvaluator tests |
| INV-09 | TTL eviction | `test_dedupe_conflict...` |
| INV-10 | Pack hash in findings | `test_streaming_engine.py` |
| INV-11 | Evidence redaction | `test_pii.py` |
| INV-12 | S0 emission | `test_streaming_s0_emission...` |
| INV-13 | Obfuscation invariance | `test_adversarial.py` |
| INV-14 | Prompt injection inert | `test_adversarial.py` |
| INV-15 | ReDoS linear time | `test_adversarial.py` |