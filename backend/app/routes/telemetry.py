from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Authorize, Principal
from app.core.database import db, get_db_session
from app.models import TelemetryEvent
from app.schemas import TelemetryEventResponse

router = APIRouter()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@router.get("/events", response_model=dict)
async def list_events(
    event_type: Optional[str] = Query(None),
    severity: Optional[str] = Query(None),
    decision_id: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    principal: Principal = Depends(Authorize("READER", "AUDITOR", "OBSERVER")),
) -> Any:
    async with db.session("list_telemetry_events") as session:
        q = select(TelemetryEvent)
        conds = []
        if event_type:
            conds.append(TelemetryEvent.event_type == event_type)
        if severity:
            conds.append(TelemetryEvent.severity == severity)
        if decision_id:
            conds.append(TelemetryEvent.decision_id == decision_id)
        if conds:
            q = q.where(and_(*conds))
        total_q = select(func.count()).select_from(q.subquery())
        total = (await session.execute(total_q)).scalar_one() or 0
        q = q.order_by(desc(TelemetryEvent.created_at)).offset(offset).limit(limit)
        rows = (await session.execute(q)).scalars().all()
        return {
            "items": [
                TelemetryEventResponse(
                    event_id=r.event_id,
                    decision_id=r.decision_id,
                    event_type=r.event_type,
                    severity=r.severity,
                    published=r.published,
                    payload=r.payload or {},
                    created_at=r.created_at,
                ).model_dump(mode="json")
                for r in rows
            ],
            "total": total,
            "limit": limit,
            "offset": offset,
        }


@router.get("/summary", response_model=dict)
async def telemetry_summary(
    principal: Principal = Depends(Authorize("READER", "AUDITOR", "OBSERVER")),
) -> Any:
    async with db.session("telemetry_summary") as session:
        q = select(
            TelemetryEvent.event_type,
            TelemetryEvent.severity,
            func.count(TelemetryEvent.id),
        ).group_by(TelemetryEvent.event_type, TelemetryEvent.severity)
        rows = (await session.execute(q)).all()
        return {
            "by_type_and_severity": [
                {"event_type": r[0], "severity": r[1], "count": r[2]} for r in rows
            ],
            "severity_counts": {
                s: sum(r[2] for r in rows if r[1] == s) for s in sorted({r[1] for r in rows})
            },
        }
