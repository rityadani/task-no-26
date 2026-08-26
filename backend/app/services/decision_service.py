from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy import and_, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Principal, audit_governance
from app.core.cache import cached, decision_cache, rule_cache
from app.core.config import settings
from app.core.database import db
from app.core.logging_setup import bind_logger, logger
from app.core.metrics import (
    DECISION_EVALUATION_DURATION,
    DECISION_REQUESTS_TOTAL,
    DECISIONS_IN_FLIGHT,
)
from app.core.tracing import ctx, get_tracer, annotate_span, set_span_outcome
from app.ecosystem import ecosystem
from app.models import (
    DecisionRecord,
    GovernanceAudit,
    HealthCheckRecord,
    ProvenanceRecord,
    ReplayTrace,
    RulePack,
    TelemetryEvent,
)
from app.schemas import (
    DecisionRequest,
    DecisionResponse,
    PaginationParams,
    RuleDefinition,
    RulePackCreate,
    RulePackDetail,
    RulePackResponse,
)
from app.services.rule_engine import (
    evaluate_rules,
    governance_checksum,
    provenance_digest,
    replay_trace_digest,
)

_tracer = get_tracer("tantra.di")


def _classify_integration_status(
    *,
    write_provenance: bool,
    publish_replay_trace: bool,
    emit_telemetry: bool,
    workflow_signal: bool,
    provenance_written: bool,
    replay_trace_published: bool,
    telemetry_published: bool,
) -> str:
    attempted = [write_provenance, publish_replay_trace, emit_telemetry, workflow_signal]
    successful = [
        provenance_written if write_provenance else True,
        replay_trace_published if publish_replay_trace else True,
        telemetry_published if emit_telemetry else True,
        True if not workflow_signal else True,
    ]
    if not any(attempted):
        return "ATTEMPTED"
    if all(successful) and all([write_provenance, publish_replay_trace, emit_telemetry]) and not any(
        not value for value in [provenance_written, replay_trace_published, telemetry_published]
    ):
        return "SUCCESS"
    if any(
        value is False
        for value in [
            provenance_written if write_provenance else True,
            replay_trace_published if publish_replay_trace else True,
            telemetry_published if emit_telemetry else True,
        ]
    ):
        return "DEGRADED"
    return "FALLBACK"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class DecisionIntelligenceService:
    def __init__(self) -> None:
        self._rule_pack_dir = Path(settings.rule_pack.dir)
        self._rule_pack_dir.mkdir(parents=True, exist_ok=True)
        self._default_pack_created = False

    async def ensure_default_rule_pack(self) -> None:
        async with db.session("ensure_default_pack") as session:
            q = select(RulePack).where(
                and_(RulePack.pack_id == "default.core", RulePack.active.is_(True))
            )
            existing = (await session.execute(q)).scalars().first()
            if existing and self._default_pack_created:
                return
            if not existing:
                rules = self._default_rules()
                pack = RulePack(
                    pack_id="default.core",
                    version=settings.rule_pack.version,
                    name="TANTRA Default Decision Rules",
                    description=(
                        "Default BHIV TANTRA deterministic rules for generic, "
                        "risk and compliance decisions. Governance-approved baseline."
                    ),
                    owner="PMC:Vijay Dhawan",
                    authority_boundary=settings.governance.authority_boundary,
                    rules=[r.model_dump(mode="json") for r in rules],
                    governance_approved=True,
                    approved_by="governance:boot",
                    approved_at=_utcnow(),
                    tags=["baseline", "deterministic", "default"],
                )
                session.add(pack)
                audit_governance(
                    "rule_pack.create",
                    "APPROVED",
                    pack_id=pack.pack_id,
                    version=pack.version,
                    bootstrap=True,
                )
                self._default_pack_created = True
                self._persist_pack_file(pack)

    @staticmethod
    def _default_rules() -> List[RuleDefinition]:
        from app.schemas import RuleCondition

        return [
            RuleDefinition(
                rule_id="core.risk.high_value_transaction",
                name="High Value Transaction Flag",
                description="Flags transactions exceeding configured threshold for manual review",
                priority=50,
                weight=1.0,
                condition=RuleCondition(
                    field="input.amount",
                    operator="gt",
                    value=100_000,
                ),
                outcome={"result": "REVIEW", "review_level": "MANUAL", "risk_score": 0.75},
                reason_template="Amount {actual} exceeds threshold 100000 -> REVIEW",
                evidence_paths=["input.amount", "input.currency"],
            ),
            RuleDefinition(
                rule_id="core.compliance.sanctioned_country",
                name="Sanctioned Country Deny",
                priority=10,
                weight=3.0,
                condition=RuleCondition(
                    field="input.country_code",
                    operator="in",
                    value=["XX", "ZZ", "AX"],
                ),
                outcome={"result": "DENY", "reason_code": "COMPLIANCE_SANCTIONED", "risk_score": 1.0},
                reason_template="Country {actual} in sanctioned list -> DENY",
                evidence_paths=["input.country_code", "input.entity_id"],
            ),
            RuleDefinition(
                rule_id="core.trust.known_good_entity",
                name="Known Good Entity Approve",
                priority=100,
                weight=1.0,
                condition=RuleCondition(
                    field="input.entity_rating",
                    operator="gte",
                    value="A",
                ),
                outcome={"result": "APPROVE", "reason_code": "TRUSTED_ENTITY", "risk_score": 0.05},
                reason_template="Entity rating {actual} >= A -> APPROVE",
                evidence_paths=["input.entity_rating", "input.entity_id"],
            ),
            RuleDefinition(
                rule_id="core.velocity.repeated_high_risk",
                name="Repeated High Risk Request",
                priority=30,
                weight=2.0,
                condition=RuleCondition(
                    operator="and",
                    field="_",
                    value=None,
                    children=[
                        RuleCondition(field="input.attempt_count", operator="gte", value=3),
                        RuleCondition(field="input.failure_rate", operator="gt", value=0.5),
                    ],
                ),
                outcome={"result": "DENY", "reason_code": "VELOCITY_HIGH_RISK", "risk_score": 0.9},
                reason_template="Attempt count/failure rate threshold breached -> DENY",
                evidence_paths=["input.attempt_count", "input.failure_rate"],
            ),
            RuleDefinition(
                rule_id="core.business.standard_low_risk",
                name="Standard Low Risk Approve",
                priority=200,
                weight=0.5,
                condition=RuleCondition(
                    operator="and",
                    field="_",
                    value=None,
                    children=[
                        RuleCondition(field="input.risk_tier", operator="in", value=["LOW", "LOWEST"]),
                        RuleCondition(field="input.kyc_status", operator="eq", value="VERIFIED"),
                    ],
                ),
                outcome={"result": "APPROVE", "reason_code": "STANDARD_LOW_RISK", "risk_score": 0.01},
                reason_template="Low risk tier + KYC verified -> APPROVE",
                evidence_paths=["input.risk_tier", "input.kyc_status"],
            ),
        ]

    def _persist_pack_file(self, pack: RulePack) -> None:
        try:
            fname = f"{pack.pack_id}__{pack.version}.json".replace("/", "_")
            with open(self._rule_pack_dir / fname, "w", encoding="utf-8") as f:
                json.dump(pack.to_dict(), f, indent=2, default=str)
        except Exception as exc:
            logger.warning("Failed to persist rule pack file", exc_info=True)

    async def list_rule_packs(
        self, principal: Principal, only_active: Optional[bool] = None, page: PaginationParams | None = None
    ) -> tuple[List[RulePackResponse], int]:
        page = page or PaginationParams()
        async with db.session("list_packs") as session:
            q = select(RulePack)
            if only_active is not None:
                q = q.where(RulePack.active.is_(only_active))
            total_q = select(func.count()).select_from(q.subquery())
            total = (await session.execute(total_q)).scalar_one() or 0
            q = q.order_by(desc(RulePack.created_at)).offset(page.offset).limit(page.limit)
            rows = (await session.execute(q)).scalars().all()
            return [self._to_pack_response(r) for r in rows], total

    async def get_rule_pack(self, pack_id: str, version: Optional[str] = None) -> Optional[RulePackDetail]:
        async def _lookup() -> Optional[RulePackDetail]:
            async with db.session("get_pack") as session:
                q = select(RulePack).where(RulePack.pack_id == pack_id)
                if version:
                    q = q.where(RulePack.version == version)
                else:
                    q = q.where(RulePack.active.is_(True)).order_by(desc(RulePack.version))
                row = (await session.execute(q)).scalars().first()
                return self._to_pack_detail(row) if row else None

        return await cached(
            rule_cache,
            key=f"pack::{pack_id}::v::{version or 'latest'}",
            factory=_lookup,
            ttl=300,
        )

    def _to_pack_response(self, r: RulePack) -> RulePackResponse:
        d = r.to_dict()
        return RulePackResponse(**d, rule_count=len(r.rules or []))

    def _to_pack_detail(self, r: RulePack) -> RulePackDetail:
        d = r.to_dict()
        rules = [RuleDefinition(**x) for x in (r.rules or [])]
        payload = {**d, "rule_count": len(r.rules or []), "rules": rules}
        return RulePackDetail(**payload)

    async def create_rule_pack(self, principal: Principal, req: RulePackCreate) -> RulePackDetail:
        async with db.session("create_pack") as session:
            existing = (
                await session.execute(
                    select(RulePack).where(
                        and_(RulePack.pack_id == req.pack_id, RulePack.version == req.version)
                    )
                )
            ).scalars().first()
            if existing:
                audit_governance(
                    "rule_pack.create",
                    "EXISTS",
                    pack_id=req.pack_id,
                    version=req.version,
                    principal_id=principal.id,
                )
                return self._to_pack_detail(existing)
            if settings.rule_pack.governance_required and req.require_governance_approval:
                approved = principal.has_role("ADMIN") or principal.has_role("GOVERNANCE_APPROVER")
            else:
                approved = True
            pack = RulePack(
                pack_id=req.pack_id,
                version=req.version,
                name=req.name,
                description=req.description,
                owner=req.owner or principal.id,
                authority_boundary=req.authority_boundary,
                rules=[r.model_dump(mode="json") for r in req.rules],
                schema_version=req.schema_version,
                active=req.active,
                governance_approved=approved,
                approved_by=principal.id if approved else None,
                approved_at=_utcnow() if approved else None,
                tags=req.tags,
            )
            session.add(pack)
            audit_governance(
                "rule_pack.create",
                "APPROVED" if approved else "PENDING",
                pack_id=pack.pack_id,
                version=pack.version,
                principal_id=principal.id,
            )
            await session.flush()
            detail = self._to_pack_detail(pack)
            self._persist_pack_file(pack)
            return detail

    async def approve_rule_pack(
        self, principal: Principal, pack_id: str, version: str, approved: bool, comment: Optional[str] = None
    ) -> Optional[RulePackDetail]:
        async with db.session("approve_pack") as session:
            q = select(RulePack).where(
                and_(RulePack.pack_id == pack_id, RulePack.version == version)
            )
            row = (await session.execute(q)).scalars().first()
            if not row:
                return None
            row.governance_approved = approved
            row.approved_by = principal.id
            row.approved_at = _utcnow()
            audit_governance(
                "rule_pack.approve",
                "APPROVED" if approved else "DENIED",
                pack_id=pack_id,
                version=version,
                principal_id=principal.id,
                comment=comment,
            )
            return self._to_pack_detail(row)

    async def evaluate(self, principal: Principal, req: DecisionRequest) -> DecisionResponse:
        if req.request_id:
            ctx.set_request_id(req.request_id)
        if req.authority_boundary and req.authority_boundary != settings.governance.authority_boundary:
            if not principal.has_role("ADMIN") and not principal.has_role("SYSTEM"):
                from fastapi import HTTPException

                raise HTTPException(status_code=403, detail="Authority boundary mismatch")

        DECISIONS_IN_FLIGHT.inc()
        start = time.perf_counter()
        try:
            with _tracer.start_as_current_span(f"di.evaluate.{req.decision_type}") as span:
                annotate_span(
                    span,
                    rule_pack_id=req.rule_pack_id,
                    rule_pack_version=req.rule_pack_version or "latest",
                    decision_type=req.decision_type,
                    principal_id=principal.id,
                )
                pack_detail = await self.get_rule_pack(req.rule_pack_id, req.rule_pack_version)
                if not pack_detail:
                    from fastapi import HTTPException

                    set_span_outcome(span, False, "rule_pack_not_found")
                    DECISION_REQUESTS_TOTAL.labels(
                        rule_pack_id=req.rule_pack_id,
                        rule_pack_version=req.rule_pack_version or "latest",
                        decision_type=req.decision_type,
                        result="ERROR",
                    ).inc()
                    raise HTTPException(status_code=404, detail="Rule pack not found")
                if settings.rule_pack.governance_required and not pack_detail.governance_approved:
                    if not principal.has_role("ADMIN"):
                        from fastapi import HTTPException

                        set_span_outcome(span, False, "rule_pack_not_approved")
                        DECISION_REQUESTS_TOTAL.labels(
                            rule_pack_id=pack_detail.pack_id,
                            rule_pack_version=pack_detail.version,
                            decision_type=req.decision_type,
                            result="GOV_BLOCKED",
                        ).inc()
                        raise HTTPException(status_code=403, detail="Rule pack not governance approved")
                cache_key = None
                if req.enforce_determinism:
                    cache_key = (
                        f"{pack_detail.pack_id}|{pack_detail.version}|{req.decision_type}|"
                        + governance_checksum(
                            pack_detail.pack_id, pack_detail.version, req.decision_type,
                            req.input, req.context or {}, pack_detail.model_dump(mode="json").get("rules", [])
                        )
                    )
                    cached_result = await decision_cache.get(cache_key)
                    if isinstance(cached_result, dict):
                        set_span_outcome(span, True)
                        DECISION_REQUESTS_TOTAL.labels(
                            rule_pack_id=pack_detail.pack_id,
                            rule_pack_version=pack_detail.version,
                            decision_type=req.decision_type,
                            result=cached_result["result"],
                        ).inc()
                        dur = (time.perf_counter() - start) * 1000
                        DECISION_EVALUATION_DURATION.labels(
                            rule_pack_id=pack_detail.pack_id, decision_type=req.decision_type
                        ).observe(dur / 1000)
                        return DecisionResponse(**{**cached_result, "execution_ms": round(dur, 4)})

                result, confidence, explanation, matched, evaluations = evaluate_rules(
                    rules=pack_detail.rules,
                    context=req.context or {},
                    input_data=req.input,
                    rule_pack_id=pack_detail.pack_id,
                )
                dur_ms = (time.perf_counter() - start) * 1000
                DECISION_EVALUATION_DURATION.labels(
                    rule_pack_id=pack_detail.pack_id, decision_type=req.decision_type
                ).observe(dur_ms / 1000)
                DECISION_REQUESTS_TOTAL.labels(
                    rule_pack_id=pack_detail.pack_id,
                    rule_pack_version=pack_detail.version,
                    decision_type=req.decision_type,
                    result=result,
                ).inc()
                decision_id = str(uuid.uuid4())
                ctx.set_decision_id(decision_id)
                gchecksum = governance_checksum(
                    pack_detail.pack_id, pack_detail.version, req.decision_type,
                    req.input, req.context or {}, [r.model_dump(mode="json") for r in pack_detail.rules]
                )
                record = DecisionRecord(
                    decision_id=decision_id,
                    rule_pack_id=pack_detail.pack_id,
                    rule_pack_version=pack_detail.version,
                    decision_type=req.decision_type,
                    request_payload={"context": req.context, "input": req.input, "envelope": req.model_dump(mode="json", exclude_none=True)},
                    result=result,
                    confidence=float(confidence),
                    explanation=explanation,
                    rule_evaluations=[e.model_dump(mode="json") for e in evaluations],
                    matched_rules=matched,
                    principal_id=principal.id,
                    tenant_id=req.tenant_id,
                    authority_boundary=settings.governance.authority_boundary,
                    governance_checksum=gchecksum,
                    trace_id=ctx.get_trace_id(),
                    replay_safe=True,
                    workflow_id=req.workflow_id,
                    execution_ms=round(dur_ms, 4),
                )
                async with db.session("persist_decision") as session:
                    session.add(record)

                provenance_written = False
                bucket_location = None
                if req.write_provenance:
                    prov_payload = {
                        "decision_id": decision_id,
                        "rule_pack_id": pack_detail.pack_id,
                        "rule_pack_version": pack_detail.version,
                        "result": result,
                        "confidence": confidence,
                        "input": req.input,
                        "context": req.context,
                        "evaluations": [e.model_dump(mode="json") for e in evaluations],
                        "governance_checksum": gchecksum,
                        "principal": principal.id,
                        "timestamp": _utcnow().isoformat(),
                    }
                    prov_key = f"{decision_id}.{gchecksum[:16]}"
                    prov_resp = await ecosystem.bucket.write_provenance(
                        collection=f"decisions/{req.decision_type}",
                        key=prov_key,
                        payload=prov_payload,
                    )
                    provenance_written = bool(prov_resp.get("persisted"))
                    bucket_location = prov_resp.get("location")
                    digest = provenance_digest(f"decisions/{req.decision_type}", prov_key, prov_payload)
                    async with db.session("persist_provenance_record") as session:
                        session.add(
                            ProvenanceRecord(
                                provenance_id=str(uuid.uuid4()),
                                decision_id=decision_id,
                                collection=f"decisions/{req.decision_type}",
                                key=prov_key,
                                payload_digest=digest,
                                bucket_persisted=provenance_written,
                                bucket_location=bucket_location,
                                payload_snapshot=prov_payload,
                            )
                        )

                replay_trace_published = False
                if req.publish_replay_trace:
                    trace_payload = {
                        "decision_id": decision_id,
                        "rule_pack_id": pack_detail.pack_id,
                        "rule_pack_version": pack_detail.version,
                        "decision_type": req.decision_type,
                        "input": req.input,
                        "context": req.context,
                        "result": result,
                        "confidence": confidence,
                        "evaluations": [e.model_dump(mode="json") for e in evaluations],
                        "matched": matched,
                        "principal": principal.id,
                        "authority_boundary": settings.governance.authority_boundary,
                        "execution_ms": dur_ms,
                        "governance_checksum": gchecksum,
                        "replay_id": req.replay_id,
                        "workflow_id": req.workflow_id,
                        "correlation_id": req.execution_correlation_id,
                        "deterministic": req.enforce_determinism,
                    }
                    replay_resp = await ecosystem.replay.publish_trace(
                        trace_type=f"decision.{req.decision_type}",
                        payload=trace_payload,
                    )
                    replay_trace_published = bool(replay_resp.get("accepted"))
                    checksum = replay_trace_digest(decision_id, f"decision.{req.decision_type}", trace_payload)
                    async with db.session("persist_replay_trace") as session:
                        session.add(
                            ReplayTrace(
                                trace_record_id=str(uuid.uuid4()),
                                decision_id=decision_id,
                                trace_type=f"decision.{req.decision_type}",
                                published=replay_trace_published,
                                upstream_trace_id=replay_resp.get("trace_id"),
                                payload=trace_payload,
                                checksum=checksum,
                            )
                        )

                telemetry_published = False
                if req.emit_telemetry:
                    severity = "INFO"
                    if result == "DENY":
                        severity = "WARNING"
                    if confidence > 0.95:
                        severity = "CRITICAL" if result == "DENY" else "WARNING"
                    event_payload = {
                        "decision_id": decision_id,
                        "result": result,
                        "confidence": confidence,
                        "decision_type": req.decision_type,
                        "rule_pack_id": pack_detail.pack_id,
                        "rule_pack_version": pack_detail.version,
                        "matched_rules": [m["rule_id"] for m in matched],
                        "execution_ms": dur_ms,
                        "principal": principal.id,
                    }
                    tel_resp = await ecosystem.insightflow.emit_event(
                        event_type=f"decision.{result.lower()}",
                        severity=severity,
                        payload=event_payload,
                    )
                    telemetry_published = bool(tel_resp.get("accepted"))
                    async with db.session("persist_telemetry") as session:
                        session.add(
                            TelemetryEvent(
                                event_id=str(uuid.uuid4()),
                                decision_id=decision_id,
                                event_type=f"decision.{result.lower()}",
                                severity=severity,
                                published=telemetry_published,
                                payload=event_payload,
                            )
                        )
                audit_governance(
                    "decision.evaluate",
                    result,
                    decision_id=decision_id,
                    principal_id=principal.id,
                    rule_pack_id=pack_detail.pack_id,
                    rule_pack_version=pack_detail.version,
                )
                if req.workflow_id:
                    try:
                        await ecosystem.sarathi.signal_workflow(
                            workflow_id=req.workflow_id,
                            signal="DECISION_COMPLETED",
                            data={
                                "decision_id": decision_id,
                                "result": result,
                                "confidence": confidence,
                                "rule_pack_id": pack_detail.pack_id,
                            },
                        )
                    except Exception:
                        pass
                async with db.session("update_decision_flags") as session:
                    upd = await session.execute(
                        select(DecisionRecord).where(DecisionRecord.decision_id == decision_id)
                    )
                    r = upd.scalars().first()
                    if r:
                        r.provenance_written = provenance_written
                        r.replay_trace_published = replay_trace_published
                        r.telemetry_published = telemetry_published
                        r.bucket_location = bucket_location
                        await session.flush()

                set_span_outcome(span, True)
                workflow_signal = bool(req.workflow_id)
                integration_status = _classify_integration_status(
                    write_provenance=req.write_provenance,
                    publish_replay_trace=req.publish_replay_trace,
                    emit_telemetry=req.emit_telemetry,
                    workflow_signal=workflow_signal,
                    provenance_written=provenance_written,
                    replay_trace_published=replay_trace_published,
                    telemetry_published=telemetry_published,
                )
                response = DecisionResponse(
                    decision_id=decision_id,
                    rule_pack_id=pack_detail.pack_id,
                    rule_pack_version=pack_detail.version,
                    decision_type=req.decision_type,
                    result=result,
                    confidence=float(confidence),
                    explanation=explanation,
                    matched_rules=matched,
                    rule_evaluations=evaluations,
                    execution_ms=round(dur_ms, 4),
                    trace_id=ctx.get_trace_id(),
                    replay_safe=True,
                    governance_checksum=gchecksum,
                    provenance_written=provenance_written,
                    replay_trace_published=replay_trace_published,
                    telemetry_published=telemetry_published,
                    bucket_location=bucket_location,
                    created_at=_utcnow(),
                    authority_boundary=settings.governance.authority_boundary,
                    integration_status=integration_status,
                )
                if cache_key and req.enforce_determinism:
                    await decision_cache.set(cache_key, response.model_dump(mode="json"))
                return response
        finally:
            DECISIONS_IN_FLIGHT.dec()

    async def list_decisions(
        self,
        principal: Principal,
        page: PaginationParams,
        *,
        rule_pack_id: Optional[str] = None,
        decision_type: Optional[str] = None,
        result: Optional[str] = None,
        principal_id: Optional[str] = None,
        since: Optional[datetime] = None,
    ) -> tuple[List[DecisionResponse], int]:
        async with db.session("list_decisions") as session:
            q = select(DecisionRecord)
            conds = []
            if rule_pack_id:
                conds.append(DecisionRecord.rule_pack_id == rule_pack_id)
            if decision_type:
                conds.append(DecisionRecord.decision_type == decision_type)
            if result:
                conds.append(DecisionRecord.result == result)
            if principal_id:
                conds.append(DecisionRecord.principal_id == principal_id)
            if since:
                conds.append(DecisionRecord.created_at >= since)
            if not (principal.has_role("ADMIN") or principal.has_role("SYSTEM") or principal.has_role("AUDITOR")):
                conds.append(DecisionRecord.principal_id == principal.id)
            if conds:
                q = q.where(and_(*conds))
            total_q = select(func.count()).select_from(q.subquery())
            total = (await session.execute(total_q)).scalar_one() or 0
            q = q.order_by(desc(DecisionRecord.created_at)).offset(page.offset).limit(page.limit)
            rows = (await session.execute(q)).scalars().all()
            items: List[DecisionResponse] = []
            for r in rows:
                evals = []
                for e in r.rule_evaluations or []:
                    try:
                        from app.schemas import RuleEvaluation as RE
                        evals.append(RE(**e) if isinstance(e, dict) else e)
                    except Exception:
                        pass
                items.append(
                    DecisionResponse(
                        decision_id=r.decision_id,
                        rule_pack_id=r.rule_pack_id,
                        rule_pack_version=r.rule_pack_version,
                        decision_type=r.decision_type,
                        result=r.result,
                        confidence=r.confidence or 0.0,
                        explanation=r.explanation or "",
                        matched_rules=r.matched_rules or [],
                        rule_evaluations=evals,
                        execution_ms=r.execution_ms or 0.0,
                        trace_id=r.trace_id,
                        replay_safe=r.replay_safe,
                        governance_checksum=r.governance_checksum,
                        provenance_written=r.provenance_written,
                        replay_trace_published=r.replay_trace_published,
                        telemetry_published=r.telemetry_published,
                        bucket_location=r.bucket_location,
                        created_at=r.created_at.replace(tzinfo=None) if r.created_at else _utcnow(),
                        authority_boundary=r.authority_boundary,
                    )
                )
            return items, total

    async def get_decision(self, principal: Principal, decision_id: str) -> Optional[DecisionResponse]:
        async with db.session("get_decision") as session:
            r = (
                await session.execute(
                    select(DecisionRecord).where(DecisionRecord.decision_id == decision_id)
                )
            ).scalars().first()
            if not r:
                return None
            if not (principal.has_role("ADMIN") or principal.has_role("SYSTEM") or principal.has_role("AUDITOR")):
                if r.principal_id != principal.id:
                    return None
            evals = []
            for e in r.rule_evaluations or []:
                try:
                    from app.schemas import RuleEvaluation as RE
                    evals.append(RE(**e) if isinstance(e, dict) else e)
                except Exception:
                    pass
            return DecisionResponse(
                decision_id=r.decision_id,
                rule_pack_id=r.rule_pack_id,
                rule_pack_version=r.rule_pack_version,
                decision_type=r.decision_type,
                result=r.result,
                confidence=r.confidence or 0.0,
                explanation=r.explanation or "",
                matched_rules=r.matched_rules or [],
                rule_evaluations=evals,
                execution_ms=r.execution_ms or 0.0,
                trace_id=r.trace_id,
                replay_safe=r.replay_safe,
                governance_checksum=r.governance_checksum,
                provenance_written=r.provenance_written,
                replay_trace_published=r.replay_trace_published,
                telemetry_published=r.telemetry_published,
                bucket_location=r.bucket_location,
                created_at=r.created_at.replace(tzinfo=None) if r.created_at else _utcnow(),
                authority_boundary=r.authority_boundary,
            )


import time  # noqa: E402

di_service = DecisionIntelligenceService()
