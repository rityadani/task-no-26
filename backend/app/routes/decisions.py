from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.core.auth import Authorize, Principal, current_principal
from app.schemas import DecisionRequest, DecisionResponse, PaginationParams
from app.services.decision_service import di_service

router = APIRouter()


@router.post("/evaluate", status_code=200)
async def evaluate_decision(
    req: DecisionRequest,
    response: Response,
    principal: Principal = Depends(Authorize("DECISION_OPERATOR", "DECISION_REQUESTOR", "WORKFLOW_DRIVER")),
) -> Any:
    result = await di_service.evaluate(principal, req)
    response.headers["X-Decision-ID"] = result.decision_id
    if result.governance_checksum:
        response.headers["X-Governance-Checksum"] = result.governance_checksum
    return result.model_dump(mode="json")


@router.get("")
async def list_decisions(
    rule_pack_id: Optional[str] = Query(None),
    decision_type: Optional[str] = Query(None),
    result: Optional[str] = Query(None),
    principal_id: Optional[str] = Query(None),
    since: Optional[datetime] = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    principal: Principal = Depends(Authorize("READER", "AUDITOR", "DECISION_OPERATOR")),
) -> Any:
    page = PaginationParams(limit=limit, offset=offset)
    items, total = await di_service.list_decisions(
        principal, page, rule_pack_id=rule_pack_id, decision_type=decision_type,
        result=result, principal_id=principal_id, since=since,
    )
    return {
        "items": [i.model_dump(mode="json") for i in items],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.get("/{decision_id}")
async def get_decision(
    decision_id: str,
    principal: Principal = Depends(Authorize("READER", "AUDITOR", "DECISION_OPERATOR")),
) -> Any:
    d = await di_service.get_decision(principal, decision_id)
    if d:
        return d.model_dump(mode="json")
    raise HTTPException(status_code=404, detail="Decision not found")
