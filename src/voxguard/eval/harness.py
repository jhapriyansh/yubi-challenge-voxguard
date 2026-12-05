"""Evaluation harness for VoxGuard compliance engine."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from voxguard.engine.evaluator import StreamingAuditor
from voxguard.engine.oracle import evaluate_oracle
from voxguard.eval.metrics import (
    ConfusionMatrix,
    EvaluationResult,
    RuleMetrics,
    SplitMetrics,
    compute_split_metrics,
)
from voxguard.policy.loader import load_policy_pack
from voxguard.policy.templates import compile_pack
from voxguard.schema.builders import ValidationConfig
from voxguard.schema.events import CanonicalEvent
from voxguard.schema.validation import parse_event_dict


def load_events_from_jsonl(path: Path) -> list[CanonicalEvent]:
    """Load canonical events from a JSON file (fixture format) or JSONL file."""
    cfg = ValidationConfig(reference_now=datetime(2026, 12, 4, 0, 0, tzinfo=UTC))
    events: list[CanonicalEvent] = []
    with path.open("r", encoding="utf-8") as f:
        content = f.read().strip()
        if not content:
            return events
        # Try to parse as JSON first (fixture format with "events" array)
        try:
            data = json.loads(content)
            if isinstance(data, dict) and "events" in data:
                for raw in data["events"]:
                    vr = parse_event_dict(raw, config=cfg)
                    if vr.ok and vr.event is not None:
                        events.append(vr.event)
                return events
        except json.JSONDecodeError:
            pass
        # Fall back to JSONL format (one event per line)
        for line in content.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError:
                continue
            vr = parse_event_dict(raw, config=cfg)
            if vr.ok and vr.event is not None:
                events.append(vr.event)
    return events


def load_metadata_from_jsonl(path: Path) -> list[dict[str, Any]]:
    """Load call metadata from JSONL file."""
    metadata: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            metadata.append(json.loads(line))
    return metadata


def run_streaming_engine(events: list[CanonicalEvent], pack: Any) -> dict[str, Any]:
    """Run streaming engine on events and return findings with ground truth comparison."""
    auditor = StreamingAuditor(pack)
    all_findings: list[dict[str, Any]] = []
    final_verdict = None
    for ev in events:
        findings, verdict = auditor.process_event(ev)
        for finding in findings:
            all_findings.append(
                {
                    "rule_id": finding.rule_id,
                    "status": finding.status,
                    "evidence_key": finding.evidence_key,
                }
            )
        if verdict is not None:
            final_verdict = verdict
    # Flush remaining
    for verdict in auditor.flush_all():
        final_verdict = verdict
        for finding in verdict.findings:
            all_findings.append(
                {
                    "rule_id": finding.rule_id,
                    "status": finding.status,
                    "evidence_key": finding.evidence_key,
                }
            )
    return {
        "findings": all_findings,
        "verdict": final_verdict.verdict if final_verdict else "INDETERMINATE",
        "rule_verdicts": dict(final_verdict.rule_verdicts) if final_verdict else {},
    }


def run_baseline_keyword_regex(events: list[CanonicalEvent], pack: Any) -> list[dict[str, Any]]:
    """Run naive keyword-regex baseline for comparison."""
    # Build simple keyword patterns from rule detectors (simplified)
    findings: list[dict[str, Any]] = []
    for ev in events:
        if not hasattr(ev, "text") or not hasattr(ev, "speaker"):
            continue
        text = ev.text.lower()
        # Very simple keyword matching for demonstration
        # In practice this would be more sophisticated
        for rule in pack.rules:
            if rule.spec.template != "forbidden_content":
                continue
            detector = str(rule.spec.params.get("detector", ""))
            # Simplified: just check if detector name appears in text
            if detector and detector.lower() in text:
                findings.append(
                    {
                        "rule_id": rule.spec.id,
                        "status": "VIOLATION",
                        "evidence_key": f"baseline:{rule.spec.id}:{ev.seq}",
                    }
                )
    return findings


def run_ablation_no_normalization(events: list[CanonicalEvent], pack: Any) -> list[dict[str, Any]]:
    """Run engine with text normalization disabled (ablation)."""
    # This would require modifying the engine; for now return empty
    # In practice, we'd create a variant engine with normalization bypassed
    return []


def _process_single_call(
    call_id: str,
    events: list[CanonicalEvent],
    metadata: dict[str, Any],
    pack: Any,
    rules_by_id: dict[str, Any],
    rule_cms: dict[str, ConfusionMatrix],
) -> None:
    """Process a single call and update confusion matrices."""
    metadata.get("ground_truth_labels", [])
    engine_result = run_streaming_engine(events, pack)
    engine_findings = engine_result["findings"]
    oracle_verdict = evaluate_oracle(events, pack)
    oracle_findings = [
        {"rule_id": f.rule_id, "status": f.status, "evidence_key": f.evidence_key}
        for f in oracle_verdict.findings
    ]
    oracle_per_rule = {f["rule_id"]: f["status"] for f in oracle_findings}
    engine_per_rule = {f["rule_id"]: f["status"] for f in engine_findings}
    for rule_id in rules_by_id:
        gt_status = oracle_per_rule.get(rule_id, "PASS")
        pred_status = engine_per_rule.get(rule_id, "PASS")
        if gt_status == "VIOLATION" and pred_status == "VIOLATION":
            rule_cms[rule_id].tp += 1
        elif gt_status == "PASS" and pred_status == "VIOLATION":
            rule_cms[rule_id].fp += 1
        elif gt_status == "VIOLATION" and pred_status == "PASS":
            rule_cms[rule_id].fn += 1
        else:
            rule_cms[rule_id].tn += 1


def evaluate_split(
    split_name: str,
    events_by_call: dict[str, list[CanonicalEvent]],
    metadata_by_call: dict[str, dict[str, Any]],
    pack: Any,
    rules_by_id: dict[str, Any],
) -> SplitMetrics:
    """Evaluate a single data split."""
    rule_cms: dict[str, ConfusionMatrix] = {rule_id: ConfusionMatrix() for rule_id in rules_by_id}
    num_calls = len(events_by_call)
    for call_id, events in events_by_call.items():
        metadata = metadata_by_call.get(call_id, {})
        _process_single_call(call_id, events, metadata, pack, rules_by_id, rule_cms)
    rule_metrics: dict[str, RuleMetrics] = {}
    for rule_id, cm in rule_cms.items():
        rule = rules_by_id[rule_id]
        rule_metrics[rule_id] = RuleMetrics.from_counts(
            rule_id=rule_id,
            rule_name=rule.spec.name,
            tp=cm.tp,
            fp=cm.fp,
            fn=cm.fn,
            tn=cm.tn,
        )
    return compute_split_metrics(split_name, rule_metrics, num_calls)


def _load_sample_split(repo_root: Path, pack: Any, rules_by_id: dict[str, Any]) -> SplitMetrics:
    sample_events = load_events_from_jsonl(repo_root / "src/voxguard/sample/sample.jsonl")
    sample_metadata = load_metadata_from_jsonl(
        repo_root / "src/voxguard/sample/sample_metadata.jsonl"
    )
    events_by_call: dict[str, list[CanonicalEvent]] = {}
    for ev in sample_events:
        events_by_call.setdefault(ev.call_id, []).append(ev)
    metadata_by_call = {m["call_id"]: m for m in sample_metadata}
    test_events_by_call = {
        call_id: events
        for call_id, events in events_by_call.items()
        if metadata_by_call.get(call_id, {}).get("family", "") in ("f0", "f1", "f2")
    }
    test_metadata = {
        call_id: meta
        for call_id, meta in metadata_by_call.items()
        if meta.get("family", "") in ("f0", "f1", "f2")
    }
    return evaluate_split("synthetic_test", test_events_by_call, test_metadata, pack, rules_by_id)


def _load_hard_negatives_split(
    repo_root: Path, pack: Any, rules_by_id: dict[str, Any]
) -> SplitMetrics | None:
    hard_neg_events_by_call: dict[str, list[CanonicalEvent]] = {}
    hard_neg_metadata: dict[str, dict[str, Any]] = {}
    hard_neg_dir = repo_root / "tests/fixtures/rules"
    for fixture_path in hard_neg_dir.glob("*_neg.json"):
        events = load_events_from_jsonl(fixture_path)
        if events:
            call_id = events[0].call_id
            hard_neg_events_by_call[call_id] = events
            hard_neg_metadata[call_id] = {
                "call_id": call_id,
                "violations": [],
                "ground_truth_labels": [],
            }
    if hard_neg_events_by_call:
        return evaluate_split(
            "hard_negatives", hard_neg_events_by_call, hard_neg_metadata, pack, rules_by_id
        )
    return None


def _load_handwritten_split(
    repo_root: Path, pack: Any, rules_by_id: dict[str, Any]
) -> SplitMetrics | None:
    hw_events_by_call: dict[str, list[CanonicalEvent]] = {}
    hw_metadata: dict[str, dict[str, Any]] = {}
    hw_dir = repo_root / "tests/fixtures/handwritten"
    for hw_case_dir in sorted(hw_dir.iterdir()):
        if not hw_case_dir.is_dir():
            continue
        for jsonl_file in hw_case_dir.glob("*.jsonl"):
            events = load_events_from_jsonl(jsonl_file)
            if events:
                call_id = events[0].call_id
                hw_events_by_call[call_id] = events
                hw_metadata[call_id] = {
                    "call_id": call_id,
                    "violations": [],
                    "ground_truth_labels": [],
                }
                break
    if hw_events_by_call:
        return evaluate_split("handwritten", hw_events_by_call, hw_metadata, pack, rules_by_id)
    return None


def run_evaluation(
    pack_path: Path = Path("src/voxguard/policy/packs/lending_voice_v1.yaml"),
    repo_root: Path = Path("."),
) -> EvaluationResult:
    """Run full evaluation across all splits."""
    pack = compile_pack(load_policy_pack(pack_path))
    rules_by_id = {r.spec.id: r for r in pack.rules}
    pack_hash = pack.pack.pack_hash
    pack_version = pack.pack.version
    splits: dict[str, SplitMetrics] = {}
    splits["synthetic_test"] = _load_sample_split(repo_root, pack, rules_by_id)
    if hn := _load_hard_negatives_split(repo_root, pack, rules_by_id):
        splits["hard_negatives"] = hn
    if hw := _load_handwritten_split(repo_root, pack, rules_by_id):
        splits["handwritten"] = hw
    return EvaluationResult(
        splits=splits,
        pack_hash=pack_hash,
        pack_version=pack_version,
        timestamp=datetime.now(UTC).isoformat(),
    )


def print_summary_table(result: EvaluationResult) -> None:
    """Print a formatted summary table."""
    log = logging.getLogger(__name__)
    log.info("\n" + "=" * 100)
    log.info("VOXGUARD EVALUATION SUMMARY")
    log.info("=" * 100)
    log.info("Pack: %s (v%s)", result.pack_hash[:12], result.pack_version)
    log.info("Timestamp: %s", result.timestamp)
    log.info("")
    for split_name, split_metrics in result.splits.items():
        log.info("\n--- %s (%d calls) ---", split_name.upper(), split_metrics.num_calls)
        header = (
            f"{'Rule':<12} {'Prec':>8} {'Prec CI':>18} {'Rec':>8} "
            f"{'Rec CI':>18} {'F1':>8} {'F1 CI':>18} {'TP':>4} {'FP':>4} {'FN':>4} {'TN':>4}"
        )
        log.info(header)
        log.info("-" * 110)
        for rule_id, m in sorted(split_metrics.rule_metrics.items()):
            log.info(
                "%s %8.3f [%s] %8.3f [%s] %8.3f [%s] %4d %4d %4d %4d",
                rule_id,
                m.precision,
                f"{m.precision_ci_low:.3f}, {m.precision_ci_high:.3f}",
                m.recall,
                f"{m.recall_ci_low:.3f}, {m.recall_ci_high:.3f}",
                m.f1,
                f"{m.f1_ci_low:.3f}, {m.f1_ci_high:.3f}",
                m.cm.tp,
                m.cm.fp,
                m.cm.fn,
                m.cm.tn,
            )
        log.info("-" * 110)
        log.info(
            "%s %8.3f %18s %8.3f %18s %8.3f %18s %4s %4s %4s %4s\n"
            "%s %8.3f %18s %8.3f %18s %8.3f %18s %4s %4s %4s %4s",
            "MACRO",
            split_metrics.macro_precision,
            "[-,-]",
            split_metrics.macro_recall,
            "[-,-]",
            split_metrics.macro_f1,
            "[-,-]",
            "",
            "",
            "",
            "",
            "MICRO",
            split_metrics.micro_precision,
            "[-,-]",
            split_metrics.micro_recall,
            "[-,-]",
            split_metrics.micro_f1,
            "[-,-]",
            "",
            "",
            "",
            "",
        )


def write_json_metrics(result: EvaluationResult, output_path: Path) -> None:
    """Write evaluation results as JSON."""

    # Convert to serializable dict
    def split_to_dict(split: SplitMetrics) -> dict[str, Any]:
        return {
            "split_name": split.split_name,
            "num_calls": split.num_calls,
            "macro_precision": split.macro_precision,
            "macro_recall": split.macro_recall,
            "macro_f1": split.macro_f1,
            "micro_precision": split.micro_precision,
            "micro_recall": split.micro_recall,
            "micro_f1": split.micro_f1,
            "rule_metrics": {
                rule_id: {
                    "rule_id": m.rule_id,
                    "rule_name": m.rule_name,
                    "tp": m.cm.tp,
                    "fp": m.cm.fp,
                    "fn": m.cm.fn,
                    "tn": m.cm.tn,
                    "precision": m.precision,
                    "precision_ci": [m.precision_ci_low, m.precision_ci_high],
                    "recall": m.recall,
                    "recall_ci": [m.recall_ci_low, m.recall_ci_high],
                    "f1": m.f1,
                    "f1_ci": [m.f1_ci_low, m.f1_ci_high],
                }
                for rule_id, m in split.rule_metrics.items()
            },
        }

    output = {
        "pack_hash": result.pack_hash,
        "pack_version": result.pack_version,
        "timestamp": result.timestamp,
        "splits": {name: split_to_dict(split) for name, split in result.splits.items()},
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)
