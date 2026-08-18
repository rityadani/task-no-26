from __future__ import annotations

import contextvars
from typing import Any, Dict, Optional, Tuple

from opentelemetry import trace, baggage
from opentelemetry.sdk.resources import Resource, SERVICE_NAME, SERVICE_VERSION, DEPLOYMENT_ENVIRONMENT
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter
from opentelemetry.sdk.trace import sampling as _sampling
from opentelemetry.trace import Span, Status, StatusCode, Link, INVALID_SPAN_CONTEXT

from app.core.config import settings

_TRACE_ID = contextvars.ContextVar("tantra_trace_id", default="00000000000000000000000000000000")
_SPAN_ID = contextvars.ContextVar("tantra_span_id", default="0000000000000000")
_REQUEST_ID = contextvars.ContextVar("tantra_request_id", default=None)
_DECISION_ID = contextvars.ContextVar("tantra_decision_id", default=None)
_PRINCIPAL = contextvars.ContextVar("tantra_principal", default=None)
_AUTHORITY_BOUNDARY = contextvars.ContextVar(
    "tantra_authority_boundary",
    default=settings.governance.authority_boundary,
)


TANTRA_TRACE_KEY = "bhiv.tantra.trace"
TANTRA_DECISION_KEY = "bhiv.tantra.decision_id"
TANTRA_PRINCIPAL_KEY = "bhiv.tantra.principal"
TANTRA_SERVICE_KEY = "bhiv.tantra.service"
TANTRA_ENV_KEY = "bhiv.tantra.env"
TANTRA_AUTHORITY_KEY = "bhiv.tantra.authority_boundary"
TANTRA_VERSION_KEY = "bhiv.tantra.service_version"


def _hex16(i: int) -> str:
    return format(i, "016x")


def _hex32(i: int) -> str:
    return format(i, "032x")


class _TantraContext:
    @staticmethod
    def set_trace_ids(trace_id: str, span_id: str) -> Tuple[Any, Any]:
        t = _TRACE_ID.set(trace_id)
        s = _SPAN_ID.set(span_id)
        return t, s

    @staticmethod
    def reset_trace_ids(tokens) -> None:
        _TRACE_ID.reset(tokens[0])
        _SPAN_ID.reset(tokens[1])

    @staticmethod
    def get_trace_id() -> str:
        return _TRACE_ID.get()

    @staticmethod
    def get_span_id() -> str:
        return _SPAN_ID.get()

    @staticmethod
    def set_request_id(req_id: str) -> Any:
        return _REQUEST_ID.set(req_id)

    @staticmethod
    def get_request_id() -> Optional[str]:
        return _REQUEST_ID.get()

    @staticmethod
    def set_decision_id(did: str) -> Any:
        return _DECISION_ID.set(did)

    @staticmethod
    def get_decision_id() -> Optional[str]:
        return _DECISION_ID.get()

    @staticmethod
    def set_principal(p: str) -> Any:
        return _PRINCIPAL.set(p)

    @staticmethod
    def get_principal() -> Optional[str]:
        return _PRINCIPAL.get()

    @staticmethod
    def get_authority_boundary() -> str:
        return _AUTHORITY_BOUNDARY.get()


ctx = _TantraContext()

_tracer_provider: Optional[TracerProvider] = None
_initialized = False


def _build_resource() -> Resource:
    return Resource.create(
        {
            SERVICE_NAME: settings.tracing.service_name or settings.meta.service_name,
            SERVICE_VERSION: settings.meta.service_version,
            DEPLOYMENT_ENVIRONMENT: settings.meta.env,
            "bhiv.tantra.instance_id": settings.meta.instance_id,
            "bhiv.tantra.authority_boundary": settings.governance.authority_boundary,
        }
    )


def setup_tracing() -> None:
    global _tracer_provider, _initialized
    if _initialized:
        return
    _initialized = True
    if not settings.tracing.enabled:
        _tracer_provider = TracerProvider(resource=_build_resource(), sampler=_sampling.ALWAYS_OFF)
        trace.set_tracer_provider(_tracer_provider)
        return
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        sample_rate = max(0.0, min(1.0, float(settings.tracing.sample_rate)))
        sampler = _sampling.TraceIdRatioBased(sample_rate)
        provider = TracerProvider(resource=_build_resource(), sampler=sampler)
        try:
            otlp = OTLPSpanExporter(endpoint=settings.tracing.otlp_endpoint)
            provider.add_span_processor(BatchSpanProcessor(otlp))
        except Exception:
            provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))
        trace.set_tracer_provider(provider)
        _tracer_provider = provider
    except Exception:
        _tracer_provider = TracerProvider(resource=_build_resource(), sampler=_sampling.ALWAYS_OFF)
        trace.set_tracer_provider(_tracer_provider)


def get_tracer(name: Optional[str] = None) -> trace.Tracer:
    if not _initialized:
        setup_tracing()
    return trace.get_tracer(name or settings.meta.service_name, settings.meta.service_version)


def annotate_span(span: Span, **attrs: Any) -> None:
    if span and span.is_recording():
        for k, v in attrs.items():
            try:
                span.set_attribute(k, v)
            except Exception:
                pass


def set_span_outcome(span: Span, success: bool, message: Optional[str] = None) -> None:
    if not span or not span.is_recording():
        return
    if success:
        span.set_status(Status(StatusCode.OK))
    else:
        span.set_status(Status(StatusCode.ERROR, message or "error"))


def baggage_headers() -> Dict[str, str]:
    decision_id = ctx.get_decision_id() or ""
    principal = ctx.get_principal() or ""
    return {
        "baggage": ",".join(
            x
            for x in [
                f"{TANTRA_SERVICE_KEY}={settings.meta.service_name}",
                f"{TANTRA_ENV_KEY}={settings.meta.env}",
                f"{TANTRA_VERSION_KEY}={settings.meta.service_version}",
                f"{TANTRA_AUTHORITY_KEY}={ctx.get_authority_boundary()}",
                decision_id and f"{TANTRA_DECISION_KEY}={decision_id}",
                principal and f"{TANTRA_PRINCIPAL_KEY}={principal}",
            ]
            if x
        )
    }


def trace_headers(trace_id: Optional[str] = None, span_id: Optional[str] = None) -> Dict[str, str]:
    t = trace_id or ctx.get_trace_id()
    s = span_id or ctx.get_span_id()
    result: Dict[str, str] = {}
    if t and t != "0" * 32 and s and s != "0" * 16:
        result["traceparent"] = f"00-{t}-{s}-01"
    result.update(baggage_headers())
    return result


def span_attrs_from_ctx(**extra: Any) -> Dict[str, Any]:
    attrs: Dict[str, Any] = {
        "bhiv.tantra.service": settings.meta.service_name,
        "bhiv.tantra.env": settings.meta.env,
        "bhiv.tantra.instance_id": settings.meta.instance_id,
        "bhiv.tantra.authority_boundary": ctx.get_authority_boundary(),
    }
    for k, fn in (
        ("bhiv.tantra.request_id", ctx.get_request_id),
        ("bhiv.tantra.decision_id", ctx.get_decision_id),
        ("enduser.id", ctx.get_principal),
    ):
        v = fn()
        if v:
            attrs[k] = v
    attrs.update(extra)
    return attrs
