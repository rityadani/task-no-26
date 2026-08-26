# Integration evidence delta and governance classification

## Summary

The original staging validation counted fallback execution as if it were successful ecosystem integration. That is not a valid integration certification because the service remained dependent on degraded local fallback behavior while upstream ecosystem services were unreachable.

## Root cause

The validation harness in [backend/tests/e2e_test.py](../backend/tests/e2e_test.py) set `settings.governance.enforce_checks = False` and also set the environment to staging. This disabled enforcement during the same run in which fallback behavior was being exercised. As a result, a 200 response could be returned even when the service was operating in degraded mode.

## Correct classification rules

The service must differentiate the following states explicitly:

- SUCCESS: all required integrations are healthy and validated
- DEGRADED: some dependencies are unhealthy or partially reachable
- FALLBACK: upstream call failed and the service used local fallback mode
- ATTEMPTED: the external dependency was invoked but not fully validated
- FAILED: the integration outcome is not acceptable for production evidence

This classification is enforced by the logic in [backend/app/services/decision_service.py](../backend/app/services/decision_service.py) and the enum in [backend/app/schemas/__init__.py](../backend/app/schemas/__init__.py).

## Production enforcement policy

Governance enforcement is implemented in [backend/app/core/config.py](../backend/app/core/config.py):

- production: `enforce_checks` must be true
- staging/development: bypass is allowed only when `allow_staging_bypass` is explicitly true

The default is intentionally strict and rejects silent bypasses in production.

## Why the earlier evidence was not valid certification

The earlier reports showed HTTP 200 while the upstream service was unreachable. That proves resilience and fallback behavior, not ecosystem-level integration success. A valid integration claim must show service health and dependency validation without dependency fallback masking the failure state.

## Correct next-step evidence model

For the next phase, the evidence must separate:

1. local deterministic execution
2. degraded/fallback execution
3. successful upstream integration
4. restored dependency recovery

This avoids conflating resilience testing with live integration certification.
