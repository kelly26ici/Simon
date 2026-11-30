"""Typed application settings for Simon.

OS environment variables take precedence over the optional .env file.
Uppercase module-level names remain as a compatibility facade while
application modules migrate to the typed settings object.
"""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import AnyHttpUrl, Field, RedisDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class SimonSettings(BaseSettings):
    """Validated configuration for the Simon application."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        case_sensitive=True,
        populate_by_name=True,
        validate_default=True,
        loc_by_alias=False,
    )

    groq_api_key: SecretStr | None = Field(default=None, validation_alias="GROQ_API_KEY")
    groq_stt_model: str = Field(default="whisper-large-v3", min_length=1, validation_alias="GROQ_STT_MODEL")
    gemini_api_key: SecretStr | None = Field(default=None, validation_alias="GEMINI_API_KEY")
    nvidia_api_key: SecretStr | None = Field(default=None, validation_alias="NVIDIA_API_KEY")
    openrouter_api_key: SecretStr | None = Field(default=None, validation_alias="OPENROUTER_API_KEY")
    llm_provider: str = Field(default="", validation_alias="LLM_PROVIDER")
    llm_base_url: AnyHttpUrl | None = Field(default=None, validation_alias="LLM_BASE_URL")
    llm_api_key: SecretStr | None = Field(default=None, validation_alias="LLM_API_KEY")
    llm_model: str = Field(default="", validation_alias="LLM_MODEL")
    llm_temperature: float = Field(default=0.7, ge=0.0, le=2.0, validation_alias="LLM_TEMPERATURE")
    llm_max_output_tokens: int = Field(default=4096, gt=0, validation_alias="LLM_MAX_OUTPUT_TOKENS")
    llm_max_tool_iterations: int = Field(default=10, gt=0, validation_alias="LLM_MAX_TOOL_ITERATIONS")

    simon_staff_phone_numbers: str = Field(default="", validation_alias="SIMON_STAFF_PHONE_NUMBERS")

    meta_verify_token: SecretStr | None = Field(default=None, validation_alias="META_VERIFY_TOKEN")
    meta_app_secret: SecretStr | None = Field(default=None, validation_alias="META_APP_SECRET")
    meta_access_token: SecretStr | None = Field(default=None, validation_alias="META_ACCESS_TOKEN")
    meta_phone_number_id: str = Field(default="", validation_alias="META_PHONE_NUMBER_ID")
    meta_graph_api_version: str = Field(default="v23.0", min_length=1, validation_alias="META_GRAPH_API_VERSION")
    meta_graph_base_url: AnyHttpUrl = Field(default="https://graph.facebook.com", validation_alias="META_GRAPH_BASE_URL")
    local_dev: bool = Field(default=False, validation_alias="LOCAL_DEV")
    cors_allowed_origins: str = Field(default="*", validation_alias="CORS_ALLOWED_ORIGINS")

    max_history: int = Field(default=10, gt=0, validation_alias="MAX_HISTORY")
    conversation_ttl_seconds: int = Field(default=7 * 24 * 3600, gt=0, validation_alias="CONVERSATION_TTL_SECONDS")
    whatsapp_max_message_length: int = Field(default=4096, gt=0, le=4096, validation_alias="WHATSAPP_MAX_MESSAGE_LENGTH")
    whatsapp_table_mode: Literal["text", "image"] = Field(default="text", validation_alias="WHATSAPP_TABLE_MODE")
    whatsapp_format_debug: bool = Field(default=False, validation_alias="WHATSAPP_FORMAT_DEBUG")

    qdrant_api_key: SecretStr | None = Field(default=None, validation_alias="QDRANT_API_KEY")
    qdrant_url: AnyHttpUrl = Field(
        default="https://a0b2e76d-24c4-4b21-85c5-e073d161e431.europe-west3-0.gcp.cloud.qdrant.io",
        validation_alias="QDRANT_URL",
    )

    mpesa_base_url: AnyHttpUrl = Field(default="https://sandbox.safaricom.co.ke", validation_alias="MPESA_BASE_URL")
    consumer_secret: SecretStr | None = Field(default=None, validation_alias="CONSUMER_SECRET")
    consumer_key: SecretStr | None = Field(default=None, validation_alias="CONSUMER_KEY")
    passkey: SecretStr | None = Field(default=None, validation_alias="PASSKEY")
    shortcode: str | None = Field(default=None, validation_alias="SHORTCODE")
    callback_url: AnyHttpUrl | None = Field(default=None, validation_alias="CALLBACK_URL")
    mpesa_webhook_secret: SecretStr | None = Field(default=None, validation_alias="MPESA_WEBHOOK_SECRET")

    redis_url: RedisDsn = Field(default="redis://localhost:6379", validation_alias="REDIS_URL")
    supabase_url: AnyHttpUrl | None = Field(default=None, validation_alias="SUPABASE_URL")
    supabase_key: SecretStr | None = Field(default=None, validation_alias="SUPABASE_KEY")

    tavily_api_key: SecretStr | None = Field(default=None, validation_alias="TAVILY_API_KEY")
    cloudflare_account_id: str | None = Field(default=None, validation_alias="CLOUDFLARE_ACCOUNT_ID")
    cloudflare_api_token: SecretStr | None = Field(default=None, validation_alias="CLOUDFLARE_API_TOKEN")
    render_base_url: AnyHttpUrl = Field(default="https://samantha-nrev.onrender.com", validation_alias="RENDER_BASE_URL")

    samantha_web_api_key: SecretStr | None = Field(default=None, validation_alias="SAMANTHA_WEB_API_KEY")
    telegram_bot_token: SecretStr | None = Field(default=None, validation_alias="TELEGRAM_BOT_TOKEN")
    simon_chat_id: str = Field(default="", validation_alias="SIMON_CHAT_ID")

    log_level: Literal["TRACE", "DEBUG", "INFO", "SUCCESS", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO",
        validation_alias="LOG_LEVEL",
    )
    log_file: Path | None = Field(default=Path("logs/simon.log"), validation_alias="LOG_FILE")

    @property
    def cors_origins(self) -> list[str]:
        """Return non-empty CORS origins from the comma-separated setting."""
        return [origin for raw in self.cors_allowed_origins.split(",") if (origin := raw.strip())]


def _secret_value(value: SecretStr | None) -> str | None:
    """Unwrap a secret only at legacy integration boundaries."""
    return value.get_secret_value() if value is not None else None


def _base_url(value: AnyHttpUrl | None, default: str = "") -> str:
    """Convert a validated base URL to the string form expected by existing SDKs."""
    return str(value).rstrip("/") if value is not None else default


settings = SimonSettings()

# Backwards-compatible exports. New code should use the typed settings object.
GROQ_API_KEY = _secret_value(settings.groq_api_key)
GROQ_STT_MODEL = settings.groq_stt_model
GEMINI_API_KEY = _secret_value(settings.gemini_api_key)
NVIDIA_API_KEY = _secret_value(settings.nvidia_api_key)
OPENROUTER_API_KEY = _secret_value(settings.openrouter_api_key)

LLM_PROVIDER = settings.llm_provider
LLM_BASE_URL = _base_url(settings.llm_base_url)
LLM_API_KEY = _secret_value(settings.llm_api_key) or ""
LLM_MODEL = settings.llm_model
LLM_TEMPERATURE = str(settings.llm_temperature)
LLM_MAX_OUTPUT_TOKENS = settings.llm_max_output_tokens
LLM_MAX_TOOL_ITERATIONS = settings.llm_max_tool_iterations

SIMON_STAFF_PHONE_NUMBERS = settings.simon_staff_phone_numbers

META_VERIFY_TOKEN = _secret_value(settings.meta_verify_token) or ""
META_APP_SECRET = _secret_value(settings.meta_app_secret) or ""
META_ACCESS_TOKEN = _secret_value(settings.meta_access_token) or ""
META_PHONE_NUMBER_ID = settings.meta_phone_number_id
META_GRAPH_API_VERSION = settings.meta_graph_api_version
META_GRAPH_BASE_URL = _base_url(settings.meta_graph_base_url)
LOCAL_DEV = settings.local_dev
CORS_ALLOWED_ORIGINS = settings.cors_allowed_origins

MAX_HISTORY = settings.max_history
CONVERSATION_TTL_SECONDS = settings.conversation_ttl_seconds
WHATSAPP_MAX_MESSAGE_LENGTH = settings.whatsapp_max_message_length
WHATSAPP_TABLE_MODE = settings.whatsapp_table_mode
WHATSAPP_FORMAT_DEBUG = settings.whatsapp_format_debug

QDRANT_API_KEY = _secret_value(settings.qdrant_api_key)
QDRANT_URL = _base_url(settings.qdrant_url)

MPESA_BASE_URL = _base_url(settings.mpesa_base_url)
CONSUMER_SECRET = _secret_value(settings.consumer_secret)
CONSUMER_KEY = _secret_value(settings.consumer_key)
PASSKEY = _secret_value(settings.passkey)
SHORTCODE = settings.shortcode
CALLBACK_URL = str(settings.callback_url) if settings.callback_url is not None else None
MPESA_WEBHOOK_SECRET = _secret_value(settings.mpesa_webhook_secret)

REDIS_URL = str(settings.redis_url)
SUPABASE_URL = _base_url(settings.supabase_url)
SUPABASE_KEY = _secret_value(settings.supabase_key) or ""

TAVILY_API_KEY = _secret_value(settings.tavily_api_key)
CLOUDFLARE_ACCOUNT_ID = settings.cloudflare_account_id
CLOUDFLARE_API_TOKEN = _secret_value(settings.cloudflare_api_token)
RENDER_BASE_URL = _base_url(settings.render_base_url)

SAMANTHA_WEB_API_KEY = _secret_value(settings.samantha_web_api_key) or ""
TELEGRAM_BOT_TOKEN = _secret_value(settings.telegram_bot_token) or ""
SIMON_CHAT_ID = settings.simon_chat_id

LOG_LEVEL = settings.log_level
LOG_FILE = str(settings.log_file) if settings.log_file is not None else None
