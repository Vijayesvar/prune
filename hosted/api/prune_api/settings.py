"""Configuration from environment variables."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Environment-driven settings (prefix-free names, e.g. ``DATABASE_URL``)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./prune_dev.sqlite"
    redis_url: str = "redis://localhost:6379"
    api_jwt_secret: str = "dev-secret-change-me"
    """Shared with the frontend (Auth.js) to sign user tokens for the API."""
    app_url: str = "http://localhost:3000"
    ingest_inline: bool = True
    """Aggregate OTLP spans in the request (dev/tests) instead of enqueueing to the worker."""
    resend_api_key: str | None = None
    email_from: str = "Prune <alerts@prune-agents.dev>"
    billing_provider: str = "paddle"
    paddle_api_key: str | None = None
    paddle_webhook_secret: str = "paddle-dev-secret"
    paddle_environment: str = "sandbox"
    paddle_price_pro: str = "pri_pro_test"
    paddle_price_agency: str = "pri_agency_test"
    stripe_api_key: str | None = None
    stripe_webhook_secret: str = "stripe-dev-secret"
    stripe_price_pro: str = "price_pro_test"
    stripe_price_agency: str = "price_agency_test"
    drop_text_attributes: bool = True


@lru_cache
def get_settings() -> Settings:
    """Cached settings instance."""
    return Settings()
