from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, desc, func, select

from app.core.auth import Authorize, Principal
from app.core.database import db
from app.models import GovernanceAudit
from app.schemas import PaginationParams

router = APIRouter()


@router.get("/audits", response_model=dict)
async def audit_log(
    action: Optional[str] = Query(None),
    decision: Optional[str] = Query(None),
    authority_boundary: Optional[str] = Query(None),
    principal_id: Optional[str] = Query(None),
    decision_id: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    principal: Principal = Depends(Authorize("AUDITOR", "ADMIN", "GOVERNANCE_APPROVER")),
) -> Any:
    async with db.session("governance_audit_log") as session:
        q = select(GovernanceAudit)
        conds = []
        if action:
            conds.append(GovernanceAudit.action == action)
        if decision:
            conds.append(GovernanceAudit.decision == decision)
        if authority_boundary:
            conds.append(GovernanceAudit.authority_boundary == authority_boundary)
        if principal_id:
            conds.append(GovernanceAudit.principal_id == principal_id)
        if decision_id:
            conds.append(GovernanceAudit.decision_id == decision_id)
        if conds:
            q = q.where(and_(*conds))
        total_q = select(func.count()).select_from(q.subquery())
        total = (await session.execute(total_q)).scalar_one() or 0
        q = q.order_by(desc(GovernanceAudit.created_at)).offset(offset).limit(limit)
        rows = (await session.execute(q)).scalars().all()
        return {
            "items": [
                {
                    "audit_id": r.audit_id,
                    "action": r.action,
                    "decision": r.decision,
                    "authority_boundary": r.authority_boundary,
                    "principal_id": r.principal_id,
                    "decision_id": r.decision_id,
                    "details": r.details,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                }
                for r in rows
            ],
            "total": total,
            "limit": limit,
            "offset": offset,
        }


@router.get("/boundary", response_model=dict)
async def boundary_info(
    principal: Principal = Depends(Authorize("READER", "AUDITOR", "OBSERVER")),
) -> Any:
    from app.core.config import settings
    return {
        "authority_boundary": settings.governance.authority_boundary,
        "enforce_checks": settings.governance.enforce_checks,
        "audit_log_all": settings.governance.audit_log_all,
        "service": settings.meta.service_name,
        "service_version": settings.meta.service_version,
        "instance_id": settings.meta.instance_id,
    }
