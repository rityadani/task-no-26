# Code review packet

## Included files

- `backend/app/core/config.py` — governance enforcement, environment boundaries, and staging safety rules
- `backend/app/services/decision_service.py` — integration-status classification and fallback/degraded handling
- `backend/app/schemas/__init__.py` — `IntegrationStatus` enum and response contracts
- `backend/tests/e2e_test.py` — validation harness and evidence classification behavior
- `backend/tests/test_review_fixes.py` — regression tests for governance and status semantics
- `docs/integration-evidence-delta.md` — root cause and delta log for evidence classification changes
- `review_packets/REVIEW_PACKET.md` — executive summary and validation narrative

## Why these files require review

These files encode the governance, evidence quality, and runtime classification rules that materially affect provenance integrity and downstream operational trust. They are the minimal set needed to review the actual decision-intelligence behavior without traversing the full repository.
