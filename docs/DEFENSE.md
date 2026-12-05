# VoxGuard Defense Document

Anticipated questions with crisp answers, plus drills for modified constraints.

---

## Anticipated Questions

### Q: Why deterministic regex/lexicon instead of ML classifiers?
**A**: Three reasons: (1) **Auditability** – every match traces to a specific lexicon entry; (2) **Determinism** – same input always produces same output (INV-01); (3) **Fail-closed** – regex either matches or doesn't, no probability thresholds that could flip. ML introduces calibration drift, adversarial examples, and non-determinism. We accept lower recall on obfuscated input (documented in LIMITATIONS.md) for guaranteed precision and auditability.

### Q: Why three-valued verdicts (PASS/INDETERMINATE/VIOLATION)?
**A**: Binary PASS/FAIL loses information when evidence is incomplete. **INDETERMINATE** means "obligation deadline not met but trace incomplete" – fail-closed for obligations (never PASS), but presence rules stay VIOLATION if evidence exists. This prevents silent passes on dropped events (INV-04).

### Q: Why Blake2b for shard routing instead of consistent hashing?
**A**: Blake2b is fast (faster than MD5), cryptographically stable (no hash randomization across Python runs), and uniform. `int.from_bytes(blake2b(customer_id, 8).digest(), "big") % N` gives deterministic, uniform shard assignment with no external dependencies.

### Q: Why SQLite WAL instead of PostgreSQL?
**A**: Zero-configuration, single-file, ACID, WAL mode supports concurrent readers + single writer. Sufficient for single-node scale (tested 5K events/sec on 4 shards). PostgreSQL adds operational complexity (deployment, connections, migrations) not needed for the target scale (100K calls/day = 1.16 calls/sec avg).

### Q: Why no hot reload of policy packs?
**A**: Policy changes are infrequent (quarterly regulatory updates). Hot reload adds complexity (versioned state, in-flight call handling, audit trail). Restart is acceptable for compliance systems. Pack SHA-256 changes on any modification, ensuring findings are traceable to exact pack version.

### Q: Why custom expression parser instead of Python eval?
**A**: Security. `eval` allows arbitrary code execution. Our parser supports only safe operations: attribute access (`state.verified`), comparisons, logical ops, arithmetic. No function calls, imports, or attribute mutation. Compiles to immutable AST with zero runtime parsing overhead.

### Q: How do you handle time zones and DST?
**A**: Customer's IANA time zone from `call_started.customer_tz`. Uses `zoneinfo` (stdlib) for all conversions. DST transitions handled by zoneinfo database. Calling hours checked in customer's local time at `call_started` instant. No wall-clock time in logic – `Clock` abstraction injects time for determinism.

### Q: Why frozen dataclasses with slots everywhere?
**A**: (1) **Memory** – ~50% reduction vs regular classes at 10K concurrent calls; (2) **Immutability** – prevents accidental state mutation in streaming engine; (3) **Performance** – faster attribute access, no `__dict__` allocation; (4) **Correctness** – prevents bugs where handler mutates shared state.

### Q: What happens if the reorder buffer overflows?
**A**: Configurable `max_events` (default 64) and `max_wait_seconds` (default 30). On overflow: oldest events flushed as "late" (reported as integrity issue, call marked degraded), new event enqueued. Degraded calls have obligations marked INDETERMINATE, presence rules still VIOLATION if evidence exists.

### Q: How do you guarantee no PII leaks in findings?
**A**: `Finding.create()` enforces INV-11: every `evidence` string passes through `redact()` which detects and masks PAN (Luhn), Aadhaar (Verhoeff), card, OTP. Redaction preserves context (surrounding 32 chars) for auditability. Unit tests verify no generated Luhn card leaks (`test_redact_never_leaks_generated_luhn_card`).

### Q: What is the performance at 100K calls/day?
**A**: 1.16 calls/sec average, 46 events/sec, 460 events/sec at 10× peak. Benchmarked on MacBook Pro M2: 4 shards process 100K synthetic calls in ~20s (5K events/sec end-to-end). In-process latency p99 < 1ms; end-to-end p99 < 50ms at 4 shards.

### Q: Why no Kubernetes/horizontal scaling?
**A**: Target scale (100K calls/day) fits single node. Horizontal scaling adds: distributed queue (Kafka/Redis), distributed DB (PostgreSQL/Cassandra), consensus (Raft), observability stack. Not justified for current scale. Architecture is partition-friendly (customer_id sharding) for future migration.

### Q: How do you handle exactly-once vs at-least-once?
**A**: At-least-once delivery with idempotent sink (INV-07). Findings PK `(call_id, rule_id, evidence_key)` with `INSERT OR IGNORE` makes redelivery a no-op. Dead letters logged for traceability. Exactly-once would require transactional outbox or two-phase commit – not needed at this scale.

### Q: Why 13 lexicons as JSON files instead of database?
**A**: Version-controlled, diffable, reviewable in PRs. No runtime DB dependency. Lexicons loaded once at startup, compiled to regex patterns. Easy to audit: `git diff` shows exact term changes. No runtime schema migrations.

### Q: What about Hinglish detection quality?
**A**: Lexicons cover ~50 terms per category (vs ~500 English). Native speaker review needed for production. Amount extraction handles Indian formats (lakh, crore, spoken words). Hinglish detection is a baseline – human review recommended for high-stakes deployment.

### Q: How do you test against the frozen handwritten set?
**A**: 68 calls frozen at commit 89def0c (D-033). Never modified. `voxguard eval` runs on this set + synthetic f4/f5 + hard negatives. Oracle equivalence tests compare streaming engine vs reference oracle on all fixtures. Known discrepancies documented (streaming stricter on obligations).

---

## Modified Constraint Drills

### Halve the latency budget (p99 < 25ms)
1. **Batch events** in shard workers (accumulate 10-50ms before DB write).
2. **Async DB writes** with connection pool (currently sync per event).
3. **Reduce reorder window** from 64/30s to 32/15s (trade recall for latency).
4. **Compile regex to bytecode** with `re2` or `regex` module (optional dependency).
5. **Profile** with `voxguard bench` – target top 3 hotspots (likely regex matching, JSON serialization).

### 10× volume (1M calls/day = 11.6 calls/sec avg)
1. **Migrate to PostgreSQL** – connection pooling, async writes, partitioning by date.
2. **Add Redis queue** between ingest and shards – decouple ingest from processing.
3. **Horizontal sharding** – consistent hashing on customer_id, add shard nodes.
4. **Async HTTP ingest** – FastAPI + uvicorn workers, replace CLI ingest.
5. **Metrics/alerting** – Prometheus + Grafana, p99 latency alerts.

### Add a new rule live (YAML edit → lint → hot reload < 2 min)
1. **Edit YAML** – add rule to `lending_voice_v1.yaml`.
2. **Lint** – `voxguard policy-lint` (sub-second).
3. **Hot reload** – requires T-070 (HTTP server + `/admin/reload` endpoint). Current: restart process (~5s).
4. **Drill**: Add R-055 (agent must confirm callback number), lint passes, restart, `voxguard eval` shows new rule in metrics.

### New language (e.g., Tamil)
1. **Add lexicons** – `lexicons/threat_ta.json`, `abuse_ta.json`, etc. (translate English terms).
2. **Extend amount parser** – add Tamil number words to `text/_number_words.py`.
3. **Update normalizer** – ensure Tamil script normalization (NFC, indic-specific).
4. **Test** – generate Hinglish→Tamil mixed scenarios, run `voxguard eval`.
5. **No code changes** – detectors are language-agnostic given lexicons.

### New tool added to agent (e.g., `schedule_callback`)
1. **Update policy YAML** – add tool to `tool_guard` rules if sensitive.
2. **Add structural detector** if tool args need PII check (`pii_tool_args`).
3. **Update evaluator** – `handle_tool_call`/`handle_tool_result` already generic.
4. **Test** – add fixture with `schedule_callback` call/result.

### Switch delivery from at-least-once to exactly-once
1. **Transactional outbox** – write events + findings in single DB transaction.
2. **Idempotency keys** – client generates UUID per event, server deduplicates.
3. **Two-phase commit** – if using external queue (Kafka), use transactions.
4. **Trade-off**: Higher latency, more complexity. Current idempotent sink is sufficient for compliance audit trail.

### Add LLM judge safely
1. **Async, best-effort** – LLM runs in separate process, never blocks streaming.
2. **Confidence threshold** – only emit LLM findings if confidence > 0.9.
3. **Human review queue** – LLM findings flagged `tier: "llm"`, `confidence: 0.x`, routed to review.
4. **Audit trail** – every LLM finding includes prompt, response, model version, temperature.
5. **Kill switch** – env var `VOXGUARD_LLM_ENABLED=false` disables entirely.

### Changed calling hours (e.g., 9-17 instead of 8-19)
1. **Edit YAML** – change `calling_hours_start: 9`, `calling_hours_end: 17` in defaults.
2. **Lint** – `voxguard policy-lint` validates.
3. **No code changes** – `R-024 CALL_TIMING` reads from pack defaults.
4. **Test** – `voxguard eval` shows updated metrics on `R-024`.