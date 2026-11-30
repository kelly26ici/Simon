"""Tests for Simon's typed application settings."""

from pydantic import SecretStr, ValidationError

from src.configs.settings import SimonSettings


def test_settings_defaults_are_typed():
    config = SimonSettings(_env_file=None)

    assert config.max_history == 10
    assert config.conversation_ttl_seconds == 604800
    assert config.whatsapp_max_message_length == 4096
    assert config.llm_temperature == 0.7
    assert config.redis_url.scheme == "redis"
    assert config.cors_origins == ["*"]


def test_environment_values_are_coerced_and_validated(monkeypatch):
    monkeypatch.setenv("MAX_HISTORY", "15")
    monkeypatch.setenv("WHATSAPP_FORMAT_DEBUG", "true")
    monkeypatch.setenv("LLM_TEMPERATURE", "0")

    config = SimonSettings(_env_file=None)

    assert config.max_history == 15
    assert config.whatsapp_format_debug is True
    assert config.llm_temperature == 0.0


def test_empty_environment_values_do_not_replace_defaults(monkeypatch):
    monkeypatch.setenv("MAX_HISTORY", "")

    config = SimonSettings(_env_file=None)

    assert config.max_history == 10


def test_environment_values_take_precedence_over_dotenv(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("MAX_HISTORY=3\n", encoding="utf-8")
    monkeypatch.setenv("MAX_HISTORY", "17")

    config = SimonSettings(_env_file=env_file)

    assert config.max_history == 17


def test_invalid_numeric_settings_fail_fast(monkeypatch):
    monkeypatch.setenv("MAX_HISTORY", "0")

    try:
        SimonSettings(_env_file=None)
    except ValidationError as exc:
        assert "max_history" in str(exc)
    else:
        raise AssertionError("MAX_HISTORY=0 must fail validation")


def test_invalid_temperature_fails_fast(monkeypatch):
    monkeypatch.setenv("LLM_TEMPERATURE", "2.1")

    try:
        SimonSettings(_env_file=None)
    except ValidationError as exc:
        assert "llm_temperature" in str(exc)
    else:
        raise AssertionError("LLM_TEMPERATURE above 2 must fail validation")


def test_secrets_are_masked_and_can_be_unwrapped_at_integration_boundary():
    config = SimonSettings(_env_file=None, NVIDIA_API_KEY="test-secret-value")

    assert isinstance(config.nvidia_api_key, SecretStr)
    assert "test-secret-value" not in repr(config)
    assert config.nvidia_api_key.get_secret_value() == "test-secret-value"


def test_cors_origins_are_trimmed_and_empty_entries_removed():
    config = SimonSettings(_env_file=None, CORS_ALLOWED_ORIGINS="https://a.example, https://b.example, ")

    assert config.cors_origins == ["https://a.example", "https://b.example"]
