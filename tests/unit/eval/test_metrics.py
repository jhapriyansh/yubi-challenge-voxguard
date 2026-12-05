"""Tests for evaluation metrics module."""

from __future__ import annotations

from voxguard.eval.metrics import (
    ConfusionMatrix,
    EvaluationResult,
    RuleMetrics,
    SplitMetrics,
    _wilson_ci,
    compute_split_metrics,
)


def test_wilson_ci_basic():
    """Test Wilson score interval basic cases."""
    # Perfect precision (TP=10, FP=0)
    p, low, high = _wilson_ci(10, 10)
    assert 0.7 <= low <= 1.0
    assert high == 1.0

    # Zero precision (TP=0, FP=10)
    p, low, high = _wilson_ci(0, 10)
    assert low == 0.0
    assert 0.0 <= high <= 0.3

    # 50% precision (TP=5, FP=5)
    p, low, high = _wilson_ci(5, 10)
    assert 0.2 <= low <= 0.5
    assert 0.5 <= high <= 0.8


def test_wilson_ci_edge_cases():
    """Test Wilson CI edge cases."""
    # No positive predictions - returns (0.0, 0.0, 0.0) per implementation
    p, low, high = _wilson_ci(0, 0)
    assert p == 0.0
    assert low == 0.0
    assert high == 0.0

    # Large numbers
    p, low, high = _wilson_ci(1000, 1000)
    assert low > 0.99


def test_confusion_matrix_basic():
    """Test ConfusionMatrix basic operations."""
    cm = ConfusionMatrix(tp=5, fp=2, fn=1, tn=92)

    assert cm.tp == 5
    assert cm.fp == 2
    assert cm.fn == 1
    assert cm.tn == 92


def test_confusion_matrix_zero():
    """Test ConfusionMatrix with all zeros."""
    cm = ConfusionMatrix()
    assert cm.tp == 0
    assert cm.fp == 0
    assert cm.fn == 0
    assert cm.tn == 0


def test_confusion_matrix_add():
    """Test adding confusion matrices."""
    cm1 = ConfusionMatrix(tp=5, fp=2, fn=1, tn=92)
    cm2 = ConfusionMatrix(tp=3, fp=1, fn=2, tn=94)

    cm_sum = cm1.add(cm2)

    assert cm_sum.tp == 8
    assert cm_sum.fp == 3
    assert cm_sum.fn == 3
    assert cm_sum.tn == 186


def test_rule_metrics_from_counts():
    """Test RuleMetrics creation from counts."""
    cm = ConfusionMatrix(tp=10, fp=2, fn=1, tn=87)
    metrics = RuleMetrics.from_counts(
        rule_id="R-001",
        rule_name="TEST_RULE",
        tp=cm.tp,
        fp=cm.fp,
        fn=cm.fn,
        tn=cm.tn,
    )

    assert metrics.rule_id == "R-001"
    assert metrics.rule_name == "TEST_RULE"
    assert metrics.cm.tp == 10
    assert metrics.cm.fp == 2
    assert metrics.cm.fn == 1
    assert metrics.cm.tn == 87

    # Precision = 10/12 = 0.833...
    assert 0.8 <= metrics.precision <= 0.9
    # Recall = 10/11 = 0.909...
    assert 0.85 <= metrics.recall <= 0.95
    # F1 should be between precision and recall
    is_between = (metrics.precision <= metrics.f1 <= metrics.recall) or (
        metrics.recall <= metrics.f1 <= metrics.precision
    )
    assert is_between


def test_rule_metrics_zero_counts():
    """Test RuleMetrics with zero counts."""
    cm = ConfusionMatrix(tp=0, fp=0, fn=0, tn=100)
    metrics = RuleMetrics.from_counts(
        rule_id="R-001",
        rule_name="TEST_RULE",
        tp=cm.tp,
        fp=cm.fp,
        fn=cm.fn,
        tn=cm.tn,
    )

    assert metrics.precision == 0.0
    assert metrics.recall == 0.0
    assert metrics.f1 == 0.0


def test_compute_split_metrics():
    """Test compute_split_metrics."""
    from pathlib import Path

    from voxguard.policy import compile_pack, load_policy_pack

    pack = compile_pack(load_policy_pack(Path("src/voxguard/policy/packs/lending_voice_v1.yaml")))
    rules_by_id = {r.spec.id: r for r in pack.rules}

    rule_metrics = {}
    for rule_id, rule in rules_by_id.items():
        cm = ConfusionMatrix(tp=1, fp=0, fn=0, tn=9)
        rule_metrics[rule_id] = RuleMetrics.from_counts(
            rule_id=rule_id,
            rule_name=rule.spec.name,
            tp=cm.tp,
            fp=cm.fp,
            fn=cm.fn,
            tn=cm.tn,
        )

    split = compute_split_metrics("test_split", rule_metrics, num_calls=10)

    assert split.split_name == "test_split"
    assert split.num_calls == 10
    assert len(split.rule_metrics) == len(rules_by_id)
    # Macro metrics should be 1.0 since all rules have perfect scores
    assert split.macro_precision == 1.0
    assert split.macro_recall == 1.0
    assert split.macro_f1 == 1.0
    # Micro metrics should also be 1.0
    assert split.micro_precision == 1.0
    assert split.micro_recall == 1.0
    assert split.micro_f1 == 1.0


def test_evaluation_result_fields():
    """Test EvaluationResult fields."""
    from pathlib import Path

    from voxguard.policy import compile_pack, load_policy_pack

    pack = compile_pack(load_policy_pack(Path("src/voxguard/policy/packs/lending_voice_v1.yaml")))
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

    # Test fields
    assert result.pack_hash == "abc123"
    assert result.pack_version == "1.0.0"
    assert "test" in result.splits


def test_split_metrics_fields():
    """Test SplitMetrics fields."""
    from pathlib import Path

    from voxguard.policy import compile_pack, load_policy_pack

    pack = compile_pack(load_policy_pack(Path("src/voxguard/policy/packs/lending_voice_v1.yaml")))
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

    # Test fields using getattr
    assert split.split_name == "test"
    assert split.num_calls == 10
    assert split.macro_precision == 1.0
    assert hasattr(split, "rule_metrics")
