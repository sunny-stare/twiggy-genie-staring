"""Application configuration via environment variables."""

from __future__ import annotations

from urllib.parse import urlsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True
    )

    app_env: str = "development"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    log_level: str = "INFO"

    database_url: str = "postgresql+psycopg://twiggy:twiggy_dev_password@localhost:5432/twiggy_genie"
    secret_key: str = "dev-only-insecure-secret-change-me"
    access_token_expire_minutes: int = 60
    production_eval_token_enabled: bool = False
    eval_token_expire_minutes: int = 30
    eval_token_rate_limit_per_min: int = 30

    login_rate_limit_per_min: int = 15
    signup_rate_limit_per_min: int = 5
    mcp_allowed_hosts: str = "localhost,localhost:*,127.0.0.1,127.0.0.1:*,[::1],[::1]:*"
    render_external_hostname: str = ""

    @property
    def production(self) -> bool:
        return self.app_env.strip().lower() in {"prod", "production"}

    @model_validator(mode="after")
    def validate_signing_key(self) -> Settings:
        if self.production and (
            len(self.secret_key.strip().encode()) < 32
            or self.secret_key.strip() in {
                "dev-only-insecure-secret-change-me", "replace-with-32-byte-random-secret"
            }
        ):
            raise ValueError("Production SECRET_KEY requires a random secret of at least 32 bytes")
        return self

    allowed_origins: str = "http://localhost:5173,http://localhost:8000"
    checkout_item_tax_bps: int = Field(default=0, ge=0, le=10_000)
    dataset_dir: str = "./data/raw/twiggy_genie_v1"

    mcp_path: str = "/mcp"
    mcp_oauth_issuer: str = ""
    mcp_internal_url: str = ""
    mcp_max_tool_calls_per_turn: int = 12
    mcp_rate_limit_per_min: int = 120
    mcp_rate_limit_burst_10s: int = 40

    # M3.1 LLM provider settings (primary + optional fallback or ordered chain)
    llm_provider: str = ""
    llm_model: str = ""
    llm_fallback_provider: str = ""
    llm_fallback_model: str = ""
    llm_fallback_chain: str = ""
    llm_timeout_seconds: float = 20.0
    llm_max_retries: int = 0
    llm_nvidia_rpm: int = 0
    gemini_api_key: str = ""
    nvidia_api_key: str = ""
    openrouter_api_key: str = ""

    # M2.2 order lifecycle simulator delays (seconds)
    order_accept_delay_seconds: int = 15
    order_prepare_delay_seconds: int = 120
    order_cancel_window_seconds: int = 120
    order_dispatch_delay_seconds: int = 45
    order_deliver_delay_seconds: int = 60
    lifecycle_worker_enabled: bool = True
    lifecycle_worker_poll_seconds: float = 5.0

    # Shop serving clock cycle (IST, handles normal & overnight windows)
    enforce_serving_hours: bool = True
    closing_soon_minutes: int = 30
    serving_clock_iso: str = ""

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @model_validator(mode="after")
    def validate_mcp_oauth_issuer(self) -> Settings:
        if self.mcp_oauth_issuer:
            issuer = urlsplit(self.mcp_oauth_issuer)
            loopback = issuer.hostname in {"localhost", "127.0.0.1", "::1"}
            if (
                not issuer.hostname
                or issuer.username is not None
                or issuer.path
                or issuer.query
                or issuer.fragment
                or (issuer.scheme != "https" and not (
                    issuer.scheme == "http" and loopback and not self.production
                ))
            ):
                raise ValueError("MCP_OAUTH_ISSUER must be a canonical HTTPS origin")
        return self


settings = Settings()
