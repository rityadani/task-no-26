from __future__ import annotations

from typing import Dict
from prometheus_client import (
    Counter,
    Gauge,
    Histogram,
    Summary,
    CollectorRegistry,
    generate_latest,
    CONTENT_TYPE_LATEST,
)

from app.core.config import settings

_REGISTRY = CollectorRegistry(auto_describe=True)

_NAMESPACE = "tantra_di"
_SUBSYSTEM = settings.meta.service_name.replace("-", "_")


def _pref(name: str) -> str:
    return f"{_NAMESPACE}_{name}"


SERVICE_INFO = Gauge(
    _pref("service_info"),
    "TANTRA Decision Intelligence service metadata",
    ["service_name", "service_version", "instance_id", "env", "authority_boundary"],
    registry=_REGISTRY,
)
SERVICE_INFO.labels(
    service_name=settings.meta.service_name,
    service_version=settings.meta.service_version,
    instance_id=settings.meta.instance_id,
    env=settings.meta.env,
    authority_boundary=settings.governance.authority_boundary,
).set(1)

REQUEST_TOTAL = Counter(
    _pref("http_requests_total"),
    "Total HTTP requests processed",
    ["method", "route", "status_code", "principal"],
    registry=_REGISTRY,
)
REQUEST_DURATION = Histogram(
    _pref("http_request_duration_seconds"),
    "HTTP request duration in seconds",
    ["method", "route"],
    buckets=[0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0],
    registry=_REGISTRY,
)
REQUEST_SIZE = Summary(
    _pref("http_request_size_bytes"),
    "HTTP request size in bytes",
    ["method", "route"],
    registry=_REGISTRY,
)
RESPONSE_SIZE = Summary(
    _pref("http_response_size_bytes"),
    "HTTP response size in bytes",
    ["method", "route", "status_code"],
    registry=_REGISTRY,
)
REQUESTS_IN_FLIGHT = Gauge(
    _pref("http_requests_in_flight"),
    "Number of HTTP requests currently in flight",
    registry=_REGISTRY,
)

DECISION_REQUESTS_TOTAL = Counter(
    _pref("decision_requests_total"),
    "Total decision evaluation requests",
    ["rule_pack_id", "rule_pack_version", "decision_type", "result"],
    registry=_REGISTRY,
)
DECISION_EVALUATION_DURATION = Histogram(
    _pref("decision_evaluation_duration_seconds"),
    "Decision evaluation duration in seconds",
    ["rule_pack_id", "decision_type"],
    buckets=[0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0],
    registry=_REGISTRY,
)
DECISIONS_IN_FLIGHT = Gauge(
    _pref("decisions_in_flight"),
    "Currently evaluating decisions",
    registry=_REGISTRY,
)
RULE_HITS_TOTAL = Counter(
    _pref("rule_hits_total"),
    "Rule hit count per rule id",
    ["rule_pack_id", "rule_id", "outcome"],
    registry=_REGISTRY,
)

UPSTREAM_CALLS_TOTAL = Counter(
    _pref("upstream_calls_total"),
    "Total upstream ecosystem calls",
    ["service", "method", "endpoint", "status", "circuit_state"],
    registry=_REGISTRY,
)
UPSTREAM_DURATION = Histogram(
    _pref("upstream_call_duration_seconds"),
    "Upstream call duration in seconds",
    ["service", "method"],
    buckets=[0.005, 0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 15.0, 30.0, 60.0],
    registry=_REGISTRY,
)
UPSTREAM_RETRIES_TOTAL = Counter(
    _pref("upstream_retries_total"),
    "Upstream call retry count",
    ["service", "method", "reason"],
    registry=_REGISTRY,
)
CIRCUIT_BREAKER_STATE = Gauge(
    _pref("circuit_breaker_state"),
    "Circuit breaker state: 0=closed,1=open,2=half-open",
    ["service"],
    registry=_REGISTRY,
)

PROVENANCE_WRITES_TOTAL = Counter(
    _pref("provenance_writes_total"),
    "Bucket provenance write events",
    ["namespace", "collection", "status"],
    registry=_REGISTRY,
)
PROVENANCE_BYTES_WRITTEN = Counter(
    _pref("provenance_bytes_written_total"),
    "Bucket provenance bytes written",
    ["namespace", "collection"],
    registry=_REGISTRY,
)
REPLAY_TRACES_TOTAL = Counter(
    _pref("replay_traces_total"),
    "Replay-safe traces published",
    ["trace_type", "status"],
    registry=_REGISTRY,
)
TELEMETRY_EVENTS_TOTAL = Counter(
    _pref("telemetry_events_total"),
    "InsightFlow telemetry events published",
    ["event_type", "severity", "status"],
    registry=_REGISTRY,
)

AUTH_ATTEMPTS_TOTAL = Counter(
    _pref("auth_attempts_total"),
    "Authentication attempts",
    ["auth_method", "status", "reason"],
    registry=_REGISTRY,
)
AUTHZ_CHECK_TOTAL = Counter(
    _pref("authz_checks_total"),
    "Authorization checks",
    ["resource", "action", "result"],
    registry=_REGISTRY,
)
GOVERNANCE_AUDIT_TOTAL = Counter(
    _pref("governance_audit_total"),
    "Governance audit events",
    ["authority_boundary", "action", "decision"],
    registry=_REGISTRY,
)

HEALTH_DEPENDENCY_STATUS = Gauge(
    _pref("health_dependency_status"),
    "Health status: 1=healthy, 0=unhealthy",
    ["dependency"],
    registry=_REGISTRY,
)
HEALTH_LAST_CHECK_TS = Gauge(
    _pref("health_last_check_timestamp_seconds"),
    "Unix timestamp of last health check",
    ["dependency"],
    registry=_REGISTRY,
)

DB_CONNECTIONS_OPEN = Gauge(
    _pref("db_connections_open"),
    "Open DB connections",
    registry=_REGISTRY,
)
DB_CONNECTIONS_POOL_USED = Gauge(
    _pref("db_pool_used"),
    "DB pool used count",
    registry=_REGISTRY,
)
DB_QUERY_DURATION = Histogram(
    _pref("db_query_duration_seconds"),
    "DB query duration seconds",
    ["operation"],
    registry=_REGISTRY,
)

CACHE_HITS_TOTAL = Counter(_pref("cache_hits_total"), "Cache hits", registry=_REGISTRY)
CACHE_MISSES_TOTAL = Counter(_pref("cache_misses_total"), "Cache misses", registry=_REGISTRY)
CACHE_SIZE_ITEMS = Gauge(_pref("cache_size_items"), "Cache entries", registry=_REGISTRY)


def get_registry() -> CollectorRegistry:
    return _REGISTRY


def get_metrics_payload() -> bytes:
    return generate_latest(_REGISTRY)


METRICS_CONTENT_TYPE = CONTENT_TYPE_LATEST
