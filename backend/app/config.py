"""환경설정. 비밀값(개인키, API 키)은 .env 에서만 읽고 코드·로그에 남기지 않는다."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]

ROLE_NAMES = [
    "deployer", "admin", "bank", "hug", "registry_oracle", "tax_oracle",
    "civil_oracle", "broker", "landlord", "tenant",
]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore", populate_by_name=True)

    rpc_url: str = Field("http://127.0.0.1:8545", alias="RPC_URL")
    deployment_name: str = Field("local", alias="DEPLOYMENT_NAME")
    deployments_dir: Path = Field(ROOT / "deployments", alias="DEPLOYMENTS_DIR")
    database_url: str = Field("sqlite:///./data/safejeonse.db", alias="DATABASE_URL")

    owner_hmac_secret: SecretStr = Field(SecretStr("change-me-demo-only"), alias="OWNER_HMAC_SECRET")
    admin_api_token: SecretStr = Field(SecretStr("change-me"), alias="ADMIN_API_TOKEN")

    adapter_enabled: bool = Field(True, alias="ADAPTER_ENABLED")
    adapter_poll_seconds: float = Field(2.0, alias="ADAPTER_POLL_SECONDS")
    heartbeat_interval_seconds: int = Field(300, alias="HEARTBEAT_INTERVAL_SECONDS")
    oracle_submit_mode: str = Field("sig", alias="ORACLE_SUBMIT_MODE")  # sig | direct
    opposability_mode: str = Field("demo", alias="OPPOSABILITY_MODE")  # calendar | demo
    demo_opposability_delay_seconds: int = Field(60, alias="DEMO_OPPOSABILITY_DELAY_SECONDS")
    max_attempts: int = Field(5, alias="ADAPTER_MAX_ATTEMPTS")

    indexer_enabled: bool = Field(True, alias="INDEXER_ENABLED")
    indexer_poll_seconds: float = Field(3.0, alias="INDEXER_POLL_SECONDS")
    # reorg 에 대비해 head - CONFIRMATIONS 까지만 확정 처리한다(로컬 anvil 은 0, Sepolia 는 2 이상 권장)
    confirmations: int = Field(2, alias="CONFIRMATIONS")
    # eth_getLogs 한 번에 조회할 블록 수. 공급자 제한(확인 필요)에 걸리면 자동으로 절반으로 줄여 재시도한다
    log_block_range: int = Field(500, alias="LOG_BLOCK_RANGE")

    deployer_private_key: SecretStr | None = Field(None, alias="DEPLOYER_PRIVATE_KEY")
    admin_private_key: SecretStr | None = Field(None, alias="ADMIN_PRIVATE_KEY")
    bank_private_key: SecretStr | None = Field(None, alias="BANK_PRIVATE_KEY")
    hug_private_key: SecretStr | None = Field(None, alias="HUG_PRIVATE_KEY")
    registry_oracle_private_key: SecretStr | None = Field(None, alias="REGISTRY_ORACLE_PRIVATE_KEY")
    tax_oracle_private_key: SecretStr | None = Field(None, alias="TAX_ORACLE_PRIVATE_KEY")
    civil_oracle_private_key: SecretStr | None = Field(None, alias="CIVIL_ORACLE_PRIVATE_KEY")
    broker_private_key: SecretStr | None = Field(None, alias="BROKER_PRIVATE_KEY")
    landlord_private_key: SecretStr | None = Field(None, alias="LANDLORD_PRIVATE_KEY")
    tenant_private_key: SecretStr | None = Field(None, alias="TENANT_PRIVATE_KEY")

    def key_for(self, role: str) -> str:
        v = getattr(self, f"{role}_private_key", None)
        if v is None or not v.get_secret_value():
            raise RuntimeError(f"{role.upper()}_PRIVATE_KEY 가 설정되지 않았습니다")
        return v.get_secret_value()

    @property
    def deployment_path(self) -> Path:
        return self.deployments_dir / f"{self.deployment_name}.json"


@lru_cache
def get_settings() -> Settings:
    return Settings()
