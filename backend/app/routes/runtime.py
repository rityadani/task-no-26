from __future__ import annotations

import hashlib
from typing import Any

from fastapi import APIRouter, Depends

from app.core.auth import Authorize, Principal, current_principal
from app.core.config import settings
from app.ecosystem import ecosystem

router = APIRouter()


@router.get("/info")
async def runtime_info(
    principal: Principal = Depends(Authorize("READER", "OBSERVER", "DECISION_OPERATOR")),
) -> Any:
    contracts = (await ecosystem.rajya.get_contracts(settings.meta.service_name)).get("contracts", [])
    config_blob = "|".join(
        [
            settings.meta.service_name,
            settings.meta.service_version,
            settings.meta.instance_id,
            settings.meta.env,
            settings.governance.authority_boundary,
            settings.rule_pack.version,
        ]
    )
    config_hash = hashlib.sha256(config_blob.encode()).hexdigest()
    return {
        "service": settings.meta.service_name,
        "version": settings.meta.service_version,
        "instance_id": settings.meta.instance_id,
        "env": settings.meta.env,
        "authority_boundary": settings.governance.authority_boundary,
        "contracts": contracts,
        "capabilities": [
            "decision.evaluate",
            "rule.pack.manage",
            "provenance.write",
            "replay.trace.publish",
            "telemetry.emit",
            "workflow.signal",
            "runtime.registry",
        ],
        "governance": {
            "enforce_checks": settings.governance.enforce_checks,
            "audit_log_all": settings.governance.audit_log_all,
            "rule_pack_approval_required": settings.rule_pack.governance_required,
        },
        "config_hash": config_hash,
    }


@router.post("/heartbeat")
async def heartbeat(
    principal: Principal = Depends(Authorize("SYSTEM", "WORKFLOW_DRIVER", "DECISION_OPERATOR")),
) -> Any:
    from app.services.health_service import health_service
    h = await health_service.collect()
    return {
        "ok": True,
        "service": settings.meta.service_name,
        "instance": settings.meta.instance_id,
        "status": h.status,
        "uptime_seconds": h.uptime_seconds,
    }


@router.post("/register")
async def register(
    principal: Principal = Depends(Authorize("ADMIN", "SYSTEM", "REGISTRY_READER")),
) -> Any:
    return await ecosystem.registry.register_runtime()
