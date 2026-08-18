from __future__ import annotations

import base64
import hashlib
import hmac
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings
from app.core.logging_setup import logger


class SecretManager:
    def __init__(self) -> None:
        key_material = settings.secret.encryption_key.encode("utf-8")
        digest = hashlib.sha256(key_material).digest()
        self._key = base64.urlsafe_b64encode(digest)
        try:
            self._fernet = Fernet(self._key)
        except Exception as exc:
            logger.error("Failed to initialize SecretManager, using fallback", exc_info=True)
            self._fernet = None
        self._version = settings.secret.keyring_version
        self._memo: dict[str, str] = {}

    @property
    def keyring_version(self) -> str:
        return self._version

    def encrypt(self, plaintext: str) -> str:
        if not self._fernet:
            token = base64.b64encode(plaintext.encode("utf-8")).decode("ascii")
            return f"{self._version}.nocrypto.{token}"
        ct = self._fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")
        return f"{self._version}.{ct}"

    def decrypt(self, ciphertext: str) -> Optional[str]:
        if not ciphertext:
            return None
        if ciphertext in self._memo:
            return self._memo[ciphertext]
        try:
            if ciphertext.startswith(f"{self._version}.nocrypto."):
                raw = ciphertext.split(".", 2)[2]
                pt = base64.b64decode(raw.encode("ascii")).decode("utf-8")
            else:
                _, payload = ciphertext.split(".", 1)
                pt = self._fernet.decrypt(payload.encode("ascii")).decode("utf-8")
            self._memo[ciphertext] = pt
            return pt
        except (InvalidToken, ValueError, KeyError):
            logger.warning("Secret decryption failed, returning None")
            return None

    def hmac_sign(self, data: str) -> str:
        mac = hmac.new(self._key, data.encode("utf-8"), hashlib.sha256)
        return mac.hexdigest()

    def hmac_verify(self, data: str, signature: str) -> bool:
        expected = self.hmac_sign(data)
        return hmac.compare_digest(expected, signature)

    def mask(self, value: str, keep_prefix: int = 4, keep_suffix: int = 4) -> str:
        if value is None:
            return ""
        if len(value) <= keep_prefix + keep_suffix:
            return "*" * len(value)
        return f"{value[:keep_prefix]}***{value[-keep_suffix:]}"


secret_manager = SecretManager()
