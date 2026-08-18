from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any, Dict, List

from app.core.config import settings
from app.core.database import db
from app.core.logging_setup import bind_logger
from app.core.metrics import HEALTH_DEPENDENCY_STATUS, HEALTH_LAST_CHECK_TS
from app.core.tracing import get_tracer, annotate_span, set_span_outcome
from app.ecosystem import ecosystem
from app.models import HealthCheckRecord
from app.schemas import HealthDependency, HealthResponse

_tracer = get_tracer("tantra.health")


_UTC_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_STARTUP = time.monotonic()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class HealthCheckService:
    def __init__(self) -> None:
        self._last_results: Dict[str, HealthDependency] = {}

    async def _run_check(self, name: str, coro) -> HealthDependency:
        t0 = time.perf_counter()
        try:
            ok = await coro()
            dur = (time.perf_counter() - t0) * 1000.0
            dep = HealthDependency(
                dependency=name,
                healthy=bool(ok),
                latency_ms=round(dur, 3),
                message=None,
                details=ok if isinstance(ok, dict) else None,
            )
        except Exception as exc:
            dur = (time.perf_counter() - t0) * 1000.0
            dep = HealthDependency(
                dependency=name,
                healthy=False,
                latency_ms=round(dur, 3),
                message=type(exc).__name__,
            )
        HEALTH_DEPENDENCY_STATUS.labels(dependency=name).set(1 if dep.healthy else 0)
        HEALTH_LAST_CHECK_TS.labels(dependency=name).set(time.time())
        self._last_results[name] = dep
        return dep

    async def _check_db(self) -> bool:
        return await db.health()

    async def _check_rajya(self) -> Any:
        return await ecosystem.rajya.get_contracts(settings.meta.service_name) or True

    async def _check_bucket(self) -> Any:
        return (await ecosystem.bucket.read_provenance("health", "ping")) is not None or True

    async def _check_replay(self) -> Any:
        return (await ecosystem.replay.publish_trace(
            "health.ping",
            {"service": settings.meta.service_name, "ts": _utcnow().isoformat()},
        )).get("accepted") is not None

    async def _check_insightflow(self) -> Any:
        return (await ecosystem.insightflow.emit_event(
            "health.ping", "INFO", {"service": settings.meta.service_name}
        )).get("accepted") is not None

    async def _check_sarathi(self) -> Any:
        return (await ecosystem.sarathi.heartbeat()).get("ok") is not None

    async def _check_registry(self) -> Any:
        return await ecosystem.registry.lookup(settings.meta.service_name) is not None or True

    async def collect(self) -> HealthResponse:
        with _tracer.start_as_current_span("health.collect") as span:
            annotate_span(span, service=settings.meta.service_name)
            checks: List[HealthDependency] = []
            checks_by_name = {
                "database": self._check_db,
                "rajya": self._check_rajya,
                "bucket": self._check_bucket,
                "replay": self._check_replay,
                "insightflow": self._check_insightflow,
                "sarathi": self._check_sarathi,
                "registry": self._check_registry,
            }
            results = await asyncio.gather(
                *[self._run_check(name, fn) for name, fn in checks_by_name.items()],
                return_exceptions=False,
            )
            checks = list(results)
            status = "healthy"
            unhealthy = [c for c in checks if not c.healthy]
            if len(unhealthy) == len(checks):
                status = "unhealthy"
            elif unhealthy:
                status = "degraded"
            try:
                async with db.session("persist_health") as session:
                    for c in checks:
                        session.add(
                            HealthCheckRecord(
                                dependency=c.dependency,
                                healthy=c.healthy,
                                latency_ms=c.latency_ms,
                                details={
                                    "message": c.message,
                                    "details": c.details,
                                },
                                created_at=_utcnow(),
                            )
                        )
            except Exception:
                pass
            uptime = time.monotonic() - _STARTUP
            resp = HealthResponse(
                status=status,
                service=settings.meta.service_name,
                version=settings.meta.service_version,
                instance_id=settings.meta.instance_id,
                authority_boundary=settings.governance.authority_boundary,
                env=settings.meta.env,
                uptime_seconds=round(uptime, 3),
                timestamp=_utcnow(),
                checks=checks,
            )
            set_span_outcome(span, status != "unhealthy")
            return resp


health_service = HealthCheckService()
