"""Tests for the NVIDIA model cascade and in-flight failover."""

import time
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from openai import RateLimitError

from src.configs.constants import DEFAULT_NVIDIA_MODEL, NVIDIA_CASCADE_MODELS
from src.services.llm import (
    LLMRateLimitError, ModelCascadeManager, _build_openai_messages,
    _clean_output_text, ask_llm, resolve_llm_config,
)


def test_nvidia_cascade_starts_with_requested_models_in_order():
    assert NVIDIA_CASCADE_MODELS == [
        "stepfun-ai/step-5-preview",
        "minimaxai/minimax-m3.1-flash",
        "nvidia/nemotron-3.5-lightning-30b-a3b",
    ]
    assert DEFAULT_NVIDIA_MODEL == NVIDIA_CASCADE_MODELS[0]


def test_cascade_manager_initialization():
    manager = ModelCascadeManager(
        primary_model=DEFAULT_NVIDIA_MODEL,
        cascade_models=NVIDIA_CASCADE_MODELS,
        reset_cooldown_seconds=3600.0,
    )
    assert manager.get_active_model() == DEFAULT_NVIDIA_MODEL
    assert manager.get_candidates() == NVIDIA_CASCADE_MODELS


def test_cascade_manager_record_failure_shifts_to_next():
    manager = ModelCascadeManager(
        primary_model=DEFAULT_NVIDIA_MODEL,
        cascade_models=NVIDIA_CASCADE_MODELS,
        reset_cooldown_seconds=3600.0,
    )
    next_model = manager.record_failure(DEFAULT_NVIDIA_MODEL, Exception("temporary failure"))
    assert next_model == "minimaxai/minimax-m3.1-flash"
    assert manager.get_active_model() == "minimaxai/minimax-m3.1-flash"
    assert manager.get_candidates() == [
        "minimaxai/minimax-m3.1-flash",
        "nvidia/nemotron-3.5-lightning-30b-a3b",
        DEFAULT_NVIDIA_MODEL,
    ]


def test_cascade_manager_auto_reset_after_cooldown():
    manager = ModelCascadeManager(
        primary_model=DEFAULT_NVIDIA_MODEL,
        cascade_models=NVIDIA_CASCADE_MODELS,
        reset_cooldown_seconds=3600.0,
    )
    manager.record_failure(DEFAULT_NVIDIA_MODEL, Exception("temporary failure"))
    manager._last_demote_time = time.monotonic() - 3601.0
    assert manager.get_active_model() == DEFAULT_NVIDIA_MODEL


def test_cascade_manager_manual_reset():
    manager = ModelCascadeManager(
        primary_model=DEFAULT_NVIDIA_MODEL,
        cascade_models=NVIDIA_CASCADE_MODELS,
    )
    manager.record_failure(DEFAULT_NVIDIA_MODEL, Exception("temporary failure"))
    manager.reset_to_primary()
    assert manager.get_active_model() == DEFAULT_NVIDIA_MODEL


def test_clean_output_text_strips_think_tags():
    assert _clean_output_text("<think>private reasoning</think>answer") == "answer"


def test_clean_output_text_never_uses_reasoning_as_customer_text():
    msg = MagicMock()
    msg.reasoning_content = "private reasoning"
    assert _clean_output_text(None, msg) == ""


def test_reasoning_content_is_preserved_in_assistant_history():
    messages = _build_openai_messages([{
        "role": "assistant",
        "content": None,
        "reasoning_content": "reasoning token sequence",
        "tool_calls": [],
    }])
    assert messages[-1]["reasoning_content"] == "reasoning token sequence"


@pytest.mark.asyncio
async def test_ask_llm_in_flight_failover_success():
    manager = ModelCascadeManager(
        primary_model=DEFAULT_NVIDIA_MODEL,
        cascade_models=[DEFAULT_NVIDIA_MODEL, "minimaxai/minimax-m3.1-flash"],
    )
    choice = MagicMock()
    choice.message.content = "Fallback answer."
    choice.message.tool_calls = None
    choice.message.reasoning_content = None
    choice.finish_reason = "stop"
    response = MagicMock()
    response.choices = [choice]

    request = httpx.Request("POST", "https://integrate.api.nvidia.com/v1/chat/completions")
    response_429 = httpx.Response(429, request=request, text='{"error":"Rate limited"}')
    rate_error = RateLimitError("Rate limited", response=response_429, body={"error":"Rate limited"})

    mock_client = AsyncMock()
    mock_client.chat.completions.create = AsyncMock(side_effect=[rate_error, response])
    with patch("src.services.llm.client", mock_client), patch("src.services.llm.cascade_manager", manager):
        result = await ask_llm(history=[{"role":"user","content":"Hello"}])
        assert result.output_text == "Fallback answer."
        assert mock_client.chat.completions.create.call_count == 2
        assert manager.get_active_model() == "minimaxai/minimax-m3.1-flash"


@pytest.mark.asyncio
async def test_ask_llm_all_models_fail_raises():
    manager = ModelCascadeManager(primary_model="model-a", cascade_models=["model-a","model-b"])
    request = httpx.Request("POST", "https://integrate.api.nvidia.com/v1/chat/completions")
    response = httpx.Response(429, request=request, text='{"error":"Rate limited"}')
    rate_error = RateLimitError("Rate limited", response=response, body={"error":"Rate limited"})
    mock_client = AsyncMock()
    mock_client.chat.completions.create = AsyncMock(side_effect=[rate_error, rate_error])
    with patch("src.services.llm.client", mock_client), patch("src.services.llm.cascade_manager", manager):
        with pytest.raises(LLMRateLimitError):
            await ask_llm(history=[{"role":"user","content":"Hello"}])


def test_resolve_llm_config_prefers_nvidia_when_multiple_keys_exist():
    with patch("src.services.llm.NVIDIA_API_KEY","nvapi-test"), patch(
        "src.services.llm.OPENROUTER_API_KEY","or-test"
    ), patch("src.services.llm.GROQ_API_KEY","groq-test"), patch(
        "src.services.llm.LLM_BASE_URL",""
    ), patch("src.services.llm.LLM_API_KEY",""), patch("src.services.llm.LLM_PROVIDER",""):
        provider, base_url, api_key, model = resolve_llm_config()
        assert provider == "nvidia"
        assert base_url == "https://integrate.api.nvidia.com/v1"
        assert api_key == "nvapi-test"
        assert model == DEFAULT_NVIDIA_MODEL


def test_obsolete_poolside_setting_falls_through_to_nvidia():
    with patch("src.services.llm.NVIDIA_API_KEY","nvapi-test"), patch(
        "src.services.llm.LLM_PROVIDER","poolside"
    ), patch("src.services.llm.LLM_BASE_URL",""), patch(
        "src.services.llm.LLM_API_KEY",""
    ), patch("src.services.llm.OPENROUTER_API_KEY",None), patch(
        "src.services.llm.GROQ_API_KEY",None
    ):
        provider, base_url, api_key, model = resolve_llm_config()
        assert provider == "nvidia"
        assert base_url == "https://integrate.api.nvidia.com/v1"
        assert api_key == "nvapi-test"
        assert model == DEFAULT_NVIDIA_MODEL
