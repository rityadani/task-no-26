# TANTRA Decision Intelligence Architecture

## Overview

The Decision Intelligence capability is a governed, deterministic service operating within the BHIV TANTRA ecosystem. It evaluates policy and risk decisions using explicit rule packs, produces governance-grade checksums, and persists provenance and replay-safe traces for downstream audit and operational review.

## Core responsibilities

- Evaluate deterministic decisions using rule packs and explicit business logic
- Enforce authority-boundary and role-based access controls
- Maintain governance approvals and policy provenance for each rule pack
- Persist decision records, telemetry, and audit evidence for replay and review
- Expose runtime and health endpoints for governance and platform operations

## Runtime components

### API layer

- FastAPI application with route sets for decisions, rule packs, runtime, telemetry, and governance
- External boundary enforcement via internal HMAC auth, JWT support, and API key validation
- Request-scoped principal and trace injection for auditable execution

### Domain service layer

- DecisionIntelligenceService orchestrates rule packs, evaluation, checksums, provenance, replay, and telemetry emissions
- Rule engine executes deterministic conditions and produces consistent governance results
- Rule packs are persisted both as database rows and JSON snapshots under the rule pack directory

### Data and persistence

- SQLAlchemy + SQLite for local operational persistence in the service runtime
- Rule packs stored with unique pack_id + version constraints
- Decision records, provenance snapshots, replay traces, and telemetry events tracked separately for auditability

### Ecosystem integrations

- Rajya: contract registry and service metadata exposure
- Bucket: provenance persistence with local fallback behavior when upstream connectivity fails
- Replay: trace publication and checksum validation
- InsightFlow: telemetry event publication
- Sarathi: workflow signal handoff for operational actioning
- Runtime Registry: runtime identity and capability registration

## Deterministic governance model

Each evaluation generates a governance checksum based on the rule pack structure and execution context. This checksum is used to verify determinism across repeated runs. The service also emits a replay-safe flag and records matched rules, governance decisions, and evidence paths so the decision can be reconstructed later.

## Operational posture

- Structured JSON logging with trace context and decision metadata
- Prometheus metrics endpoints for runtime visibility
- Circuit-breaker and retry wrappers for external ecosystem calls
- Liveness, readiness, and dependency-aware health checks
- Fallback behavior for unreachable upstream services without blocking the decision path

## Reusable dashboard capability

The front-end dashboard in the Vite + React app is designed as a reusable executive view for operational status, governance posture, traffic mix, and rule-pack health. It uses a modern pattern of ECharts for analytics, motion for transitions, and a clean dark theme aligned to enterprise operations.
