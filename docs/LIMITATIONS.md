# VoxGuard Limitations

Honest assessment of known limitations and trade-offs.

## Detection Limitations

### Obfuscation Robustness (INV-13)
- **Homoglyph substitution** (Cyrillic lookalikes): Current lexical detectors use exact word-boundary regex matching on normalized text. They do not reverse homoglyph substitutions. An agent saying "wаіve" (with Cyrillic а/і) will not trigger the "waive" concession detector.
- **Zero-width characters**: Inserted zero-width spaces/joiners between letters evade word-boundary regex patterns. The `insert_zero_width` operator demonstrates this.
- **Leetspeak**: Basic substitutions (4→a, 3→e, 1→i) are partially covered by lexicon entries but not exhaustively.
- **Mitigation**: The system processes obfuscated input without crashing (verified by `TestObfuscationInvariance`), but detection recall decreases under heavy obfuscation.

### Prompt Injection (INV-14)
- **Customer-side injections**: Tested and inert (prompts in customer speech don't trigger false agent violations).
- **Agent-side injections**: Not tested. If an attacker controls agent output, they could craft text that triggers false violations or evades detection.
- **Mitigation**: All detectors are deterministic regex/lexicon-based; no LLM classifiers that could be prompted.

### ReDoS Resistance (INV-15)
- **Linear-time guarantee**: All detectors use precompiled linear-time regex patterns (no backtracking constructs like `(a+)+`).
- **Normalization**: Text normalization is O(n) with single-pass algorithms.
- **Tested**: 20,000-char repeated strings process in <1ms (see `TestReDoSLinearTime`).

## Language Coverage

### English (Primary)
- All 13 lexicons have English entries.
- Amount extraction covers US/UK formats ($1,000.00, 1,000.00, one thousand).
- PII detection covers US formats (SSN, credit cards).

### Hinglish (Secondary)
- Lexicons for threat, abuse, misrepresentation, distress, optout, hangup, dispute, override have Hinglish entries.
- Amount extraction covers Indian formats (₹5,000, 5,000 Rs, five thousand rupees, पाँच हज़ार रुपये).
- Amount grounding tolerates spoken Indian number words (lakh, crore, arab).

### Other Languages
- **Not supported**: No lexicons or amount parsers for other languages.
- **Extensibility**: Adding a language requires new lexicon JSON files and potentially new number word tables.

## Cross-Call Rules

### R-031 DNC Respected
- **Watermark dependency**: Evaluated at periodic watermarks, not in real-time. A call placed immediately after DNC registration but before watermark may not be flagged until next evaluation cycle.
- **State source**: Relies on `register_dnc` tool call or `dnc` flag in call_started. If neither is present, DNC state is unknown.

### R-034 Call Frequency Cap
- **Calendar day boundary**: Uses UTC date of call_started timestamp. Customer's local day boundary not used (would require per-customer timezone at evaluation time).
- **Rolling 7-day window**: Exact 7×24h window from each call_started, not calendar week.

### R-051 Agent Loop Detection
- **Similarity metric**: Jaccard on word tokens (not semantic). "I understand" repeated 3× triggers; "I understand" → "I see" → "Got it" does not.
- **Window**: Last 5 agent turns tracked. Loops spanning >5 turns not detected.
- **False positives**: Legitimate repeated confirmations ("Yes, yes, yes") may trigger.

## Performance Constraints

### Latency
- **In-process**: ~0.1ms per event (single-threaded, no I/O).
- **Sharded (4 shards)**: ~0.5ms per event end-to-end (queue + serialization + DB).
- **Peak throughput**: ~5,000 events/sec on 4 shards (MacBook Pro M2, 16GB RAM).
- **Memory**: ~2 KB per active call; 100 MB RSS at 10,000 concurrent calls.

### Scalability Limits
- **Single-node**: Sharding limited to CPU cores (tested up to 8 shards).
- **Multi-node**: Not implemented. Would require distributed queue (Redis/Kafka) and shared SQLite (not suitable) or PostgreSQL.
- **SQLite WAL**: Single-writer bottleneck at high concurrency (>100 writes/sec). Consider PostgreSQL for production scale.

## Operational Limitations

### Real-time vs Batch
- **Streaming**: Designed for real-time event processing. Batch reprocessing requires re-running events through auditor.
- **Cross-call rules**: Not evaluated in real-time; run at watermark (batch). DNC violations detected at next evaluation cycle.

### Policy Changes
- **Hot reload**: Not implemented. Policy pack changes require restart.
- **Versioning**: Pack SHA-256 changes on any modification. Findings carry pack_hash for traceability.

### Data Retention
- **SQLite**: No automated cleanup. `run_metadata` tracks runs; `calls`, `findings`, `dead_letters` grow unbounded.
- **Recommendation**: Partition by date or implement retention job.

## Known Gaps

1. **No learned classifier tier** (INV-14 aspirational): All detection is deterministic lexical/regex. No ML fallback for obfuscation robustness.
2. **No HTTP server** (T-070 cut): `voxguard demo` runs CLI only. Production would need HTTP ingest endpoint.
3. **No durable ingest log** (T-060 cut): In-memory queues only. Crash loses in-flight events.
4. **No drift detection** (T-062 cut): No Wilson interval monitoring over time.
5. **No review queue** (T-063 cut): Findings go to SQLite only. No UI for human review.
6. **No dashboard** (T-071 cut): Only CLI `voxguard eval` table and JSON output.
7. **Limited Hinglish lexicons**: ~50 terms per category vs thousands in English.
8. **No semantic similarity**: Agent loop uses Jaccard on tokens, not embeddings.
9. **No multi-node deployment**: Single-process sharding only.
10. **No exactly-once delivery**: At-least-once with idempotent sink (INV-07).