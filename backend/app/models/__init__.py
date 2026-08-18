from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.sqlite import JSON as SQLiteJSON
from sqlalchemy.orm import relationship

from app.core.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class RulePack(Base):
    __tablename__ = "rule_packs"
    id = Column(Integer, primary_key=True, autoincrement=True)
    pack_id = Column(String(128), nullable=False, index=True)
    version = Column(String(64), nullable=False)
    name = Column(String(256), nullable=False)
    description = Column(Text, nullable=True)
    owner = Column(String(128), nullable=True)
    authority_boundary = Column(String(128), nullable=False, default="DECISION_INTELLIGENCE_CORE")
    rules = Column(JSON().with_variant(SQLiteJSON, "sqlite"), nullable=False, default=list)
    schema_version = Column(String(32), nullable=False, default="1.0")
    active = Column(Boolean, nullable=False, default=True)
    governance_approved = Column(Boolean, nullable=False, default=False)
    approved_by = Column(String(128), nullable=True)
    approved_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)
    tags = Column(JSON().with_variant(SQLiteJSON, "sqlite"), nullable=True, default=list)

    __table_args__ = (
        UniqueConstraint("pack_id", "version", name="uq_rule_packs_pack_version"),
        Index("ix_rule_packs_active", "active"),
    )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "pack_id": self.pack_id,
            "version": self.version,
            "name": self.name,
            "description": self.description,
            "owner": self.owner,
            "authority_boundary": self.authority_boundary,
            "rules": self.rules or [],
            "schema_version": self.schema_version,
            "active": self.active,
            "governance_approved": self.governance_approved,
            "approved_by": self.approved_by,
            "approved_at": self.approved_at.isoformat() if self.approved_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "tags": self.tags or [],
        }


class DecisionRecord(Base):
    __tablename__ = "decisions"
    id = Column(Integer, primary_key=True, autoincrement=True)
    decision_id = Column(String(64), nullable=False, unique=True, index=True)
    rule_pack_id = Column(String(128), nullable=False, index=True)
    rule_pack_version = Column(String(64), nullable=False)
    decision_type = Column(String(64), nullable=False, index=True)
    request_payload = Column(JSON().with_variant(SQLiteJSON, "sqlite"), nullable=False, default=dict)
    result = Column(String(32), nullable=False, index=True)
    confidence = Column(Float, nullable=True)
    explanation = Column(Text, nullable=True)
    rule_evaluations = Column(JSON().with_variant(SQLiteJSON, "sqlite"), nullable=False, default=list)
    matched_rules = Column(JSON().with_variant(SQLiteJSON, "sqlite"), nullable=False, default=list)
    principal_id = Column(String(256), nullable=True, index=True)
    tenant_id = Column(String(128), nullable=True, index=True)
    authority_boundary = Column(String(128), nullable=False, default="DECISION_INTELLIGENCE_CORE")
    governance_checksum = Column(String(128), nullable=True)
    trace_id = Column(String(64), nullable=True, index=True)
    replay_safe = Column(Boolean, nullable=False, default=True)
    provenance_written = Column(Boolean, nullable=False, default=False)
    bucket_location = Column(Text, nullable=True)
    replay_trace_published = Column(Boolean, nullable=False, default=False)
    telemetry_published = Column(Boolean, nullable=False, default=False)
    workflow_id = Column(String(128), nullable=True)
    execution_ms = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, index=True)

    __table_args__ = (
        Index("ix_decisions_type_created", "decision_type", "created_at"),
        Index("ix_decisions_result_created", "result", "created_at"),
    )

    def to_dict(self, include_payload: bool = True) -> Dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "rule_pack_id": self.rule_pack_id,
            "rule_pack_version": self.rule_pack_version,
            "decision_type": self.decision_type,
            "request_payload": self.request_payload if include_payload else None,
            "result": self.result,
            "confidence": self.confidence,
            "explanation": self.explanation,
            "rule_evaluations": self.rule_evaluations,
            "matched_rules": self.matched_rules,
            "principal_id": self.principal_id,
            "tenant_id": self.tenant_id,
            "authority_boundary": self.authority_boundary,
            "governance_checksum": self.governance_checksum,
            "trace_id": self.trace_id,
            "replay_safe": self.replay_safe,
            "provenance_written": self.provenance_written,
            "bucket_location": self.bucket_location,
            "replay_trace_published": self.replay_trace_published,
            "telemetry_published": self.telemetry_published,
            "workflow_id": self.workflow_id,
            "execution_ms": self.execution_ms,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class ProvenanceRecord(Base):
    __tablename__ = "provenance"
    id = Column(Integer, primary_key=True, autoincrement=True)
    provenance_id = Column(String(64), nullable=False, unique=True, index=True)
    decision_id = Column(String(64), nullable=False, index=True)
    collection = Column(String(128), nullable=False, index=True)
    key = Column(String(512), nullable=False)
    payload_digest = Column(String(128), nullable=False)
    bucket_persisted = Column(Boolean, nullable=False, default=False)
    bucket_location = Column(Text, nullable=True)
    payload_snapshot = Column(JSON().with_variant(SQLiteJSON, "sqlite"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, index=True)


class ReplayTrace(Base):
    __tablename__ = "replay_traces"
    id = Column(Integer, primary_key=True, autoincrement=True)
    trace_record_id = Column(String(64), nullable=False, unique=True, index=True)
    decision_id = Column(String(64), nullable=False, index=True)
    trace_type = Column(String(64), nullable=False, index=True)
    published = Column(Boolean, nullable=False, default=False)
    upstream_trace_id = Column(String(64), nullable=True)
    payload = Column(JSON().with_variant(SQLiteJSON, "sqlite"), nullable=False, default=dict)
    checksum = Column(String(128), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, index=True)


class TelemetryEvent(Base):
    __tablename__ = "telemetry_events"
    id = Column(Integer, primary_key=True, autoincrement=True)
    event_id = Column(String(64), nullable=False, unique=True, index=True)
    decision_id = Column(String(64), nullable=True, index=True)
    event_type = Column(String(128), nullable=False, index=True)
    severity = Column(String(32), nullable=False, index=True)
    published = Column(Boolean, nullable=False, default=False)
    payload = Column(JSON().with_variant(SQLiteJSON, "sqlite"), nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, index=True)


class GovernanceAudit(Base):
    __tablename__ = "governance_audits"
    id = Column(Integer, primary_key=True, autoincrement=True)
    audit_id = Column(String(64), nullable=False, unique=True, index=True)
    action = Column(String(128), nullable=False, index=True)
    decision = Column(String(32), nullable=False)
    authority_boundary = Column(String(128), nullable=False, index=True)
    principal_id = Column(String(256), nullable=True)
    decision_id = Column(String(64), nullable=True, index=True)
    details = Column(JSON().with_variant(SQLiteJSON, "sqlite"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, index=True)


class HealthCheckRecord(Base):
    __tablename__ = "health_checks"
    id = Column(Integer, primary_key=True, autoincrement=True)
    dependency = Column(String(128), nullable=False, index=True)
    healthy = Column(Boolean, nullable=False)
    latency_ms = Column(Float, nullable=True)
    details = Column(JSON().with_variant(SQLiteJSON, "sqlite"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, index=True)


__all_models__ = [
    RulePack,
    DecisionRecord,
    ProvenanceRecord,
    ReplayTrace,
    TelemetryEvent,
    GovernanceAudit,
    HealthCheckRecord,
]
