from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator


class IntegrationStatus(str, Enum):
    SUCCESS = "SUCCESS"
    DEGRADED = "DEGRADED"
    FALLBACK = "FALLBACK"
    ATTEMPTED = "ATTEMPTED"
    FAILED = "FAILED"


class TantraEnvelope(BaseModel):
    model_config = ConfigDict(extra="ignore")
    request_id: Optional[str] = None
    trace_id: Optional[str] = None
    span_id: Optional[str] = None
    authority_boundary: Optional[str] = None
    principal_id: Optional[str] = None
    tenant_id: Optional[str] = None
    timestamp: Optional[datetime] = Field(default_factory=datetime.utcnow)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class RuleCondition(BaseModel):
    field: str
    operator: Literal[
        "eq", "ne", "gt", "gte", "lt", "lte", "in", "not_in", "contains",
        "starts_with", "ends_with", "regex", "exists", "between", "and", "or",
    ]
    value: Optional[Any] = None
    children: Optional[List["RuleCondition"]] = None


RuleCondition.model_rebuild()


class RuleDefinition(BaseModel):
    rule_id: str
    name: str
    description: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    priority: int = 100
    enabled: bool = True
    weight: float = 1.0
    condition: RuleCondition
    outcome: Dict[str, Any]
    reason_template: Optional[str] = None
    evidence_paths: List[str] = Field(default_factory=list)


class RulePackCreate(BaseModel):
    pack_id: str = Field(..., max_length=128)
    version: str = Field(..., max_length=64)
    name: str = Field(..., max_length=256)
    description: Optional[str] = None
    owner: Optional[str] = None
    authority_boundary: str = "DECISION_INTELLIGENCE_CORE"
    rules: List[RuleDefinition]
    schema_version: str = "1.0"
    active: bool = True
    require_governance_approval: bool = True
    tags: List[str] = Field(default_factory=list)


class RulePackResponse(BaseModel):
    id: int
    pack_id: str
    version: str
    name: str
    description: Optional[str] = None
    owner: Optional[str] = None
    authority_boundary: str
    rule_count: int
    active: bool
    governance_approved: bool
    approved_by: Optional[str] = None
    approved_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    tags: List[str] = Field(default_factory=list)


class RulePackDetail(RulePackResponse):
    rules: List[RuleDefinition]


class DecisionRequest(TantraEnvelope):
    rule_pack_id: str
    rule_pack_version: Optional[str] = None
    decision_type: str = "generic"
    context: Dict[str, Any] = Field(default_factory=dict)
    input: Dict[str, Any]
    replay_id: Optional[str] = None
    enforce_determinism: bool = True
    emit_telemetry: bool = True
    write_provenance: bool = True
    publish_replay_trace: bool = True
    workflow_id: Optional[str] = None
    execution_correlation_id: Optional[str] = None


class RuleEvaluation(BaseModel):
    rule_id: str
    name: str
    matched: bool
    priority: int
    weight: float
    duration_ms: float
    evidence: Dict[str, Any] = Field(default_factory=dict)
    reason: Optional[str] = None


class DecisionResponse(BaseModel):
    decision_id: str
    rule_pack_id: str
    rule_pack_version: str
    decision_type: str
    result: str
    confidence: float
    explanation: str
    matched_rules: List[Dict[str, Any]]
    rule_evaluations: List[RuleEvaluation]
    execution_ms: float
    trace_id: Optional[str] = None
    replay_safe: bool = True
    governance_checksum: Optional[str] = None
    provenance_written: bool = False
    replay_trace_published: bool = False
    telemetry_published: bool = False
    bucket_location: Optional[str] = None
    created_at: datetime
    authority_boundary: str
    contract_version: str = "v1"
    integration_status: IntegrationStatus = IntegrationStatus.SUCCESS


class DecisionListResponse(BaseModel):
    items: List[DecisionResponse]
    total: int
    cursor: Optional[str] = None


class ProvenanceResponse(BaseModel):
    provenance_id: str
    decision_id: str
    collection: str
    key: str
    payload_digest: str
    bucket_persisted: bool
    bucket_location: Optional[str]
    created_at: datetime


class ReplayTraceResponse(BaseModel):
    trace_record_id: str
    decision_id: str
    trace_type: str
    published: bool
    upstream_trace_id: Optional[str]
    checksum: str
    created_at: datetime


class HealthDependency(BaseModel):
    dependency: str
    healthy: bool
    latency_ms: Optional[float] = None
    message: Optional[str] = None
    details: Optional[Dict[str, Any]] = None


class HealthResponse(BaseModel):
    status: Literal["healthy", "degraded", "unhealthy"]
    service: str
    version: str
    instance_id: str
    authority_boundary: str
    env: str
    uptime_seconds: float
    timestamp: datetime
    checks: List[HealthDependency]


class RuntimeInfoResponse(BaseModel):
    service: str
    version: str
    instance_id: str
    env: str
    authority_boundary: str
    contracts: List[Dict[str, Any]]
    capabilities: List[str]
    governance: Dict[str, Any]
    config_hash: str


class TelemetryEventResponse(BaseModel):
    event_id: str
    decision_id: Optional[str]
    event_type: str
    severity: str
    published: bool
    payload: Dict[str, Any]
    created_at: datetime


class GovernanceApprovalRequest(BaseModel):
    pack_id: str
    version: str
    approved: bool
    approved_by: str
    comment: Optional[str] = None


class ErrorResponse(BaseModel):
    code: str
    message: str
    trace_id: Optional[str] = None
    request_id: Optional[str] = None
    details: Optional[Dict[str, Any]] = None


class PaginationParams(BaseModel):
    limit: int = Field(default=50, ge=1, le=500)
    offset: int = Field(default=0, ge=0)


for _cls in [
    TantraEnvelope,
    RuleCondition,
    RuleDefinition,
    RulePackCreate,
    RulePackResponse,
    RulePackDetail,
    DecisionRequest,
    RuleEvaluation,
    DecisionResponse,
    DecisionListResponse,
    ProvenanceResponse,
    ReplayTraceResponse,
    HealthDependency,
    HealthResponse,
    RuntimeInfoResponse,
    TelemetryEventResponse,
    GovernanceApprovalRequest,
    ErrorResponse,
    PaginationParams,
]:
    try:
        _cls.model_rebuild()
    except Exception:
        pass

