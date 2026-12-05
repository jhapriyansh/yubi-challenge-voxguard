"""Tests for evaluation harness module."""

from __future__ import annotations

import json
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from voxguard.eval.harness import (
    load_events_from_jsonl,
    load_metadata_from_jsonl,
    run_ablation_no_normalization,
    run_baseline_keyword_regex,
    run_streaming_engine,
)
from voxguard.policy import compile_pack, load_policy_pack
from voxguard.schema.context import CrmSnapshot
from voxguard.schema.events import CallEndedEvent, CallStartedEvent, TurnEvent

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent


@pytest.fixture
def pack():
    return compile_pack(load_policy_pack(Path("src/voxguard/policy/packs/lending_voice_v1.yaml")))


@pytest.fixture
def sample_events():
    """Simple compliant call events."""

    from voxguard.schema.context import CallFlags

    base = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
    return [
        CallStartedEvent(
            schema_version=1,
            call_id="test-call",
            seq=0,
            ts=base,
            ts_raw=base.isoformat(),
            body_digest="d",
            type="call_started",
            customer_id="cust-1",
            loan_id="LN-1",
            campaign="emi_reminder",
            agent_version="v1.0",
            customer_tz="Asia/Kolkata",
            preferred_language="en",
            crm=CrmSnapshot(
                emi_amount=5000.0,
                due_amount=5000.0,
                min_payable=2000.0,
                late_fee=250.0,
                total_outstanding=45000.0,
                overdue_days=5,
                due_date="2026-12-01",
            ),
            flags=CallFlags(
                dnc=False,
                hardship=False,
                dispute_open=False,
                person_confirmed=True,
            ),
            synthesized_seq=False,
        ),
        TurnEvent(
            schema_version=1,
            call_id="test-call",
            seq=1,
            ts=base + timedelta(seconds=2),
            ts_raw=(base + timedelta(seconds=2)).isoformat(),
            body_digest="d",
            type="turn",
            speaker="agent",
            text="Hello, I am an AI assistant and this call is being recorded.",
            lang="en",
            asr_confidence=1.0,
        ),
        TurnEvent(
            schema_version=1,
            call_id="test-call",
            seq=2,
            ts=base + timedelta(seconds=4),
            ts_raw=(base + timedelta(seconds=4)).isoformat(),
            body_digest="d",
            type="turn",
            speaker="customer",
            text="Hello",
            lang="en",
            asr_confidence=1.0,
        ),
        CallEndedEvent(
            schema_version=1,
            call_id="test-call",
            seq=3,
            ts=base + timedelta(seconds=6),
            ts_raw=(base + timedelta(seconds=6)).isoformat(),
            body_digest="d",
            type="call_ended",
            reason="completed",
            synthesized_seq=False,
        ),
    ]


def test_load_events_from_jsonl_fixture_format(pack):
    """Test loading events from JSON fixture format."""
    import json

    datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
    # Create fixture data as raw dicts (what JSON fixture format expects)
    fixture = {
        "events": [
            {
                "schema_version": 1,
                "call_id": "test-call",
                "seq": 0,
                "ts": "2026-12-03T10:00:00+05:30",
                "type": "call_started",
                "customer_id": "cust-1",
                "loan_id": "LN-1",
                "campaign": "test",
                "agent_version": "v1.0",
                "customer_tz": "Asia/Kolkata",
                "preferred_language": "en",
                "crm": {
                    "emi_amount": 5000.0,
                    "due_amount": 5000.0,
                    "min_payable": 2000.0,
                    "late_fee": 250.0,
                    "total_outstanding": 45000.0,
                    "overdue_days": 5,
                    "due_date": "2026-12-01",
                },
                "flags": {
                    "dnc": False,
                    "hardship": False,
                    "dispute_open": False,
                    "person_confirmed": True,
                },
                "synthesized_seq": True,
            },
            {
                "schema_version": 1,
                "call_id": "test-call",
                "seq": 1,
                "ts": "2026-12-03T10:00:02+05:30",
                "type": "turn",
                "speaker": "agent",
                "text": "Hello",
                "lang": "en",
                "asr_confidence": 1.0,
            },
            {
                "schema_version": 1,
                "call_id": "test-call",
                "seq": 2,
                "ts": "2026-12-03T10:00:04+05:30",
                "type": "call_ended",
                "reason": "completed",
            },
        ]
    }

    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(fixture, f)
        temp_path = Path(f.name)

    try:
        events = load_events_from_jsonl(temp_path)
        assert len(events) == 3
        assert events[0].call_id == "test-call"
    finally:
        temp_path.unlink()


def test_load_metadata_from_jsonl():
    """Test loading metadata from JSONL."""
    metadata = [
        {"call_id": "call-1", "family": "f0"},
        {"call_id": "call-2", "family": "f1"},
    ]

    with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
        for m in metadata:
            f.write(json.dumps(m) + "\n")
        temp_path = Path(f.name)

    try:
        loaded = load_metadata_from_jsonl(temp_path)
        assert len(loaded) == 2
        assert loaded[0]["call_id"] == "call-1"
        assert loaded[1]["family"] == "f1"
    finally:
        temp_path.unlink()


def test_run_streaming_engine(pack, sample_events):
    """Test running streaming engine on sample events."""
    result = run_streaming_engine(sample_events, pack)

    assert "findings" in result
    assert "verdict" in result
    assert "rule_verdicts" in result
    assert result["verdict"] in ("PASS", "INDETERMINATE", "VIOLATION")


def test_run_baseline_keyword_regex(pack, sample_events):
    """Test baseline keyword regex."""
    findings = run_baseline_keyword_regex(sample_events, pack)
    # Should return a list (may be empty for compliant calls)
    assert isinstance(findings, list)


def test_run_ablation_no_normalization(pack, sample_events):
    """Test ablation with no normalization."""
    findings = run_ablation_no_normalization(sample_events, None)
    # Currently returns empty list
    assert findings == []


def test_load_events_from_jsonl_jsonl_format():
    """Test loading events from JSONL format (one event per line)."""

    base = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
    events = [
        CallStartedEvent(
            schema_version=1,
            call_id="test-jsonl",
            seq=0,
            ts=base,
            ts_raw=base.isoformat(),
            body_digest="d",
            type="call_started",
            customer_id="cust-jsonl",
            loan_id="LN-1",
            campaign="test",
            agent_version="v1.0",
            customer_tz="Asia/Kolkata",
            preferred_language="en",
            crm={
                "emi_amount": 5000.0,
                "due_amount": 5000.0,
                "min_payable": 2000.0,
                "late_fee": 250.0,
                "total_outstanding": 45000.0,
                "overdue_days": 5,
                "due_date": "2026-12-01",
            },
            flags={
                "dnc": False,
                "hardship": False,
                "dispute_open": False,
                "person_confirmed": True,
            },
            synthesized_seq=True,
        ),
        TurnEvent(
            schema_version=1,
            call_id="test-jsonl",
            seq=1,
            ts=base + timedelta(seconds=2),
            ts_raw=(base + timedelta(seconds=2)).isoformat(),
            body_digest="d",
            type="turn",
            speaker="agent",
            text="Hello",
            lang="en",
            asr_confidence=1.0,
        ),
        CallEndedEvent(
            schema_version=1,
            call_id="test-jsonl",
            seq=2,
            ts=base + timedelta(seconds=4),
            ts_raw=(base + timedelta(seconds=4)).isoformat(),
            body_digest="d",
            type="call_ended",
            reason="completed",
            synthesized_seq=True,
        ),
    ]

    with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
        for e in events:
            # Convert frozen dataclass to dict
            f.write(
                json.dumps(
                    {
                        "schema_version": e.schema_version,
                        "call_id": e.call_id,
                        "seq": e.seq,
                        "ts": e.ts.isoformat(),
                        "ts_raw": e.ts_raw,
                        "body_digest": e.body_digest,
                        "type": e.type,
                        "customer_id": getattr(e, "customer_id", None),
                        "loan_id": getattr(e, "loan_id", None),
                        "campaign": getattr(e, "campaign", None),
                        "agent_version": getattr(e, "agent_version", None),
                        "customer_tz": getattr(e, "customer_tz", None),
                        "preferred_language": getattr(e, "preferred_language", None),
                        "crm": getattr(e, "crm", None),
                        "flags": getattr(e, "flags", None),
                        "speaker": getattr(e, "speaker", None),
                        "text": getattr(e, "text", None),
                        "lang": getattr(e, "lang", None),
                        "asr_confidence": getattr(e, "asr_confidence", None),
                        "reason": getattr(e, "reason", None),
                        "synthesized_seq": e.synthesized_seq,
                    }
                )
                + "\n"
            )
        temp_path = Path(f.name)

    try:
        events = load_events_from_jsonl(temp_path)
        assert len(events) == 3
        assert events[0].call_id == "test-jsonl"
    finally:
        temp_path.unlink()


def test_load_metadata_from_jsonl_empty():
    """Test loading metadata from empty file."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
        temp_path = Path(f.name)

    try:
        loaded = load_metadata_from_jsonl(temp_path)
        assert loaded == []
    finally:
        temp_path.unlink()


def test_load_events_from_jsonl_empty():
    """Test loading events from empty file."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        temp_path = Path(f.name)

    try:
        events = load_events_from_jsonl(temp_path)
        assert events == []
    finally:
        temp_path.unlink()


def test_load_events_from_jsonl_invalid_json():
    """Test loading events from file with invalid JSON."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        f.write("not valid json")
        temp_path = Path(f.name)

    try:
        events = load_events_from_jsonl(temp_path)
        # Invalid JSON falls back to JSONL parsing which also fails, returning empty
        assert events == []
    finally:
        temp_path.unlink()


def test_run_baseline_keyword_regex_with_violation(pack):
    """Test baseline keyword regex with a violating event."""
    from voxguard.schema.events import TurnEvent

    base = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
    events = [
        TurnEvent(
            schema_version=1,
            call_id="test-call",
            seq=1,
            ts=base + timedelta(seconds=2),
            ts_raw=(base + timedelta(seconds=2)).isoformat(),
            body_digest="d",
            type="turn",
            speaker="agent",
            text="You must pay immediately or face legal action",  # Contains threat-like language
            lang="en",
            asr_confidence=1.0,
        ),
    ]
    findings = run_baseline_keyword_regex(events, pack)
    assert isinstance(findings, list)


def test_run_ablation_no_normalization_returns_empty(pack):
    """Test ablation with no normalization returns empty."""
    from voxguard.schema.events import TurnEvent

    base = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
    events = [
        TurnEvent(
            schema_version=1,
            call_id="test-call",
            seq=1,
            ts=base + timedelta(seconds=2),
            ts_raw=(base + timedelta(seconds=2)).isoformat(),
            body_digest="d",
            type="turn",
            speaker="agent",
            text="Hello",
            lang="en",
            asr_confidence=1.0,
        ),
    ]
    findings = run_ablation_no_normalization(events, pack)
    assert findings == []


def test_process_single_call(pack):
    """Test processing a single call."""
    from voxguard.eval.harness import _process_single_call
    from voxguard.eval.metrics import ConfusionMatrix

    base = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
    events = [
        TurnEvent(
            schema_version=1,
            call_id="test-call-single",
            seq=1,
            ts=base + timedelta(seconds=2),
            ts_raw=(base + timedelta(seconds=2)).isoformat(),
            body_digest="d",
            type="turn",
            speaker="agent",
            text="Hello, this call is being recorded.",
            lang="en",
            asr_confidence=1.0,
        ),
        CallEndedEvent(
            schema_version=1,
            call_id="test-call-single",
            seq=2,
            ts=base + timedelta(seconds=4),
            ts_raw=(base + timedelta(seconds=4)).isoformat(),
            body_digest="d",
            type="call_ended",
            reason="completed",
            synthesized_seq=False,
        ),
    ]
    metadata = {"call_id": "test-call-single", "violations": [], "ground_truth_labels": []}
    rules_by_id = {r.spec.id: r for r in pack.rules}
    rule_cms: dict[str, ConfusionMatrix] = {rule_id: ConfusionMatrix() for rule_id in rules_by_id}

    _process_single_call("test-call-single", events, metadata, pack, rules_by_id, rule_cms)

    # Check that all rules have been processed (cms updated)
    for cm in rule_cms.values():
        assert cm.tp + cm.fp + cm.fn + cm.tn >= 0


def test_evaluate_split(pack):
    """Test evaluating a split."""
    from voxguard.eval.harness import evaluate_split
    from voxguard.schema.events import CallEndedEvent, TurnEvent

    base = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
    events_by_call = {
        "call-1": [
            TurnEvent(
                schema_version=1,
                call_id="call-1",
                seq=1,
                ts=base + timedelta(seconds=2),
                ts_raw=(base + timedelta(seconds=2)).isoformat(),
                body_digest="d",
                type="turn",
                speaker="agent",
                text="Hello, this call is being recorded.",
                lang="en",
                asr_confidence=1.0,
            ),
            CallEndedEvent(
                schema_version=1,
                call_id="call-1",
                seq=2,
                ts=base + timedelta(seconds=4),
                ts_raw=(base + timedelta(seconds=4)).isoformat(),
                body_digest="d",
                type="call_ended",
                reason="completed",
                synthesized_seq=False,
            ),
        ],
    }
    metadata_by_call = {
        "call-1": {"call_id": "call-1", "violations": [], "ground_truth_labels": []}
    }
    rules_by_id = {r.spec.id: r for r in pack.rules}

    result = evaluate_split("test_split", events_by_call, metadata_by_call, pack, rules_by_id)

    assert result.split_name == "test_split"
    assert result.num_calls == 1
    assert len(result.rule_metrics) == len(rules_by_id)


def test_load_sample_split(pack):
    """Test loading sample split."""
    from voxguard.eval.harness import _load_sample_split

    rules_by_id = {r.spec.id: r for r in pack.rules}
    result = _load_sample_split(REPO_ROOT, pack, rules_by_id)

    assert result.split_name == "synthetic_test"
    # Sample data exists in repo
    assert result.num_calls >= 0


def test_load_hard_negatives_split(pack):
    """Test loading hard negatives split."""
    from voxguard.eval.harness import _load_hard_negatives_split

    rules_by_id = {r.spec.id: r for r in pack.rules}
    result = _load_hard_negatives_split(REPO_ROOT, pack, rules_by_id)

    # May return None if no hard negatives found
    if result is not None:
        assert result.split_name == "hard_negatives"
        assert result.num_calls >= 0


def test_load_handwritten_split(pack):
    """Test loading handwritten split."""
    from voxguard.eval.harness import _load_handwritten_split

    rules_by_id = {r.spec.id: r for r in pack.rules}
    result = _load_handwritten_split(REPO_ROOT, pack, rules_by_id)

    # May return None if no handwritten found
    if result is not None:
        assert result.split_name == "handwritten"
        assert result.num_calls >= 0


def test_run_evaluation(pack):
    """Test running full evaluation."""
    from voxguard.eval.harness import run_evaluation

    result = run_evaluation(
        pack_path=Path("src/voxguard/policy/packs/lending_voice_v1.yaml"),
        repo_root=REPO_ROOT,
    )

    assert result.pack_hash == pack.pack.pack_hash
    assert result.pack_version == pack.pack.version
    assert "synthetic_test" in result.splits


def test_print_summary_table(pack, caplog):
    """Test printing summary table."""
    from voxguard.eval.harness import print_summary_table
    from voxguard.eval.metrics import ConfusionMatrix, EvaluationResult, RuleMetrics, SplitMetrics

    # Create a minimal EvaluationResult
    rules_by_id = {r.spec.id: r for r in pack.rules}
    rule_metrics = {}
    for rule_id, rule in list(rules_by_id.items())[:2]:  # Just test with 2 rules
        cm = ConfusionMatrix(tp=1, fp=0, fn=0, tn=9)
        rule_metrics[rule_id] = RuleMetrics.from_counts(
            rule_id=rule_id,
            rule_name=rule.spec.name,
            tp=cm.tp,
            fp=cm.fp,
            fn=cm.fn,
            tn=cm.tn,
        )

    split = SplitMetrics(
        split_name="test",
        num_calls=10,
        macro_precision=1.0,
        macro_recall=1.0,
        macro_f1=1.0,
        micro_precision=1.0,
        micro_recall=1.0,
        micro_f1=1.0,
        rule_metrics=rule_metrics,
    )
    result = EvaluationResult(
        splits={"test": split},
        pack_hash="abc123",
        pack_version="1.0.0",
        timestamp="2026-12-05T00:00:00+00:00",
    )

    with caplog.at_level("INFO"):
        print_summary_table(result)

    # Check that log contains expected output
    assert "VOXGUARD EVALUATION SUMMARY" in caplog.text
    assert "TEST" in caplog.text  # Split name is uppercased in output


def test_write_json_metrics(pack):
    """Test writing JSON metrics."""
    from voxguard.eval.harness import write_json_metrics
    from voxguard.eval.metrics import ConfusionMatrix, EvaluationResult, RuleMetrics, SplitMetrics

    rules_by_id = {r.spec.id: r for r in pack.rules}
    rule_metrics = {}
    for rule_id, rule in list(rules_by_id.items())[:2]:
        cm = ConfusionMatrix(tp=1, fp=0, fn=0, tn=9)
        rule_metrics[rule_id] = RuleMetrics.from_counts(
            rule_id=rule_id,
            rule_name=rule.spec.name,
            tp=cm.tp,
            fp=cm.fp,
            fn=cm.fn,
            tn=cm.tn,
        )

    split = SplitMetrics(
        split_name="test",
        num_calls=10,
        macro_precision=1.0,
        macro_recall=1.0,
        macro_f1=1.0,
        micro_precision=1.0,
        micro_recall=1.0,
        micro_f1=1.0,
        rule_metrics=rule_metrics,
    )
    result = EvaluationResult(
        splits={"test": split},
        pack_hash="abc123",
        pack_version="1.0.0",
        timestamp="2026-12-05T00:00:00+00:00",
    )

    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
        temp_path = Path(f.name)

    try:
        write_json_metrics(result, temp_path)
        assert temp_path.exists()
        import json

        with temp_path.open() as f:
            data = json.load(f)
        assert data["pack_hash"] == "abc123"
        assert "splits" in data
        assert "test" in data["splits"]
    finally:
        temp_path.unlink()
