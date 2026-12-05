Submission Header: Problem 4 – AI Voice Agent Safety & Invariant Verification
Candidate Name: Priyanshu Kumar Jha
Institution & Roll Identifier: Vellore Institute of Technology, Chennai | 23BCE1554
GitHub Repository Link: https://github.com/jhapriyansh/yubi-challenge-voxguard
Target Commit Hash: 561c4b5ab189f20a8291049ee09444b51ee5f4ac

*(Note: Frozen tag commit `F` differs from code-complete commit `C` only in this header's Target Commit Hash line.)*

## 1. Problem Definition
VoxGuard monitors autonomous lending voice agents for regulatory compliance in real-time. It ingests call events (turns, tool calls, transfers), validates against a 26-rule policy pack (13 P0 + 13 P1), and emits redacted findings with three-valued verdicts (PASS/INDETERMINATE/VIOLATION). Rules cover AI disclosure, recording notice, verification before disclosure, PII protection, threat/abuse detection, payment grounding, DNC respect, call frequency caps, and agent loop detection.

## 2. Solution Approach with Use Case
Deterministic streaming pipeline: events validated → routed by customer_id (Blake2b) to shard workers → per-call streaming auditor with reorder buffer (64 events, 30s) and TTL eviction (60s) → rule evaluation via compiled expression AST (no eval) → SQLite WAL sink with idempotent upserts. Cross-call rules (DNC, frequency) evaluated at watermark on sorted call_started timestamps. Reference oracle provides equivalence testing against streaming engine.

## 3. User Interface Design
CLI-only interface. Commands: `voxguard gen` (synthetic data), `voxguard audit` (file/dir audit), `voxguard eval` (quality metrics with Wilson 95% CI), `voxguard check-invariants` (INV-01..15 status), `voxguard bench` (throughput/latency/quality/chaos/memory/profiling), `voxguard demo` (end-to-end). Outputs: SQLite DB, JSON metrics, console summary tables.

## 4. System Architecture & Technical Approach
Sharded streaming pipeline: Blake2b hash routing → MP workers with bounded queues → StreamingAuditor (reorder buffer, TTL, S0 emission) → 26 rules (7 templates) via compiled ExprNode AST → 15 detectors (7 structural + 8 lexical with 13 JSON lexicons) → SQLite WAL sink (idempotent PK). CrossCallEvaluator for R-031/R-034/R-043/R-051 at watermark. Reference oracle for equivalence tests.

## 5. Invariants, Concurrency & Edge Conditions
15 invariants verified: INV-01 determinism, INV-02 order independence (permutations within window), INV-03 idempotence (duplicates), INV-04 fail-closed on drops (obligations→INDETERMINATE, presence→VIOLATION), INV-05 no PII leak (redact() at match creation), INV-06/10 pack hash in findings/verdicts, INV-07 redelivery idempotent (INSERT OR IGNORE), INV-08 cross-call order independence (watermark), INV-09 TTL eviction, INV-11 evidence redaction (redact() at Finding.create), INV-12 S0 emission on violating event, INV-13/14/15 adversarial tests (obfuscation, prompt injection, ReDoS). All 196 tests pass.

## 6. Empirical Benchmarks & Performance Metrics
100K calls (1M events): 4 shards = 8,475 calls/sec (7,306× headroom vs 100K/day target). Latency p99: 0.89ms in-process, 4.5ms end-to-end (4 shards). Quality (68 handwritten): macro F1=0.613, micro F1=0.972. Chaos: duplicates/reorder 0% impact, drops cause proportional call loss. Memory: 8.7 KB/call, 87 MB at 10K concurrent. Profiling: top hotspot process_event (42µs/call).

## 7. Trade-Off Analysis & Scalability Limits
Lexical detectors not robust to homoglyph/zero-width obfuscation (graceful degradation, no crash). No ML tier – deterministic only. No hot reload – restart required. No HTTP server (CLI only). SQLite single-writer limits horizontal scaling. Hinglish lexicons limited (~50 terms vs 500 English). No durable ingest log (in-memory queues). No drift detection or review queue. Single-node only; horizontal scaling requires PostgreSQL + Redis queue.

## 8. AI Assistance Audit Log
AI-generated code reviewed for: reorder buffer (gap handling), amount extractor (Indian/Western forms), timezone handling (zoneinfo DST), cross-call watermark (sorted call_started). Hypothesis property tests at max_examples=1000 found no defects. Mutation testing: broke 3 rules (R-010, R-042, R-051), tests caught all. No AI-caused defects found in production code paths.
