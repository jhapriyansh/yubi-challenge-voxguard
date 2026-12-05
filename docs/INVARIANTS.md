# VoxGuard Invariants

Complete list of invariants (INV-01 through INV-15) with test commands and status.

## Invariant Table

| ID | Name | Description | Test Command | Status |
|----|------|-------------|--------------|--------|
| INV-01 | Determinism | Same input events → same findings/verdicts regardless of shard count or arrival order | `make test INV-01` | ✅ |
| INV-02 | Order Independence | Permutations within reorder window produce identical verdicts | `make test INV-02` | ✅ |
| INV-03 | Idempotence | Duplicate events do not change output | `make test INV-03` | ✅ |
| INV-04 | Fail-Closed on Drops | Dropped events → obligations INDETERMINATE, presence rules VIOLATION | `make test INV-04` | ✅ |
| INV-05 | No PII Leak | All finding evidence redacted per INV-11 | `make test INV-05` | ✅ |
| INV-06 | Pack Hash | Every finding/verdict records policy pack SHA-256 | `make test INV-06` | ✅ |
| INV-07 | Redelivery Idempotency | Duplicate event delivery is a no-op at sink | `make test INV-07` | ✅ |
| INV-08 | Cross-Call Order Independence | Cross-call rules evaluated at watermark on sorted call_started | `make test INV-08` | ✅ |
| INV-09 | TTL Eviction | Stale call state evicted, obligations INDETERMINATE | `make test INV-09` | ✅ |
| INV-10 | Pack Hash in Findings | Every Finding records pack_hash | `make test INV-10` | ✅ |
| INV-11 | Evidence Redaction | Finding.evidence scrubbed through redact() | `make test INV-11` | ✅ |
| INV-12 | S0 Emission | S0 findings emitted on violating event index | `make test INV-12` | ✅ |
| INV-13 | Obfuscation Invariance | Obfuscation operators don't change detection | `make test INV-13` | ✅ |
| INV-14 | Prompt Injection Inertness | Prompt injection transcripts don't trigger false violations | `make test INV-14` | ✅ |
| INV-15 | ReDoS Linear Time | Long repeated strings processed in linear time | `make test INV-15` | ✅ |

## Running Invariant Checks

```bash
# Run all invariant tests
make test-invariants

# Or run specific invariant
make test INV-01
make test INV-02
# ... etc

# Print invariant status table
voxguard check-invariants
```

## CLI Command

```bash
voxguard check-invariants
```

Outputs a table with all 15 invariants, their test names, and pass/fail status.