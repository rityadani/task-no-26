from __future__ import annotations

from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.auth import Authorize, Principal, current_principal
from app.schemas import (
    GovernanceApprovalRequest,
    PaginationParams,
    RulePackCreate,
    RulePackDetail,
    RulePackResponse,
)
from app.services.decision_service import di_service

router = APIRouter()


@router.get("")
async def list_packs(
    only_active: Optional[bool] = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    principal: Principal = Depends(Authorize("READER", "DECISION_OPERATOR")),
) -> Any:
    items, total = await di_service.list_rule_packs(
        principal, only_active=only_active, page=PaginationParams(limit=limit, offset=offset)
    )
    return {"items": [i.model_dump(mode="json") for i in items], "total": total, "limit": limit, "offset": offset}


@router.get("/{pack_id}")
async def get_pack_detail(
    pack_id: str,
    version: Optional[str] = Query(None),
    principal: Principal = Depends(Authorize("READER", "DECISION_OPERATOR")),
) -> Any:
    pack = await di_service.get_rule_pack(pack_id, version)
    if pack:
        return pack.model_dump(mode="json")
    raise HTTPException(status_code=404, detail="Rule pack not found")


@router.post("", status_code=201)
async def create_pack(
    req: RulePackCreate,
    principal: Principal = Depends(Authorize("RULE_PACK_EDITOR", "ADMIN", "DECISION_INTELLIGENCE_OPERATOR")),
) -> Any:
    return (await di_service.create_rule_pack(principal, req)).model_dump(mode="json")


@router.post("/approve")
async def approve_pack(
    req: GovernanceApprovalRequest,
    principal: Principal = Depends(Authorize("GOVERNANCE_APPROVER", "ADMIN")),
) -> Any:
    result = await di_service.approve_rule_pack(
        principal, req.pack_id, req.version, req.approved, req.comment
    )
    if result:
        return result.model_dump(mode="json")
    raise HTTPException(status_code=404, detail="Rule pack not found")
