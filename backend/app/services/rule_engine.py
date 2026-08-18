from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.core.auth import audit_governance, require_authority_boundary
from app.core.config import settings
from app.core.logging_setup import bind_logger, logger
from app.core.metrics import RULE_HITS_TOTAL
from app.schemas import RuleCondition, RuleDefinition, RuleEvaluation


class RuleEngineError(Exception):
    pass


def _coerce(value: Any) -> Any:
    if isinstance(value, dict) and isinstance(list(value.keys()), list):
        return value
    return value


def _get_path(payload: Dict[str, Any], path: str) -> Optional[Any]:
    cur: Any = payload
    for part in path.split("."):
        if isinstance(cur, dict):
            if part in cur:
                cur = cur[part]
                continue
            return None
        if isinstance(cur, list) and part.isdigit():
            idx = int(part)
            if 0 <= idx < len(cur):
                cur = cur[idx]
                continue
            return None
        return None
    return cur


def _to_number(v: Any) -> Optional[float]:
    try:
        if isinstance(v, (int, float)):
            return float(v)
        if isinstance(v, str):
            s = v.strip()
            if not s:
                return None
            return float(s)
    except (TypeError, ValueError):
        return None
    return None


_NUMERIC_OPS = {"gt", "gte", "lt", "lte", "between"}


def _eval_single(condition: RuleCondition, payload: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
    field = condition.field
    op = condition.operator
    val = condition.value
    evidence: Dict[str, Any] = {"field": field, "operator": op}
    if op == "exists":
        present = _get_path(payload, field) is not None
        evidence["value"] = bool(present)
        return present, evidence
    actual = _get_path(payload, field)
    evidence["actual"] = actual
    evidence["expected"] = val
    if op == "eq":
        return actual == val, evidence
    if op == "ne":
        return actual != val, evidence
    if op in _NUMERIC_OPS:
        a = _to_number(actual)
        if a is None:
            return False, {**evidence, "reason": "non_numeric"}
        if op == "between":
            if not (isinstance(val, (list, tuple)) and len(val) == 2):
                return False, {**evidence, "reason": "bad_range"}
            lo, hi = _to_number(val[0]), _to_number(val[1])
            if lo is None or hi is None:
                return False, {**evidence, "reason": "bad_range"}
            return lo <= a <= hi, evidence
        v = _to_number(val)
        if v is None:
            return False, {**evidence, "reason": "bad_value"}
        if op == "gt":
            return a > v, evidence
        if op == "gte":
            return a >= v, evidence
        if op == "lt":
            return a < v, evidence
        if op == "lte":
            return a <= v, evidence
    if op == "in":
        if not isinstance(val, (list, tuple, set)):
            return False, evidence
        return actual in list(val), evidence
    if op == "not_in":
        if not isinstance(val, (list, tuple, set)):
            return True, evidence
        return actual not in list(val), evidence
    if isinstance(actual, str):
        if op == "contains":
            return isinstance(val, str) and val in actual, {**evidence, "actual_str": actual}
        if op == "starts_with":
            return isinstance(val, str) and actual.startswith(val), evidence
        if op == "ends_with":
            return isinstance(val, str) and actual.endswith(val), evidence
        if op == "regex":
            try:
                pattern = re.compile(str(val))
                return bool(pattern.search(actual)), evidence
            except re.error:
                return False, {**evidence, "reason": "bad_regex"}
    if op in {"contains", "starts_with", "ends_with", "regex"}:
        return False, {**evidence, "reason": "not_string"}
    if op == "and":
        if not condition.children:
            return True, {"children": []}
        child_results: List[Dict[str, Any]] = []
        all_ok = True
        for c in condition.children:
            ok, child_ev = _eval_single(c, payload)
            child_results.append({"condition": c.model_dump(), "matched": ok, "evidence": child_ev})
            if not ok:
                all_ok = False
        return all_ok, {"children": child_results}
    if op == "or":
        if not condition.children:
            return False, {"children": []}
        child_results: List[Dict[str, Any]] = []
        any_ok = False
        for c in condition.children:
            ok, child_ev = _eval_single(c, payload)
            child_results.append({"condition": c.model_dump(), "matched": ok, "evidence": child_ev})
            if ok:
                any_ok = True
        return any_ok, {"children": child_results}
    raise RuleEngineError(f"unknown operator: {op}")


def _render(reason_template: Optional[str], matched: bool, evidence: Dict[str, Any]) -> Optional[str]:
    if not reason_template:
        return None
    try:
        return reason_template.format(matched=matched, **evidence)
    except Exception:
        return reason_template


def evaluate_rules(
    rules: List[RuleDefinition],
    context: Dict[str, Any],
    input_data: Dict[str, Any],
    rule_pack_id: str,
) -> Tuple[str, float, str, List[Dict[str, Any]], List[RuleEvaluation]]:
    payload = {**(context or {}), "input": input_data or {}}
    evaluations: List[RuleEvaluation] = []
    matched: List[Dict[str, Any]] = []
    score_positive = 0.0
    score_negative = 0.0
    final_outcome: Dict[str, Any] = {}
    max_priority: Optional[int] = None

    active_rules = sorted(
        [r for r in rules if r.enabled], key=lambda r: (r.priority, -r.weight)
    )

    for rule in active_rules:
        start = time.perf_counter()
        try:
            ok, evidence = _eval_single(rule.condition, payload)
        except Exception as exc:
            logger.warning(f"Rule {rule.rule_id} evaluation error", exc_info=True)
            ok, evidence = False, {"error": type(exc).__name__}
        dur_ms = (time.perf_counter() - start) * 1000.0
        RULE_HITS_TOTAL.labels(
            rule_pack_id=rule_pack_id, rule_id=rule.rule_id, outcome="match" if ok else "no_match"
        ).inc()
        reason = _render(rule.reason_template, ok, evidence)
        evaluations.append(
            RuleEvaluation(
                rule_id=rule.rule_id,
                name=rule.name,
                matched=ok,
                priority=rule.priority,
                weight=rule.weight,
                duration_ms=round(dur_ms, 4),
                evidence=evidence,
                reason=reason,
            )
        )
        if ok:
            matched.append(
                {
                    "rule_id": rule.rule_id,
                    "name": rule.name,
                    "priority": rule.priority,
                    "weight": rule.weight,
                    "outcome": rule.outcome,
                    "reason": reason,
                }
            )
            score_positive += max(0.0, float(rule.weight))
            if max_priority is None or rule.priority < max_priority:
                max_priority = rule.priority
                final_outcome = dict(rule.outcome)
            elif rule.priority == max_priority:
                final_outcome.update(dict(rule.outcome))
        else:
            score_negative += max(0.0, float(rule.weight))

    total_weight = score_positive + score_negative
    if total_weight <= 0:
        confidence = 0.5
    else:
        confidence = round(score_positive / total_weight, 4)

    explicit_result: Optional[str] = final_outcome.get("result") if final_outcome else None
    if explicit_result:
        result = explicit_result
    elif matched and any(m.get("outcome", {}).get("result") == "APPROVE" for m in matched):
        result = "APPROVE"
    elif matched and any(m.get("outcome", {}).get("result") == "DENY" for m in matched):
        result = "DENY"
    elif matched:
        result = "REVIEW"
    else:
        result = "NO_MATCH"

    if final_outcome.get("explanation"):
        explanation = final_outcome["explanation"]
    elif matched:
        names = "; ".join(f"{m['name']} (rule={m['rule_id']})" for m in matched[:5])
        explanation = f"Matched {len(matched)} rule(s): {names}"
    else:
        explanation = "No rules matched the input; default outcome applied"

    return result, confidence, explanation, matched, evaluations


def governance_checksum(
    rule_pack_id: str,
    rule_pack_version: str,
    decision_type: str,
    input_data: Dict[str, Any],
    context: Dict[str, Any],
    rules: List[Dict[str, Any]],
) -> str:
    payload = {
        "pack_id": rule_pack_id,
        "pack_version": rule_pack_version,
        "decision_type": decision_type,
        "input": input_data,
        "context": context,
        "rules": rules,
        "authority_boundary": settings.governance.authority_boundary,
    }
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def replay_trace_digest(decision_id: str, trace_type: str, payload: Dict[str, Any]) -> str:
    canonical = json.dumps(
        {"decision_id": decision_id, "trace_type": trace_type, "payload": payload},
        sort_keys=True,
        ensure_ascii=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def provenance_digest(collection: str, key: str, payload: Dict[str, Any]) -> str:
    canonical = json.dumps(
        {"collection": collection, "key": key, "payload": payload},
        sort_keys=True,
        ensure_ascii=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
