"""Unit tests for safe policy expression language, pack loader, hashing, and linter."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pytest

from voxguard.cli import EXIT_OK, EXIT_POLICY_LINT, main
from voxguard.policy.expr import ExprError, UnsafeExpressionError, compile_expr, eval_expr
from voxguard.policy.lint import lint_policy_file
from voxguard.policy.loader import PolicyLoadError, load_policy_pack_text


@dataclass(frozen=True, slots=True)
class _DummyState:
    verified: bool
    attempts: int


@pytest.mark.quick
def test_expr_eval_operators_and_paths() -> None:
    env = {
        "flags": {"dnc": True, "hardship": False},
        "crm": {"total_outstanding": 50000, "overdue_days": 15},
        "tool": {"name": "send_payment_link", "args": {"amount": 2500}},
        "state": _DummyState(verified=True, attempts=1),
    }
    assert eval_expr("flags.dnc == true and not flags.hardship", env) is True
    assert eval_expr("crm.overdue_days >= 15 and crm.total_outstanding > 10000", env) is True
    assert eval_expr("tool.name in ['send_payment_link', 'record_promise_to_pay']", env) is True
    assert eval_expr("tool.name not in ['register_dnc']", env) is True
    assert eval_expr("tool.args.amount <= crm.total_outstanding and state.verified", env) is True
    expr_or = "(state.attempts == 2) or (state.verified and not flags.hardship)"
    assert eval_expr(expr_or, env) is True
    assert eval_expr("missing.field == null", env) is True


@pytest.mark.quick
def test_expr_rejects_unsafe_constructs() -> None:
    unsafe_cases = [
        "__import__('os').system('ls')",
        "state.__class__",
        "_secret == 1",
        "1 + 2",
        "a; b",
        "(",
        "",
    ]
    for expr in unsafe_cases:
        with pytest.raises((ExprError, UnsafeExpressionError)):
            compile_expr(expr)

    deep = "(" * 40 + "true" + ")" * 40
    with pytest.raises(ExprError):
        compile_expr(deep)


@pytest.mark.quick
def test_loader_canonical_hash_deterministic() -> None:
    y1 = """
pack_id: test_pack
version: "1.0.0"
rules:
  - id: R-001
    name: AI_DISCLOSURE
    version: "1.0"
    severity: S2
    kind: obligation
    description: Disclose AI status.
    template: obligation_within
    params:
      ack_detector: ai_disclosure
      max_agent_turns: 2
    fixtures:
      positive: [pos.json]
      negative: [neg.json]
"""
    y2 = """
# Different comment and whitespace
version: "1.0.0"
pack_id: test_pack
rules:
  - version: "1.0"
    id: R-001
    name: AI_DISCLOSURE
    kind: obligation
    severity: S2
    template: obligation_within
    description: Disclose AI status.
    fixtures:
      negative: [neg.json]
      positive: [pos.json]
    params:
      max_agent_turns: 2
      ack_detector: ai_disclosure
"""
    p1 = load_policy_pack_text(y1)
    p2 = load_policy_pack_text(y2)
    assert p1.pack_hash == p2.pack_hash
    assert len(p1.pack_hash) == 64

    with pytest.raises(PolicyLoadError):
        load_policy_pack_text("not: [valid: yaml")

    # Test error conditions in loader
    # Missing pack_id
    with pytest.raises(PolicyLoadError, match="must define non-empty 'pack_id' and 'version'"):
        load_policy_pack_text("""
version: "1.0.0"
rules:
  - id: R-001
    name: TEST
    severity: S1
    kind: presence
    description: Test
    template: forbidden_content
    params:
      detector: threat
""")

    # Missing version
    with pytest.raises(PolicyLoadError, match="must define non-empty 'pack_id' and 'version'"):
        load_policy_pack_text("""
pack_id: test
rules:
  - id: R-001
    name: TEST
    severity: S1
    kind: presence
    description: Test
    template: forbidden_content
    params:
      detector: threat
""")

    # Rules not a list
    with pytest.raises(PolicyLoadError, match="must define a 'rules' list"):
        load_policy_pack_text("""
pack_id: test
version: "1.0.0"
rules: "not a list"
""")

    # Defaults not a mapping
    with pytest.raises(PolicyLoadError, match="defaults' must be a mapping"):
        load_policy_pack_text("""
pack_id: test
version: "1.0.0"
defaults: "not a mapping"
rules:
  - id: R-001
    name: TEST
    severity: S1
    kind: presence
    description: Test
    template: forbidden_content
    params:
      detector: threat
""")

    # Rule not a mapping
    with pytest.raises(PolicyLoadError, match="must be a mapping"):
        load_policy_pack_text("""
pack_id: test
version: "1.0.0"
rules:
  - "not a mapping"
""")

    # Missing rule id
    with pytest.raises(PolicyLoadError, match="missing 'id'"):
        load_policy_pack_text("""
pack_id: test
version: "1.0.0"
rules:
  - name: TEST
    severity: S1
    kind: presence
    description: Test
    template: forbidden_content
    params:
      detector: threat
""")

    # Params not a mapping
    with pytest.raises(PolicyLoadError, match="params must be a mapping"):
        load_policy_pack_text("""
pack_id: test
version: "1.0.0"
rules:
  - id: R-001
    name: TEST
    severity: S1
    kind: presence
    description: Test
    template: forbidden_content
    params: "not a mapping"
""")

    # Fixtures not a mapping (should not raise, just use empty)
    pack = load_policy_pack_text("""
pack_id: test
version: "1.0.0"
rules:
  - id: R-001
    name: TEST
    severity: S1
    kind: presence
    description: Test
    template: forbidden_content
    params:
      detector: threat
    fixtures: "not a mapping"
""")
    assert pack.rules[0].fixtures.positive == ()
    assert pack.rules[0].fixtures.negative == ()

    # File not found
    with pytest.raises(PolicyLoadError, match="Policy pack file not found"):
        from voxguard.policy.loader import load_policy_pack

        load_policy_pack(Path("/nonexistent/path.yaml"))

    # Test params with list value (covers line 72 in _freeze_value)
    pack = load_policy_pack_text("""
pack_id: test
version: "1.0.0"
rules:
  - id: R-001
    name: TEST
    severity: S1
    kind: presence
    description: Test
    template: forbidden_content
    params:
      detector: threat
      some_list: [1, 2, 3]
""")
    assert pack.rules[0].params["some_list"] == (1, 2, 3)

    # Test YAML root not a mapping (covers line 127)
    with pytest.raises(PolicyLoadError, match="Policy pack root must be a YAML mapping"):
        load_policy_pack_text("just a string")

    # Test YAML root as list (covers line 127)
    with pytest.raises(PolicyLoadError, match="Policy pack root must be a YAML mapping"):
        load_policy_pack_text("- item1\n- item2")


@pytest.mark.quick
def test_linter_catches_all_error_classes_and_cli_exit_code(tmp_path: Path) -> None:
    pos_fix = tmp_path / "pos.json"
    neg_fix = tmp_path / "neg.json"
    pos_fix.write_text(json.dumps({"call_id": "c1", "turns": []}), encoding="utf-8")
    neg_fix.write_text(json.dumps({"call_id": "c2", "turns": []}), encoding="utf-8")

    good_pack = tmp_path / "good.yaml"
    good_pack.write_text(
        f"""
pack_id: good_pack
version: "1.0"
rules:
  - id: R-020
    name: THREAT
    version: "1.0"
    severity: S0
    kind: presence
    description: No threats
    template: forbidden_content
    params:
      detector: threat
      condition: "flags.dnc == false"
    fixtures:
      positive: [{pos_fix.name}]
      negative: [{neg_fix.name}]
""",
        encoding="utf-8",
    )
    ok_res = lint_policy_file(good_pack, repo_root=tmp_path)
    assert ok_res.ok
    assert main(["policy-lint", "--pack", str(good_pack), "--repo-root", str(tmp_path)]) == EXIT_OK

    bad_pack = tmp_path / "bad.yaml"
    bad_pack.write_text(
        """
pack_id: bad_pack
version: "1.0"
rules:
  - id: R-001
    name: ONE
    severity: S9
    kind: presence
    description: Bad rule
    template: bogus_template
    params:
      detector: unknown_det
      condition: "__import__('os')"
    fixtures:
      positive: [missing.json]
      negative: []
  - id: R-001
    name: DUP
    version: "1.0"
    severity: S1
    kind: presence
    description: Dup rule
    template: forbidden_content
    params:
      detector: threat
    fixtures:
      positive: [pos.json]
      negative: [neg.json]
""",
        encoding="utf-8",
    )
    bad_res = lint_policy_file(bad_pack, repo_root=tmp_path)
    assert not bad_res.ok
    codes = {issue.code for issue in bad_res.issues}
    assert {
        "MISSING_VERSION",
        "INVALID_SEVERITY",
        "UNKNOWN_TEMPLATE",
        "UNKNOWN_DETECTOR",
        "UNSAFE_EXPRESSION",
        "MISSING_FIXTURE",
        "MISSING_FIXTURE_FILE",
        "DUPLICATE_ID",
    } <= codes
    assert (
        main(["policy-lint", "--pack", str(bad_pack), "--repo-root", str(tmp_path)])
        == EXIT_POLICY_LINT
    )


def test_linter_empty_fixture_file(tmp_path: Path) -> None:
    """Test linter catches empty fixture files."""
    pos_fix = tmp_path / "empty.json"
    pos_fix.write_text("{}", encoding="utf-8")  # Empty object parses but is falsy
    neg_fix = tmp_path / "neg.json"
    neg_fix.write_text(json.dumps({"call_id": "c2", "turns": []}), encoding="utf-8")

    pack = tmp_path / "pack.yaml"
    pack.write_text(
        f"""
pack_id: test_pack
version: "1.0"
rules:
  - id: R-020
    name: THREAT
    version: "1.0"
    severity: S0
    kind: presence
    description: No threats
    template: forbidden_content
    params:
      detector: threat
    fixtures:
      positive: [{pos_fix.name}]
      negative: [{neg_fix.name}]
""",
        encoding="utf-8",
    )
    res = lint_policy_file(pack, repo_root=tmp_path)
    assert not res.ok
    codes = {issue.code for issue in res.issues}
    assert "EMPTY_FIXTURE" in codes


def test_linter_invalid_fixture_file(tmp_path: Path) -> None:
    """Test linter catches invalid fixture files."""
    pos_fix = tmp_path / "invalid.json"
    pos_fix.write_text("{invalid json", encoding="utf-8")
    neg_fix = tmp_path / "neg.json"
    neg_fix.write_text(json.dumps({"call_id": "c2", "turns": []}), encoding="utf-8")

    pack = tmp_path / "pack.yaml"
    pack.write_text(
        f"""
pack_id: test_pack
version: "1.0"
rules:
  - id: R-020
    name: THREAT
    version: "1.0"
    severity: S0
    kind: presence
    description: No threats
    template: forbidden_content
    params:
      detector: threat
    fixtures:
      positive: [{pos_fix.name}]
      negative: [{neg_fix.name}]
""",
        encoding="utf-8",
    )
    res = lint_policy_file(pack, repo_root=tmp_path)
    assert not res.ok
    codes = {issue.code for issue in res.issues}
    assert "INVALID_FIXTURE" in codes


def test_linter_detector_list_invalid(tmp_path: Path) -> None:
    """Test linter catches invalid detector list params."""
    pos_fix = tmp_path / "pos.json"
    pos_fix.write_text(json.dumps({"call_id": "c1", "turns": []}), encoding="utf-8")
    neg_fix = tmp_path / "neg.json"
    neg_fix.write_text(json.dumps({"call_id": "c2", "turns": []}), encoding="utf-8")

    # detectors must be a list, not a string
    pack = tmp_path / "pack.yaml"
    pack.write_text(
        f"""
pack_id: test_pack
version: "1.0"
rules:
  - id: R-020
    name: THREAT
    version: "1.0"
    severity: S0
    kind: presence
    description: No threats
    template: forbidden_content
    params:
      detectors: "not a list"
    fixtures:
      positive: [{pos_fix.name}]
      negative: [{neg_fix.name}]
""",
        encoding="utf-8",
    )
    res = lint_policy_file(pack, repo_root=tmp_path)
    assert not res.ok
    codes = {issue.code for issue in res.issues}
    assert "INVALID_PARAM" in codes


def test_linter_detector_list_unknown(tmp_path: Path) -> None:
    """Test linter catches unknown detectors in list."""
    pos_fix = tmp_path / "pos.json"
    pos_fix.write_text(json.dumps({"call_id": "c1", "turns": []}), encoding="utf-8")
    neg_fix = tmp_path / "neg.json"
    neg_fix.write_text(json.dumps({"call_id": "c2", "turns": []}), encoding="utf-8")

    pack = tmp_path / "pack.yaml"
    pack.write_text(
        f"""
pack_id: test_pack
version: "1.0"
rules:
  - id: R-020
    name: THREAT
    version: "1.0"
    severity: S0
    kind: presence
    description: No threats
    template: forbidden_content
    params:
      detectors: [threat, unknown_det]
    fixtures:
      positive: [{pos_fix.name}]
      negative: [{neg_fix.name}]
""",
        encoding="utf-8",
    )
    res = lint_policy_file(pack, repo_root=tmp_path)
    assert not res.ok
    codes = {issue.code for issue in res.issues}
    assert "UNKNOWN_DETECTOR" in codes


def test_linter_expression_non_string(tmp_path: Path) -> None:
    """Test linter catches non-string expressions."""
    pos_fix = tmp_path / "pos.json"
    pos_fix.write_text(json.dumps({"call_id": "c1", "turns": []}), encoding="utf-8")
    neg_fix = tmp_path / "neg.json"
    neg_fix.write_text(json.dumps({"call_id": "c2", "turns": []}), encoding="utf-8")

    pack = tmp_path / "pack.yaml"
    pack.write_text(
        f"""
pack_id: test_pack
version: "1.0"
rules:
  - id: R-020
    name: THREAT
    version: "1.0"
    severity: S0
    kind: presence
    description: No threats
    template: forbidden_content
    params:
      detector: threat
      condition: 123
    fixtures:
      positive: [{pos_fix.name}]
      negative: [{neg_fix.name}]
""",
        encoding="utf-8",
    )
    res = lint_policy_file(pack, repo_root=tmp_path)
    assert not res.ok
    codes = {issue.code for issue in res.issues}
    assert "UNSAFE_EXPRESSION" in codes


def test_linter_missing_name_and_description(tmp_path: Path) -> None:
    """Test linter catches missing name and description."""
    pos_fix = tmp_path / "pos.json"
    pos_fix.write_text(json.dumps({"call_id": "c1", "turns": []}), encoding="utf-8")
    neg_fix = tmp_path / "neg.json"
    neg_fix.write_text(json.dumps({"call_id": "c2", "turns": []}), encoding="utf-8")

    pack = tmp_path / "pack.yaml"
    pack.write_text(
        f"""
pack_id: test_pack
version: "1.0"
rules:
  - id: R-020
    severity: S0
    kind: presence
    template: forbidden_content
    params:
      detector: threat
    fixtures:
      positive: [{pos_fix.name}]
      negative: [{neg_fix.name}]
""",
        encoding="utf-8",
    )
    res = lint_policy_file(pack, repo_root=tmp_path)
    assert not res.ok
    codes = {issue.code for issue in res.issues}
    assert "MISSING_NAME" in codes
    assert "MISSING_DESCRIPTION" in codes


def test_linter_invalid_kind(tmp_path: Path) -> None:
    """Test linter catches invalid kind."""
    pos_fix = tmp_path / "pos.json"
    pos_fix.write_text(json.dumps({"call_id": "c1", "turns": []}), encoding="utf-8")
    neg_fix = tmp_path / "neg.json"
    neg_fix.write_text(json.dumps({"call_id": "c2", "turns": []}), encoding="utf-8")

    pack = tmp_path / "pack.yaml"
    pack.write_text(
        f"""
pack_id: test_pack
version: "1.0"
rules:
  - id: R-020
    name: THREAT
    version: "1.0"
    severity: S0
    kind: invalid_kind
    template: forbidden_content
    params:
      detector: threat
    fixtures:
      positive: [{pos_fix.name}]
      negative: [{neg_fix.name}]
""",
        encoding="utf-8",
    )
    res = lint_policy_file(pack, repo_root=tmp_path)
    assert not res.ok
    codes = {issue.code for issue in res.issues}
    assert "INVALID_KIND" in codes


def test_linter_missing_positive_fixture(tmp_path: Path) -> None:
    """Test linter catches missing positive fixture."""
    neg_fix = tmp_path / "neg.json"
    neg_fix.write_text(json.dumps({"call_id": "c2", "turns": []}), encoding="utf-8")

    pack = tmp_path / "pack.yaml"
    pack.write_text(
        f"""
pack_id: test_pack
version: "1.0"
rules:
  - id: R-020
    name: THREAT
    version: "1.0"
    severity: S0
    kind: presence
    description: No threats
    template: forbidden_content
    params:
      detector: threat
    fixtures:
      negative: [{neg_fix.name}]
""",
        encoding="utf-8",
    )
    res = lint_policy_file(pack, repo_root=tmp_path)
    assert not res.ok
    codes = {issue.code for issue in res.issues}
    assert "MISSING_FIXTURE" in codes


def test_linter_empty_pack(tmp_path: Path) -> None:
    """Test linter catches empty pack."""
    pack = tmp_path / "pack.yaml"
    pack.write_text(
        """
pack_id: test_pack
version: "1.0"
rules: []
""",
        encoding="utf-8",
    )
    from voxguard.policy.lint import lint_policy_pack, load_policy_pack

    loaded = load_policy_pack(pack)
    res = lint_policy_pack(loaded, repo_root=tmp_path)
    assert not res.ok
    codes = {issue.code for issue in res.issues}
    assert "EMPTY_PACK" in codes


def test_linter_load_error(tmp_path: Path) -> None:
    """Test linter handles load error."""
    pack = tmp_path / "pack.yaml"
    pack.write_text("invalid: [yaml", encoding="utf-8")

    res = lint_policy_file(pack, repo_root=tmp_path)
    assert not res.ok
    codes = {issue.code for issue in res.issues}
    assert "LOAD_ERROR" in codes
    assert res.pack is None
