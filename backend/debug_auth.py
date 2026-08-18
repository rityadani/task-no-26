from app.core.config import settings
from app.core.security import secret_manager
from app.core.auth import authenticate_request
from fastapi import Request
from fastapi.testclient import TestClient
from app.main import app

settings.app.debug = True
settings.meta.env = 'staging'

client = TestClient(app)

headers = {
    'X-Request-ID': 'req-debug-123',
    'X-BHIV-INTERNAL': secret_manager.hmac_sign(f"internal|{settings.meta.service_name}|req-debug-123"),
    'X-Dev-Principal': 'e2e-tester@bhiv.service',
    'X-Dev-Roles': 'ADMIN,GOVERNANCE_APPROVER,RULE_PACK_EDITOR,DECISION_OPERATOR,AUDITOR,SYSTEM',
    'X-Dev-Scopes': '*',
}

resp = client.get('/api/v1/principal', headers=headers)
print(resp.status_code)
print(resp.text)
