from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app.core.auth import Authorize, Principal, current_principal
from app.services.health_service import health_service

router = APIRouter()


@router.get("")
async def v1_health(
    principal: Principal = Depends(Authorize("READER", "AUDITOR", "OBSERVER")),
) -> Any:
    resp = await health_service.collect()
    return resp.model_dump(mode="json")
