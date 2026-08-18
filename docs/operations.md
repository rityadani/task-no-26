# Operations and Runbook

## Health and readiness

The service exposes health endpoints that report service status, dependency state, and authority boundary. Use these endpoints for platform probes and readiness gating.

- `/health/live`
- `/health/ready`
- `/health`
- `/metrics`

## Routine validation

Use the included E2E validation suite to verify the backend contract before releases.

```bash
cd backend
python tests/e2e_test.py
```

This suite validates:

- root service metadata
- authentication and authorization
- rule-pack listing and creation
- decision evaluation outcomes
- determinism and replay-safe execution
- telemetry and governance surfaces
- runtime registry and health endpoints

## Observability

- Prometheus metrics are exposed on `/metrics`
- Structured JSON logs contain service, trace, authority, and request context
- Governance audits record policy actions and approvals
- Telemetry events capture operational status and decision outcomes

## Incident handling

If an upstream dependency is unavailable:

- the service should continue operating with local fallback logic
- provenance and replay traces should still be recorded locally
- health checks should report degraded status rather than failing the whole decision path

## Governance actions

- Approve or reject rule packs through the governance approval route
- Review audit entries for policy actions and decision lineage
- Verify the consistent checksum on repeated evaluations for the same input and rule pack
