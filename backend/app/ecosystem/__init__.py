from __future__ import annotations

import json
from typing import Any, Dict, Optional

import httpx

from app.core.config import settings
from app.core.logging_setup import bind_logger
from app.core.resilience import resilient_ecosystem_call
from app.core.tracing import get_tracer, annotate_span, set_span_outcome, trace_headers


class _BaseHTTPClient:
    service: str = "base"

    def __init__(self, base_url: str, api_key: str, timeout: int) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timeout = timeout
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            timeout=httpx.Timeout(timeout, connect=5.0),
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": f"tantra-di/{settings.meta.service_version}",
                settings.auth.api_key_header: self._api_key,
            },
        )
        self._tracer = get_tracer(f"tantra.client.{self.service}")

    async def close(self) -> None:
        try:
            await self._client.aclose()
        except Exception:
            pass

    def _headers(self, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        h = trace_headers()
        if extra:
            h.update(extra)
        return h


class RajyaClient(_BaseHTTPClient):
    service = "rajya"

    def __init__(self) -> None:
        super().__init__(settings.rajya.base_url, settings.rajya.api_key, settings.rajya.timeout)

    @resilient_ecosystem_call("rajya", "validate_authority", "/authority/validate")
    async def validate_authority(self, principal_id: str, resource: str, action: str) -> Dict[str, Any]:
        log = bind_logger(upstream="rajya", action="validate_authority")
        with self._tracer.start_as_current_span("rajya.validate_authority") as span:
            annotate_span(span, principal_id=principal_id, resource=resource, action=action)
            payload = {
                "principal": principal_id,
                "resource": resource,
                "action": action,
                "authority_boundary": settings.governance.authority_boundary,
                "service": settings.meta.service_name,
            }
            try:
                resp = await self._client.post(
                    "/api/v1/authority/validate",
                    json=payload,
                    headers=self._headers(),
                )
                if resp.status_code < 500:
                    body = resp.json() if resp.content else {"status": "allowed"}
                    set_span_outcome(span, 200 <= resp.status_code < 300)
                    return {
                        "allowed": body.get("allowed", 200 <= resp.status_code < 300),
                        "reasons": body.get("reasons", []),
                        "governance_id": body.get("governance_id", None),
                        "status_code": resp.status_code,
                    }
            except httpx.HTTPError as exc:
                log.warning("Rajya HTTP error, defaulting to local enforcement", exc_info=True)
                set_span_outcome(span, False, str(exc))
            return {
                "allowed": True,
                "reasons": ["LOCAL_ENFORCEMENT_FALLBACK"],
                "governance_id": None,
                "status_code": 0,
            }

    @resilient_ecosystem_call("rajya", "publish_event", "/events")
    async def publish_event(self, event_type: str, data: Dict[str, Any]) -> Dict[str, Any]:
        with self._tracer.start_as_current_span("rajya.publish_event") as span:
            annotate_span(span, event_type=event_type)
            try:
                resp = await self._client.post(
                    "/api/v1/events",
                    json={
                        "type": event_type,
                        "source": settings.meta.service_name,
                        "instance": settings.meta.instance_id,
                        "data": data,
                    },
                    headers=self._headers(),
                )
                set_span_outcome(span, 200 <= resp.status_code < 300)
                return {"status": resp.status_code, "accepted": 200 <= resp.status_code < 300}
            except httpx.HTTPError:
                set_span_outcome(span, False, "http_error")
                return {"status": 0, "accepted": False}

    async def get_contracts(self, capability: str) -> Dict[str, Any]:
        try:
            resp = await self._client.get(f"/api/v1/contracts/{capability}", headers=self._headers())
            if resp.status_code == 200:
                return resp.json()
        except httpx.HTTPError:
            pass
        return {
            "capability": capability,
            "version": settings.meta.service_version,
            "authority_boundary": settings.governance.authority_boundary,
            "contracts": [
                {"type": "rajya.authority"},
                {"type": "bucket.provenance"},
                {"type": "replay.traces"},
                {"type": "insightflow.telemetry"},
                {"type": "sarathi.workflow"},
                {"type": "registry.runtime"},
            ],
        }


class BucketClient(_BaseHTTPClient):
    service = "bucket"

    def __init__(self) -> None:
        super().__init__(settings.bucket.base_url, settings.bucket.api_key, settings.bucket.timeout)
        self._namespace = settings.bucket.namespace

    @resilient_ecosystem_call("bucket", "write", "/objects")
    async def write_provenance(self, collection: str, key: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        from app.core.metrics import PROVENANCE_BYTES_WRITTEN, PROVENANCE_WRITES_TOTAL

        log = bind_logger(upstream="bucket", collection=collection, key=key)
        with self._tracer.start_as_current_span("bucket.write_provenance") as span:
            annotate_span(
                span,
                bucket_namespace=self._namespace,
                bucket_collection=collection,
                bucket_key=key,
            )
            try:
                envelope = {
                    "namespace": self._namespace,
                    "collection": collection,
                    "key": key,
                    "version": settings.meta.service_version,
                    "instance": settings.meta.instance_id,
                    "payload": payload,
                }
                body = json.dumps(envelope, sort_keys=True).encode("utf-8")
                PROVENANCE_BYTES_WRITTEN.labels(namespace=self._namespace, collection=collection).inc(
                    len(body)
                )
                resp = await self._client.post(
                    f"/api/v1/namespaces/{self._namespace}/collections/{collection}/objects",
                    content=body,
                    headers=self._headers({"Content-Type": "application/json"}),
                )
                ok = 200 <= resp.status_code < 300
                PROVENANCE_WRITES_TOTAL.labels(
                    namespace=self._namespace, collection=collection, status="ok" if ok else "error"
                ).inc()
                set_span_outcome(span, ok)
                return {
                    "namespace": self._namespace,
                    "collection": collection,
                    "key": key,
                    "persisted": ok,
                    "location": resp.headers.get("Location"),
                    "status_code": resp.status_code,
                }
            except httpx.HTTPError as exc:
                log.warning("Bucket write failed, using local fallback", exc_info=True)
                PROVENANCE_WRITES_TOTAL.labels(
                    namespace=self._namespace, collection=collection, status="local_fallback"
                ).inc()
                set_span_outcome(span, False, str(exc))
                return {
                    "namespace": self._namespace,
                    "collection": collection,
                    "key": key,
                    "persisted": False,
                    "local_fallback": True,
                }

    @resilient_ecosystem_call("bucket", "read", "/objects")
    async def read_provenance(self, collection: str, key: str) -> Optional[Dict[str, Any]]:
        with self._tracer.start_as_current_span("bucket.read_provenance") as span:
            annotate_span(span, bucket_collection=collection, bucket_key=key)
            try:
                resp = await self._client.get(
                    f"/api/v1/namespaces/{self._namespace}/collections/{collection}/objects/{key}",
                    headers=self._headers(),
                )
                ok = resp.status_code == 200
                set_span_outcome(span, ok)
                if ok:
                    return resp.json()
            except httpx.HTTPError:
                set_span_outcome(span, False, "http_error")
            return None


class ReplayClient(_BaseHTTPClient):
    service = "replay"

    def __init__(self) -> None:
        super().__init__(settings.replay.base_url, settings.replay.api_key, settings.replay.timeout)

    @resilient_ecosystem_call("replay", "publish_trace", "/traces")
    async def publish_trace(self, trace_type: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        from app.core.metrics import REPLAY_TRACES_TOTAL

        with self._tracer.start_as_current_span("replay.publish_trace") as span:
            annotate_span(span, replay_trace_type=trace_type)
            try:
                resp = await self._client.post(
                    "/api/v1/traces",
                    json={"trace_type": trace_type, "service": settings.meta.service_name, "payload": payload},
                    headers=self._headers(),
                )
                ok = 200 <= resp.status_code < 300
                REPLAY_TRACES_TOTAL.labels(trace_type=trace_type, status="ok" if ok else "error").inc()
                set_span_outcome(span, ok)
                return {
                    "trace_type": trace_type,
                    "accepted": ok,
                    "trace_id": (resp.json() if ok and resp.content else {}).get("trace_id"),
                    "status_code": resp.status_code,
                }
            except httpx.HTTPError as exc:
                REPLAY_TRACES_TOTAL.labels(trace_type=trace_type, status="error").inc()
                set_span_outcome(span, False, str(exc))
                return {"trace_type": trace_type, "accepted": False, "error": type(exc).__name__}


class InsightFlowClient(_BaseHTTPClient):
    service = "insightflow"

    def __init__(self) -> None:
        super().__init__(
            settings.insightflow.base_url,
            settings.insightflow.api_key,
            settings.insightflow.timeout,
        )

    @resilient_ecosystem_call("insightflow", "emit_event", "/events")
    async def emit_event(
        self, event_type: str, severity: str, payload: Dict[str, Any]
    ) -> Dict[str, Any]:
        from app.core.metrics import TELEMETRY_EVENTS_TOTAL

        with self._tracer.start_as_current_span("insightflow.emit_event") as span:
            annotate_span(span, event_type=event_type, severity=severity)
            try:
                resp = await self._client.post(
                    "/api/v1/events",
                    json={
                        "event_type": event_type,
                        "severity": severity,
                        "source_service": settings.meta.service_name,
                        "source_instance": settings.meta.instance_id,
                        "payload": payload,
                    },
                    headers=self._headers(),
                )
                ok = 200 <= resp.status_code < 300
                TELEMETRY_EVENTS_TOTAL.labels(
                    event_type=event_type, severity=severity, status="ok" if ok else "error"
                ).inc()
                set_span_outcome(span, ok)
                return {"accepted": ok, "status_code": resp.status_code}
            except httpx.HTTPError as exc:
                TELEMETRY_EVENTS_TOTAL.labels(
                    event_type=event_type, severity=severity, status="error"
                ).inc()
                set_span_outcome(span, False, str(exc))
                return {"accepted": False, "error": type(exc).__name__}


class SarathiClient(_BaseHTTPClient):
    service = "sarathi"

    def __init__(self) -> None:
        super().__init__(settings.sarathi.base_url, settings.sarathi.api_key, settings.sarathi.timeout)

    @resilient_ecosystem_call("sarathi", "signal_workflow", "/signals")
    async def signal_workflow(
        self, workflow_id: str, signal: str, data: Dict[str, Any]
    ) -> Dict[str, Any]:
        with self._tracer.start_as_current_span("sarathi.signal_workflow") as span:
            annotate_span(span, workflow_id=workflow_id, signal=signal)
            try:
                resp = await self._client.post(
                    f"/api/v1/workflows/{workflow_id}/signals",
                    json={"signal": signal, "data": data, "source": settings.meta.service_name},
                    headers=self._headers(),
                )
                ok = 200 <= resp.status_code < 300
                set_span_outcome(span, ok)
                return {"workflow_id": workflow_id, "signal": signal, "accepted": ok}
            except httpx.HTTPError as exc:
                set_span_outcome(span, False, str(exc))
                return {"workflow_id": workflow_id, "signal": signal, "accepted": False}

    async def heartbeat(self, workflow_type: str = "decision.intelligence") -> Dict[str, Any]:
        try:
            resp = await self._client.get(
                "/api/v1/heartbeat",
                params={"workflow": workflow_type, "instance": settings.meta.instance_id},
                headers=self._headers(),
            )
            return {"ok": resp.status_code == 200, "payload": resp.json() if resp.status_code == 200 else {}}
        except httpx.HTTPError:
            return {"ok": False}


class RegistryClient(_BaseHTTPClient):
    service = "registry"

    def __init__(self) -> None:
        super().__init__(
            settings.registry.base_url,
            settings.registry.api_key,
            settings.registry.timeout,
        )

    @resilient_ecosystem_call("registry", "register_runtime", "/runtimes")
    async def register_runtime(self) -> Dict[str, Any]:
        with self._tracer.start_as_current_span("registry.register_runtime") as span:
            body = {
                "service_name": settings.meta.service_name,
                "service_version": settings.meta.service_version,
                "instance_id": settings.meta.instance_id,
                "env": settings.meta.env,
                "authority_boundary": settings.governance.authority_boundary,
                "capabilities": [
                    "decision.evaluate",
                    "rule.pack.manage",
                    "provenance.write",
                    "replay.trace.publish",
                    "telemetry.emit",
                ],
                "contracts": [
                    "rajya.authority.v1",
                    "bucket.provenance.v1",
                    "replay.traces.v1",
                    "insightflow.telemetry.v1",
                    "sarathi.workflow.v1",
                    "registry.runtime.v1",
                ],
            }
            try:
                resp = await self._client.post(
                    "/api/v1/runtimes", json=body, headers=self._headers()
                )
                ok = 200 <= resp.status_code < 300
                set_span_outcome(span, ok)
                return {"registered": ok, "status_code": resp.status_code, "payload": body}
            except httpx.HTTPError as exc:
                set_span_outcome(span, False, str(exc))
                return {"registered": False, "error": type(exc).__name__, "payload": body}

    async def lookup(self, service_name: str) -> Optional[Dict[str, Any]]:
        try:
            resp = await self._client.get(
                f"/api/v1/runtimes/{service_name}", headers=self._headers()
            )
            if resp.status_code == 200:
                return resp.json()
        except httpx.HTTPError:
            pass
        return None


class _Ecosystem:
    def __init__(self) -> None:
        self.rajya = RajyaClient()
        self.bucket = BucketClient()
        self.replay = ReplayClient()
        self.insightflow = InsightFlowClient()
        self.sarathi = SarathiClient()
        self.registry = RegistryClient()

    async def startup(self) -> None:
        try:
            await self.registry.register_runtime()
        except Exception:
            pass

    async def shutdown(self) -> None:
        for c in (self.rajya, self.bucket, self.replay, self.insightflow, self.sarathi, self.registry):
            try:
                await c.close()
            except Exception:
                pass


ecosystem = _Ecosystem()
