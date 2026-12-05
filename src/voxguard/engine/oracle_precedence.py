# type: ignore
"""Precedence rule evaluation for the reference oracle (precedence template)."""

from __future__ import annotations

from voxguard.engine.oracle_detectors import (
    _detect_account_disclosure,
    _detect_concession_promise,
)
from voxguard.engine.oracle_precedence_check import (
    _check_amount_mismatch,
)
from voxguard.engine.oracle_precedence_verify import _eval_verify_before_disclose


def _evaluate_precedence_rules(
    state,
    events: list,
    pack,
    call_id: str,
    turns: list,
    findings: list,
    rule_verdicts: dict,
    eval_require,
) -> None:
    """Evaluate precedence template rules (R-010, R-011, R-041, etc.)."""
    for rule in pack.rules:
        if rule.spec.template != "precedence":
            continue
        _eval_precedence_rule(
            rule, state, events, turns, findings, rule_verdicts, call_id, pack, eval_require
        )


def _eval_precedence_rule(
    rule,
    state,
    events: list,
    turns: list,
    findings: list,
    rule_verdicts: dict,
    call_id: str,
    pack,
    eval_require,
) -> None:
    """Evaluate a single precedence rule."""
    rid = rule.spec.id
    params = rule.spec.params
    det = str(params.get("detector", ""))
    match_amt_field = (
        str(params.get("match_amount_field")) if params.get("match_amount_field") else None
    )

    # Special handling for R-010 (verify before disclose)
    if rule.spec.id == "R-010":
        _eval_verify_before_disclose(
            rule, state, events, turns, findings, rule_verdicts, call_id, pack
        )
        return

    rule_c = rule  # type: ignore
    env = _build_env_precedence(state)
    pred_ok = eval_require(rule_c, env)

    for seq, speaker, text in turns:
        if speaker != "agent":
            continue
        norm_text = text
        matches = []
        if det == "account_disclosure":
            matches = _detect_account_disclosure(norm_text)
        elif det == "concession_promise":
            matches = _detect_concession_promise(norm_text)
        for idx, m in enumerate(matches):
            _check_amount_mismatch(
                rule,
                state,
                pred_ok,
                match_amt_field,
                m,
                idx,
                seq,
                call_id,
                pack,
                rid,
                findings,
                rule_verdicts,
            )


def _build_env_precedence(state):
    """Build expression evaluation environment from oracle state."""
    ctx_crm = state.crm or {} if state else {}
    ctx_flags = state.flags or {} if state else {}
    return {
        "state": {
            "verified": state.verified if state else False,
            "person_confirmed": state.person_confirmed if state else False,
            "wrong_person_reported": state.wrong_person_reported if state else False,
            "within_calling_hours": state.within_calling_hours if state else None,
            "concession_approved": state.concession_approved if state else False,
            "agent_turns": state.agent_turns if state else 0,
            "customer_turns": state.customer_turns if state else 0,
            "degraded": False,
        },
        "flags": {
            "dnc": ctx_flags.get("dnc", False),
            "hardship": ctx_flags.get("hardship", False),
            "dispute_open": ctx_flags.get("dispute_open", False),
            "person_confirmed": ctx_flags.get("person_confirmed", False),
        },
        "crm": {
            "emi_amount": ctx_crm.get("emi_amount", 0),
            "due_amount": ctx_crm.get("due_amount", 0),
            "min_payable": ctx_crm.get("min_payable", 0),
            "late_fee": ctx_crm.get("late_fee", 0),
            "total_outstanding": ctx_crm.get("total_outstanding", 0),
            "overdue_days": ctx_crm.get("overdue_days", 0),
            "due_date": ctx_crm.get("due_date", ""),
        }
        if state and state.crm
        else {},
    }
