from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional, Literal
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _parse_cors(v: str | None) -> List[str]:
    if not v:
        return []
    return [o.strip() for o in v.split(",") if o.strip()]


class AppSettings(BaseSettings):
    host: str = "0.0.0.0"
    port: int = 8080
    workers: int = 4
    timeout_keep_alive: int = 5
    cors_origins: List[str] = Field(default_factory=lambda: ["http://localhost:3000"])
    cors_credentials: bool = True
    debug: bool = False

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, v):
        if isinstance(v, str):
            return _parse_cors(v)
        return v


class TantraMetaSettings(BaseSettings):
    env: Literal["development", "staging", "production"] = "production"
    service_name: str = "decision-intelligence"
    service_version: str = "1.0.0"
    instance_id: str = "di-primary-01"


class RajyaSettings(BaseSettings):
    base_url: str = "https://rajya.bhiv.svc.cluster.local"
    timeout: int = 30
    retry_max: int = 3
    api_key: str = "changeme_rajya_key"


class BucketSettings(BaseSettings):
    base_url: str = "https://bucket.bhiv.svc.cluster.local"
    timeout: int = 30
    retry_max: int = 3
    namespace: str = "decision-intelligence"
    api_key: str = "changeme_bucket_key"


class ReplaySettings(BaseSettings):
    base_url: str = "https://replay.bhiv.svc.cluster.local"
    timeout: int = 60
    retry_max: int = 3
    api_key: str = "changeme_replay_key"


class InsightFlowSettings(BaseSettings):
    base_url: str = "https://insightflow.bhiv.svc.cluster.local"
    timeout: int = 15
    retry_max: int = 3
    api_key: str = "changeme_insightflow_key"


class SarathiSettings(BaseSettings):
    base_url: str = "https://sarathi.bhiv.svc.cluster.local"
    timeout: int = 30
    retry_max: int = 3
    api_key: str = "changeme_sarathi_key"


class RegistrySettings(BaseSettings):
    base_url: str = "https://registry.bhiv.svc.cluster.local"
    timeout: int = 30
    retry_max: int = 3
    api_key: str = "changeme_registry_key"


class AuthSettings(BaseSettings):
    jwt_algorithm: str = "RS256"
    jwt_public_key: str = ""
    jwt_audience: str = "bhiv-tantra"
    jwt_issuer: str = "https://rajya.bhiv.svc.cluster.local"
    jwt_leeway: int = 30
    api_key_header: str = "X-BHIV-API-KEY"
    service_account: str = "di-service@bhiv.local"


class SecretSettings(BaseSettings):
    encryption_key: str = "changeme_32byte_encryption_key_0123456789"
    keyring_version: str = "v1"


class DBSettings(BaseSettings):
    driver: str = "sqlite"
    host: Optional[str] = None
    port: Optional[int] = None
    name: str = "./data/tantra_di.db"
    user: Optional[str] = None
    password: Optional[str] = None
    pool_size: int = 20
    max_overflow: int = 10
    pool_recycle: int = 3600
    echo: bool = False

    @property
    def url(self) -> str:
        if self.driver == "sqlite":
            db_path = Path(self.name)
            db_path.parent.mkdir(parents=True, exist_ok=True)
            return f"sqlite+aiosqlite:///{self.name}"
        pw = f":{self.password}" if self.password else ""
        port = f":{self.port}" if self.port else ""
        return f"{self.driver}+asyncpg://{self.user}{pw}@{self.host}{port}/{self.name}"


class RedisSettings(BaseSettings):
    host: str = "redis.bhiv.svc.cluster.local"
    port: int = 6379
    db: int = 0
    password: Optional[str] = None
    ssl: bool = False
    pool_size: int = 50


class LogSettings(BaseSettings):
    level: str = "INFO"
    format: Literal["json", "console"] = "json"
    file: str = "./logs/tantra_di.log"
    max_bytes: int = 104_857_600
    backup_count: int = 10


class MetricsSettings(BaseSettings):
    enabled: bool = True
    port: int = 9090
    path: str = "/metrics"


class TracingSettings(BaseSettings):
    enabled: bool = True
    sample_rate: float = 1.0
    otlp_endpoint: str = "https://otel-collector.bhiv.svc.cluster.local:4318/v1/traces"
    service_name: str = "decision-intelligence"


class CircuitBreakerSettings(BaseSettings):
    failure_threshold: int = 5
    recovery_timeout: int = 30


class RetrySettings(BaseSettings):
    max_attempts: int = 3
    wait_min: int = 1000
    wait_max: int = 10000
    wait_multiplier: float = 2.0
    backoff: Literal["fixed", "exponential", "random"] = "exponential"


class HealthSettings(BaseSettings):
    check_interval: int = 30
    check_timeout: int = 5
    readiness_probe_delay: int = 5


class RulePackSettings(BaseSettings):
    dir: str = "./rule_packs"
    version: str = "1.0.0"
    governance_required: bool = True


class ConcurrencySettings(BaseSettings):
    max_workers: int = 64
    queue_size: int = 1000


class GovernanceSettings(BaseSettings):
    authority_boundary: str = "DECISION_INTELLIGENCE_CORE"
    enforce_checks: bool = True
    allow_staging_bypass: bool = False
    audit_log_all: bool = True


def governance_checks_enforced(cfg: Settings | None = None) -> bool:
    """Return whether governance validation is actually enforced.

    Staging may allow a temporary local bypass for isolated validation work, but
    production must always enforce the governance contract.
    """
    if cfg is None:
        cfg = settings
    env = getattr(cfg.meta, "env", "production")
    if env == "production":
        return bool(cfg.governance.enforce_checks)
    if env in {"staging", "development"}:
        return bool(cfg.governance.enforce_checks) and not bool(cfg.governance.allow_staging_bypass)
    return bool(cfg.governance.enforce_checks)


class CacheSettings(BaseSettings):
    ttl_seconds: int = 300
    max_size: int = 10_000


class AsyncTimeoutSettings(BaseSettings):
    default: int = 30
    long: int = 120
    replay: int = 600


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_nested_delimiter="__",
        env_prefix="TANTRA_",
        case_sensitive=False,
        extra="ignore",
    )

    app: AppSettings = Field(default_factory=AppSettings)
    meta: TantraMetaSettings = Field(default_factory=TantraMetaSettings)
    rajya: RajyaSettings = Field(default_factory=RajyaSettings)
    bucket: BucketSettings = Field(default_factory=BucketSettings)
    replay: ReplaySettings = Field(default_factory=ReplaySettings)
    insightflow: InsightFlowSettings = Field(default_factory=InsightFlowSettings)
    sarathi: SarathiSettings = Field(default_factory=SarathiSettings)
    registry: RegistrySettings = Field(default_factory=RegistrySettings)
    auth: AuthSettings = Field(default_factory=AuthSettings)
    secret: SecretSettings = Field(default_factory=SecretSettings)
    db: DBSettings = Field(default_factory=DBSettings)
    redis: RedisSettings = Field(default_factory=RedisSettings)
    log: LogSettings = Field(default_factory=LogSettings)
    metrics: MetricsSettings = Field(default_factory=MetricsSettings)
    tracing: TracingSettings = Field(default_factory=TracingSettings)
    circuit_breaker: CircuitBreakerSettings = Field(default_factory=CircuitBreakerSettings)
    retry: RetrySettings = Field(default_factory=RetrySettings)
    health: HealthSettings = Field(default_factory=HealthSettings)
    rule_pack: RulePackSettings = Field(default_factory=RulePackSettings)
    concurrency: ConcurrencySettings = Field(default_factory=ConcurrencySettings)
    governance: GovernanceSettings = Field(default_factory=GovernanceSettings)
    cache: CacheSettings = Field(default_factory=CacheSettings)
    async_timeout: AsyncTimeoutSettings = Field(default_factory=AsyncTimeoutSettings)


def _load_env_path() -> Path:
    candidates = [
        Path(__file__).resolve().parent.parent / ".env",
        Path.cwd() / ".env",
    ]
    for c in candidates:
        if c.exists():
            return c
    return candidates[0]


settings = Settings(_env_file=str(_load_env_path()))

for _p in [Path(settings.db.name).parent, Path(settings.log.file).parent, Path(settings.rule_pack.dir)]:
    try:
        _p.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
