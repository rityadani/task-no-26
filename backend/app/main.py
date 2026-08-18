from __future__ import annotations

import hashlib
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable

from fastapi import FastAPI, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response as FastAPIResponse
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from app.core.auth import (
    ANONYMOUS_PRINCIPAL,
    Principal,
    authenticate_request,
    audit_governance,
    current_principal,
)
from app.core.cache import response_cache
from app.core.config import settings
from app.core.database import db
from app.core.logging_setup import bind_logger, logger
from app.core.metrics import (
    REQUESTS_IN_FLIGHT,
    REQUEST_DURATION,
    REQUEST_SIZE,
    RESPONSE_SIZE,
    REQUEST_TOTAL,
    get_metrics_payload,
    METRICS_CONTENT_TYPE,
)
from app.core.security import secret_manager
from app.core.tracing import (
    ctx,
    get_tracer,
    setup_tracing,
    span_attrs_from_ctx,
    trace_headers,
    _hex16,
    _hex32,
)
from app.ecosystem import ecosystem
from app.routes import decisions, governance, health, packs, runtime, telemetry
from app.schemas import ErrorResponse
from app.services.decision_service import di_service
from app.services.health_service import health_service


def _gen_trace_id() -> str:
    return _hex32(int.from_bytes(uuid.uuid4().bytes[:16], "big"))


def _gen_span_id() -> str:
    return _hex16(int.from_bytes(uuid.uuid4().bytes[:8], "big"))


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    setup_tracing()
    db.init()
    try:
        await db.create_tables()
    except Exception as exc:
        logger.error("DB table creation failed", exc_info=True)
    await ecosystem.startup()
    try:
        await di_service.ensure_default_rule_pack()
    except Exception as exc:
        logger.error("Default rule pack initialization failed", exc_info=True)
    try:
        audit_governance(
            "runtime.startup",
            "STARTED",
            instance_id=settings.meta.instance_id,
            version=settings.meta.service_version,
        )
    except Exception:
        pass
    logger.info(
        "TANTRA Decision Intelligence started",
        extra={
            "service": settings.meta.service_name,
            "version": settings.meta.service_version,
            "instance": settings.meta.instance_id,
            "env": settings.meta.env,
            "authority_boundary": settings.governance.authority_boundary,
        },
    )
    yield
    await ecosystem.shutdown()
    await db.close()
    logger.info("TANTRA Decision Intelligence shutdown complete")


app = FastAPI(
    title="TANTRA Decision Intelligence Service",
    description=(
        "Governed, deterministic Decision Intelligence capability inside the "
        "BHIV TANTRA ecosystem. Integrates Rajya governance, Bucket provenance, "
        "Replay execution traces, InsightFlow telemetry, Sarathi workflows, "
        "and Runtime Registry contracts."
    ),
    version=settings.meta.service_version,
    lifespan=lifespan,
    openapi_url="/openapi.json" if settings.meta.env != "production" else None,
    docs_url="/docs" if settings.meta.env != "production" else None,
    redoc_url="/redoc" if settings.meta.env != "production" else None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.app.cors_origins or ["*"],
    allow_credentials=settings.app.cors_credentials,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "Accept",
        "X-Request-ID",
        "X-BHIV-API-KEY",
        "X-BHIV-INTERNAL",
        "Traceparent",
        "Tracestate",
        "Baggage",
    ],
    expose_headers=[
        "X-Request-ID",
        "X-Decision-ID",
        "Traceparent",
        "Tracestate",
        "X-Governance-Checksum",
    ],
    max_age=600,
)


class _RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> FastAPIResponse:
        if request.method == "OPTIONS":
            return await call_next(request)
        rid = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        trace_id = request.headers.get("traceparent")
        if trace_id and len(trace_id) >= 32:
            # 00-<traceid 32hex>-<spanid 16hex>-<flags>
            parts = trace_id.split("-")
            t_id = parts[1] if len(parts) >= 2 else _gen_trace_id()
            s_id = parts[2] if len(parts) >= 3 else _gen_span_id()
        else:
            t_id = _gen_trace_id()
            s_id = _gen_span_id()
        tok_t, tok_s = ctx.set_trace_ids(t_id, s_id)
        tok_r = ctx.set_request_id(rid)
        request.state.request_id = rid
        request.state.trace_id = t_id
        request.state.span_id = s_id
        REQUESTS_IN_FLIGHT.inc()
        t0 = time.perf_counter()
        route = request.url.path or "/"
        try:
            response = await call_next(request)
        finally:
            REQUESTS_IN_FLIGHT.dec()
            ctx.reset_trace_ids((tok_t, tok_s))
        dur = time.perf_counter() - t0
        status_code = getattr(response, "status_code", 500)
        principal = getattr(request.state, "principal", None)
        REQUEST_TOTAL.labels(
            method=request.method,
            route=route,
            status_code=str(status_code),
            principal=principal.id if isinstance(principal, Principal) else "anonymous",
        ).inc()
        REQUEST_DURATION.labels(method=request.method, route=route).observe(dur)
        try:
            cl = request.headers.get("content-length")
            if cl and cl.isdigit():
                REQUEST_SIZE.labels(method=request.method, route=route).observe(int(cl))
        except Exception:
            pass
        try:
            cl = response.headers.get("content-length")
            if cl and cl.isdigit():
                RESPONSE_SIZE.labels(method=request.method, route=route, status_code=str(status_code)).observe(
                    int(cl)
                )
        except Exception:
            pass
        response.headers["X-Request-ID"] = rid
        response.headers.update(trace_headers(trace_id=t_id, span_id=s_id))
        return response


app.add_middleware(_RequestContextMiddleware)


@app.middleware("http")
async def auth_middleware(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    open_routes = {
        "/health", "/health/live", "/health/ready", "/metrics", "/",
        "/openapi.json", "/docs", "/redoc", "/docs/oauth2-redirect",
    }
    if request.url.path in open_routes or request.url.path.startswith("/docs") or request.url.path.startswith("/redoc"):
        return await call_next(request)
    try:
        principal = await authenticate_request(
            request,
            authorization=request.headers.get("authorization"),
            x_bhiv_api_key=request.headers.get(settings.auth.api_key_header) or request.headers.get(settings.auth.api_key_header.lower()),
            x_bhiv_internal=request.headers.get("X-BHIV-INTERNAL") or request.headers.get("x-bhiv-internal"),
        )
    except Exception as exc:
        if isinstance(exc, JSONResponse):
            return exc
        from fastapi import HTTPException
        if isinstance(exc, HTTPException):
            body = ErrorResponse(
                code=exc.detail.get("code", "AUTH_ERROR") if isinstance(exc.detail, dict) else "AUTH_ERROR",
                message=exc.detail.get("message", str(exc.detail)) if isinstance(exc.detail, dict) else str(exc.detail),
                trace_id=ctx.get_trace_id(),
                request_id=ctx.get_request_id(),
                details=exc.detail if isinstance(exc.detail, dict) else None,
            )
            return JSONResponse(status_code=exc.status_code, content=body.model_dump(mode="json"), headers=exc.headers or {})
        body = ErrorResponse(
            code="AUTH_ERROR", message="Authentication required", trace_id=ctx.get_trace_id(),
            request_id=ctx.get_request_id(),
        )
        return JSONResponse(status_code=401, content=body.model_dump(mode="json"))
    request.state.principal = principal
    return await call_next(request)


@app.exception_handler(RequestValidationError)
async def _validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    log = bind_logger(request_id=ctx.get_request_id())
    log.warning("Request validation failed", extra={"errors": exc.errors()})
    body = ErrorResponse(
        code="VALIDATION_ERROR",
        message="Request validation failed",
        trace_id=ctx.get_trace_id(),
        request_id=ctx.get_request_id(),
        details={"errors": exc.errors()},
    )
    return JSONResponse(status_code=422, content=body.model_dump(mode="json"))


@app.exception_handler(Exception)
async def _unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
    log = bind_logger(request_id=ctx.get_request_id(), decision_id=ctx.get_decision_id())
    log.error("Unhandled exception processing request", exc_info=True)
    if isinstance(exc, JSONResponse):
        return exc
    body = ErrorResponse(
        code="INTERNAL_ERROR",
        message="Internal service error",
        trace_id=ctx.get_trace_id(),
        request_id=ctx.get_request_id(),
        details={"type": type(exc).__name__} if settings.meta.env != "production" else None,
    )
    return JSONResponse(status_code=500, content=body.model_dump(mode="json"))


@app.get("/", tags=["info"])
async def index() -> dict[str, Any]:
    return {
        "service": settings.meta.service_name,
        "version": settings.meta.service_version,
        "instance_id": settings.meta.instance_id,
        "env": settings.meta.env,
        "authority_boundary": settings.governance.authority_boundary,
        "capability": "TANTRA Decision Intelligence",
        "contracts": [
            "rajya.authority.v1",
            "bucket.provenance.v1",
            "replay.traces.v1",
            "insightflow.telemetry.v1",
            "sarathi.workflow.v1",
            "registry.runtime.v1",
        ],
        "timestamp": _utcnow().isoformat(),
    }


@app.get("/metrics", tags=["observability"], include_in_schema=False)
async def metrics_endpoint() -> Response:
    return Response(
        content=get_metrics_payload(),
        media_type=METRICS_CONTENT_TYPE,
    )


@app.get("/health", tags=["health"])
async def health_check() -> Any:
    return (await health_service.collect()).model_dump(mode="json")


@app.get("/health/live", tags=["health"])
async def liveness() -> dict[str, Any]:
    return {"status": "alive", "service": settings.meta.service_name, "instance": settings.meta.instance_id}


@app.get("/health/ready", tags=["health"])
async def readiness() -> dict[str, Any]:
    ok = await db.health()
    return {
        "ready": bool(ok),
        "service": settings.meta.service_name,
        "instance": settings.meta.instance_id,
        "database": ok,
    }


app.include_router(health.router, prefix="/api/v1/health", tags=["health-v1"])
app.include_router(packs.router, prefix="/api/v1/rule-packs", tags=["rule-packs-v1"])
app.include_router(decisions.router, prefix="/api/v1/decisions", tags=["decisions-v1"])
app.include_router(runtime.router, prefix="/api/v1/runtime", tags=["runtime-v1"])
app.include_router(telemetry.router, prefix="/api/v1/telemetry", tags=["telemetry-v1"])
app.include_router(governance.router, prefix="/api/v1/governance", tags=["governance-v1"])


from fastapi import Depends as _FastAPIDepends  # noqa: E402


@app.get("/api/v1/principal", tags=["auth"])
async def whoami(
    principal: Principal = _FastAPIDepends(current_principal),
) -> dict[str, Any]:
    return {
        "id": principal.id,
        "type": principal.type,
        "roles": principal.roles,
        "scopes": principal.scopes,
        "tenant": principal.tenant,
        "authority_boundary": principal.authority_boundary,
        "auth_method": principal.auth_method,
    }


try:
    if settings.tracing.enabled:
        FastAPIInstrumentor.instrument_app(app, tracer_provider=None)
except Exception:
    pass
