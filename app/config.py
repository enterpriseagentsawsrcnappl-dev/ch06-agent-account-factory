"""Runtime settings, read from environment variables (12-factor)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FACTORY_", extra="ignore")

    database_url: str | None = None          # None: in-memory store (tests, local demo)
    model_provider: str = "offline"          # "offline" or "bedrock" (answer wording only)
    bedrock_model_id: str = "anthropic.claude-3-5-haiku-20241022-v1:0"
    aws_region: str = "us-east-1"
    landing_zone: str = "simulated"          # "simulated" (offline) or "aws" (Service Catalog; not exercised in tests)
    service_catalog_product_id: str | None = None
    drift_scan_hours: int = 6                # Requirement: guardrail drift is detected within 24 hours
    provision_budget_minutes: int = 30       # Requirement: a new account is ready in under 30 minutes


@lru_cache
def get_settings() -> Settings:
    return Settings()
