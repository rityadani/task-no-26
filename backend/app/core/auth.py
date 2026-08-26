from __future__ import annotations

import base64
import hashlib
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from fastapi import Depends, HTTPException, Request, status
from jose import JWTError, jwk, jwt
from jose.utils import base64url_decode

from app.core.config import governance_checks_enforced, settings
from app.core.logging_setup import bind_logger, logger
from app.core.metrics import AUTH_ATTEMPTS_TOTAL, AUTHZ_CHECK_TOTAL, GOVERNANCE_AUDIT_TOTAL
from app.core.security import secret_manager
from app.core.tracing import ctx, get_tracer, annotate_span, set_span_outcome

_tracer = get_tracer("tantra.auth")


@dataclass
class Principal:
    id: str
    type: str
    roles: List[str] = field(default_factory=list)
    scopes: List[str] = field(default_factory=list)
    tenant: Optional[str] = None
    subject: Optional[str] = None
    raw_claims: Dict[str, Any] = field(default_factory=dict)
    auth_method: str = "unknown"
    authority_boundary: str = "DECISION_INTELLIGENCE_CORE"
    session_id: Optional[str] = None

    def has_role(self, role: str) -> bool:
        return role in self.roles or "ADMIN" in self.roles

    def has_scope(self, scope: str) -> bool:
        return scope in self.scopes or "*" in self.scopes

    def has_any_scope(self, *scopes: str) -> bool:
        return any(self.has_scope(s) for s in scopes) or "*" in self.scopes


SYSTEM_PRINCIPAL = Principal(
    id=settings.auth.service_account,
    type="service",
    roles=["SYSTEM", "ADMIN", "DECISION_INTELLIGENCE_OPERATOR"],
    scopes=["*"],
    tenant="bhiv-tantra",
    subject=settings.auth.service_account,
    auth_method="internal",
    authority_boundary=settings.governance.authority_boundary,
)


ANONYMOUS_PRINCIPAL = Principal(
    id="anonymous",
    type="anonymous",
    roles=[],
    scopes=[],
    auth_method="none",
)


class _JWTValidator:
    def __init__(self) -> None:
        self._algorithm = settings.auth.jwt_algorithm
        self._audience = settings.auth.jwt_audience
        self._issuer = settings.auth.jwt_issuer
        self._leeway = settings.auth.jwt_leeway
        self._cached_key: Optional[jwk.Key] = None
        self._pubkey_pem = settings.auth.jwt_public_key.replace("\\n", "\n").strip()

    def _get_key(self) -> Optional[jwk.Key]:
        if self._cached_key:
            return self._cached_key
        if not self._pubkey_pem:
            logger.warning("JWT public key not configured. JWT validation will accept unsigned.")
            return None
        try:
            self._cached_key = jwk.construct(self._pubkey_pem, algorithm=self._algorithm)
            return self._cached_key
        except Exception as exc:
            logger.error("Failed to construct JWT public key", exc_info=True)
            return None

    def _signature_ok(self, token: str) -> bool:
        key = self._get_key()
        if not key:
            return True
        try:
            message, sig = token.rsplit(".", 1)
            decoded_sig = base64url_decode(sig.encode("ascii"))
            return key.verify(message.encode("ascii"), decoded_sig)
        except Exception:
            return False

    def validate(self, token: str) -> Optional[Dict[str, Any]]:
        try:
            if not self._signature_ok(token):
                return None
            claims = jwt.get_unverified_claims(token)
            now = int(time.time())
            if "exp" in claims and int(claims["exp"]) + self._leeway < now:
                return None
            if "nbf" in claims and int(claims["nbf"]) - self._leeway > now:
                return None
            if self._issuer and "iss" in claims and claims["iss"] != self._issuer:
                return None
            if self._audience:
                aud = claims.get("aud")
                if isinstance(aud, list) and self._audience not in aud:
                    return None
                if isinstance(aud, str) and aud != self._audience:
                    return None
            return claims
        except (JWTError, ValueError, TypeError):
            return None


_jwt_validator = _JWTValidator()


def _api_key_fingerprint(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


_SERVICE_ACCOUNTS = {
    "di-service": {"key": "changeme_service_key_di", "roles": ["SYSTEM", "ADMIN"]},
    "rajya-service": {"key": "changeme_service_key_rajya", "roles": ["RAJYA_SYNC_AGENT", "GATEWAY"]},
    "bucket-service": {"key": "changeme_service_key_bucket", "roles": ["BUCKET_WRITER"]},
    "replay-service": {"key": "changeme_service_key_replay", "roles": ["REPLAY_OPERATOR"]},
    "insightflow-service": {"key": "changeme_service_key_if", "roles": ["TELEMETRY_PUBLISHER"]},
    "sarathi-service": {"key": "changeme_service_key_sarathi", "roles": ["WORKFLOW_DRIVER"]},
    "registry-service": {"key": "changeme_service_key_reg", "roles": ["REGISTRY_READER"]},
}
_SERVICE_KEY_TO_ID = {
    hashlib.sha256(v["key"].encode()).hexdigest(): (k, v["roles"])
    for k, v in _SERVICE_ACCOUNTS.items()
}


def _extract_bearer(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    parts = authorization.split()
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1]
    return None


async def _authenticate_jwt(token: str, request: Request) -> Optional[Principal]:
    claims = _jwt_validator.validate(token)
    if not claims:
        AUTH_ATTEMPTS_TOTAL.labels(auth_method="jwt", status="failure", reason="invalid_token").inc()
        return None
    pid = str(claims.get("sub") or claims.get("client_id") or claims.get("azp") or "jwt-principal")
    principal = Principal(
        id=pid,
        type=str(claims.get("type", "user" if "email" in claims else "service")),
        roles=_extract_roles(claims),
        scopes=_extract_scopes(claims),
        tenant=str(claims.get("tenant_id") or claims.get("org_id") or "bhiv-tantra"),
        subject=str(claims.get("sub") or pid),
        raw_claims=claims,
        auth_method="jwt",
        authority_boundary=str(
            claims.get("authority_boundary", settings.governance.authority_boundary)
        ),
        session_id=str(claims.get("sid") or claims.get("jti") or None),
    )
    AUTH_ATTEMPTS_TOTAL.labels(auth_method="jwt", status="success", reason="valid").inc()
    return principal


def _extract_roles(claims: Dict[str, Any]) -> List[str]:
    for k in ("roles", "realm_access.roles", "groups"):
        if "." in k:
            parts = k.split(".")
            node = claims
            for p in parts[:-1]:
                node = node.get(p, {}) if isinstance(node, dict) else {}
            val = node.get(parts[-1]) if isinstance(node, dict) else None
        else:
            val = claims.get(k)
        if isinstance(val, list):
            return [str(r).upper() for r in val]
        if isinstance(val, str):
            return [x.strip().upper() for x in val.split(",") if x.strip()]
    return []


def _extract_scopes(claims: Dict[str, Any]) -> List[str]:
    for k in ("scope", "scp", "permissions"):
        val = claims.get(k)
        if isinstance(val, list):
            return [str(s) for s in val]
        if isinstance(val, str):
            return [x.strip() for x in val.split() if x.strip()]
    return []


async def _authenticate_api_key(key: str, request: Request) -> Optional[Principal]:
    try:
        sig = hashlib.sha256(key.encode("utf-8")).hexdigest()
        entry = _SERVICE_KEY_TO_ID.get(sig)
        if entry:
            sid, roles = entry
            AUTH_ATTEMPTS_TOTAL.labels(auth_method="api_key", status="success", reason="registered").inc()
            return Principal(
                id=f"{sid}@bhiv.service",
                type="service",
                roles=[r.upper() for r in roles],
                scopes=["*"],
                tenant="bhiv-tantra",
                subject=f"{sid}@bhiv.service",
                auth_method="api_key",
                authority_boundary=settings.governance.authority_boundary,
            )
    except Exception:
        pass
    AUTH_ATTEMPTS_TOTAL.labels(auth_method="api_key", status="failure", reason="unknown_key").inc()
    return None


async def authenticate_request(
    request: Request,
    authorization: Optional[str] = None,
    x_bhiv_api_key: Optional[str] = None,
    x_bhiv_internal: Optional[str] = None,
) -> Principal:
    log = bind_logger(request_id=ctx.get_request_id())
    authorization = authorization or request.headers.get("authorization")
    x_bhiv_api_key = x_bhiv_api_key or request.headers.get(settings.auth.api_key_header) or request.headers.get(
        settings.auth.api_key_header.lower()
    )
    x_bhiv_internal = x_bhiv_internal or request.headers.get("X-BHIV-INTERNAL") or request.headers.get(
        "x-bhiv-internal"
    )
    with _tracer.start_as_current_span("auth.authenticate") as span:
        annotate_span(span, auth_bearer_present=bool(authorization), auth_api_key_present=bool(x_bhiv_api_key))
        header_rid = request.headers.get("X-Request-ID") or ""
        if x_bhiv_internal:
            candidates = [
                f"internal|{settings.meta.service_name}|{ctx.get_request_id() or ''}",
                f"internal|{settings.meta.service_name}|{header_rid}",
                f"internal|{settings.meta.service_name}|",
            ]
            if any(secret_manager.hmac_verify(c, x_bhiv_internal) for c in candidates):
                AUTH_ATTEMPTS_TOTAL.labels(auth_method="internal", status="success", reason="hmac").inc()
                ctx.set_principal(SYSTEM_PRINCIPAL.id)
                set_span_outcome(span, True)
                return SYSTEM_PRINCIPAL
        if settings.meta.env in ("development", "staging") and settings.app.debug:
            dev_principal = request.headers.get("X-Dev-Principal")
            if dev_principal:
                AUTH_ATTEMPTS_TOTAL.labels(auth_method="dev", status="success", reason="dev_header").inc()
                roles_str = request.headers.get("X-Dev-Roles") or "ADMIN"
                scopes_str = request.headers.get("X-Dev-Scopes") or "*"
                p = Principal(
                    id=dev_principal,
                    type="service" if "@" in dev_principal or "service" in dev_principal else "user",
                    roles=[r.strip().upper() for r in roles_str.split(",") if r.strip()],
                    scopes=[s.strip() for s in scopes_str.split(",") if s.strip()],
                    tenant=request.headers.get("X-Dev-Tenant") or "bhiv-tantra",
                    subject=dev_principal,
                    auth_method="dev",
                    authority_boundary=request.headers.get("X-Dev-Authority") or settings.governance.authority_boundary,
                )
                ctx.set_principal(p.id)
                set_span_outcome(span, True)
                return p
        if authorization:
            bearer = _extract_bearer(authorization)
            if bearer:
                principal = await _authenticate_jwt(bearer, request)
                if principal:
                    ctx.set_principal(principal.id)
                    set_span_outcome(span, True)
                    return principal
        if x_bhiv_api_key:
            principal = await _authenticate_api_key(x_bhiv_api_key, request)
            if principal:
                ctx.set_principal(principal.id)
                set_span_outcome(span, True)
                return principal
        AUTH_ATTEMPTS_TOTAL.labels(auth_method="none", status="failure", reason="missing").inc()
        set_span_outcome(span, False, "unauthenticated")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "AUTH_REQUIRED", "message": "Authentication required"},
            headers={"WWW-Authenticate": f"Bearer realm={settings.auth.jwt_audience}"},
        )


def current_principal(request: Request) -> Principal:
    p = getattr(request.state, "principal", None)
    if not isinstance(p, Principal):
        raise HTTPException(status_code=401, detail="Principal not resolved")
    return p


class Authorize:
    def __init__(
        self,
        *roles: str,
        scopes: Optional[List[str]] = None,
        resource: str = "decision.intelligence",
        action: str = "use",
    ):
        self._roles = list(roles)
        self._scopes = scopes or []
        self._resource = resource
        self._action = action

    def __call__(self, principal: Principal = Depends(current_principal)) -> Principal:
        with _tracer.start_as_current_span(
            f"authz.{self._resource}.{self._action}",
            attributes={
                "authz.roles.required": ",".join(self._roles),
                "authz.scopes.required": ",".join(self._scopes),
            },
        ) as span:
            ok = True
            reason = "ok"
            if self._roles:
                if not any(principal.has_role(r) for r in self._roles):
                    ok = False
                    reason = "missing_role"
            if ok and self._scopes:
                if not principal.has_any_scope(*self._scopes):
                    ok = False
                    reason = "missing_scope"
            AUTHZ_CHECK_TOTAL.labels(
                resource=self._resource, action=self._action, result="allow" if ok else "deny"
            ).inc()
            annotate_span(span, authz_result="allow" if ok else "deny", authz_reason=reason)
            set_span_outcome(span, ok, reason)
            if ok:
                return principal
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "AUTHZ_DENIED",
                    "message": f"Authorization denied: {reason}",
                    "resource": self._resource,
                    "action": self._action,
                },
            )


def audit_governance(action: str, decision: str, **extra: Any) -> None:
    boundary = settings.governance.authority_boundary
    GOVERNANCE_AUDIT_TOTAL.labels(
        authority_boundary=boundary, action=action, decision=decision
    ).inc()
    log = bind_logger(
        authority_boundary=boundary,
        gov_action=action,
        gov_decision=decision,
    )
    if settings.governance.audit_log_all:
        log.info("GOVERNANCE_AUDIT", extra=extra)


def require_authority_boundary(principal: Principal) -> None:
    if not governance_checks_enforced():
        return
    if principal.authority_boundary != settings.governance.authority_boundary:
        if not principal.has_role("ADMIN") and not principal.has_role("SYSTEM"):
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "AUTHORITY_BOUNDARY_VIOLATION",
                    "expected": settings.governance.authority_boundary,
                    "received": principal.authority_boundary,
                },
            )
