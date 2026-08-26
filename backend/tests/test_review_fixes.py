from app.core.config import GovernanceSettings, Settings, governance_checks_enforced
from app.schemas import DecisionResponse, IntegrationStatus


def test_governance_checks_are_enforced_in_production():
    settings = Settings(
        governance=GovernanceSettings(enforce_checks=True, allow_staging_bypass=False),
        meta={"env": "production"},
    )
    assert governance_checks_enforced(settings) is True


def test_governance_bypass_is_staging_only():
    production = Settings(
        governance=GovernanceSettings(enforce_checks=True, allow_staging_bypass=True),
        meta={"env": "production"},
    )
    staging = Settings(
        governance=GovernanceSettings(enforce_checks=True, allow_staging_bypass=True),
        meta={"env": "staging"},
    )

    assert governance_checks_enforced(production) is True
    assert governance_checks_enforced(staging) is False


def test_integration_status_enum_distinguishes_fallback_from_success():
    resp = DecisionResponse(
        decision_id="d-123",
        rule_pack_id="default.core",
        rule_pack_version="1.0.0",
        decision_type="risk.underwrite",
        result="APPROVE",
        confidence=0.9,
        explanation="ok",
        matched_rules=[],
        rule_evaluations=[],
        execution_ms=12.5,
        trace_id="t-123",
        replay_safe=True,
        provenance_written=False,
        replay_trace_published=False,
        telemetry_published=False,
        created_at="2026-08-19T00:00:00Z",
        authority_boundary="DECISION_INTELLIGENCE_CORE",
        integration_status=IntegrationStatus.FALLBACK,
    )

    assert resp.integration_status == IntegrationStatus.FALLBACK
    assert IntegrationStatus.SUCCESS.value == "SUCCESS"
    assert IntegrationStatus.DEGRADED.value == "DEGRADED"
    assert IntegrationStatus.FALLBACK.value == "FALLBACK"
    assert IntegrationStatus.ATTEMPTED.value == "ATTEMPTED"
    assert IntegrationStatus.FAILED.value == "FAILED"
