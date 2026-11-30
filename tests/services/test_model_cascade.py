"""Tests for Simon's LangChain agent configuration and message adaptation."""

from unittest.mock import patch

from langchain.agents.middleware import ModelFallbackMiddleware, ModelCallLimitMiddleware, ToolCallLimitMiddleware
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_nvidia_ai_endpoints._utils import convert_message_to_dict
from pydantic import BaseModel

from src.configs.constants import DEFAULT_NVIDIA_MODEL, NVIDIA_CASCADE_MODELS
from src.services.agent import (
    _public_schema,
    _resolve_primary_and_fallbacks,
    _to_langchain_messages,
    get_agent,
    is_staff_phone,
)
from src.services.llm import _build_openai_messages, _clean_output_text, resolve_llm_config
from src.messages.chats.text_handler import _explicit_stk_amount


def test_nvidia_fallback_order_is_stable():
    assert NVIDIA_CASCADE_MODELS == [
        "stepfun-ai/step-5-preview",
        "minimaxai/minimax-m3.1-flash",
        "nvidia/nemotron-3.5-lightning-30b-a3b",
    ]
    assert DEFAULT_NVIDIA_MODEL == NVIDIA_CASCADE_MODELS[0]


def test_chatnvidia_models_are_constructed_in_fallback_order():
    class FakeChatModel:
        def __init__(self, model_name):
            self.model = model_name

    with patch("src.services.agent.NVIDIA_API_KEY", "nvapi-test"), patch(
        "src.services.agent._nvidia_model",
        side_effect=lambda name: FakeChatModel(name),
    ):
        primary, fallbacks = _resolve_primary_and_fallbacks()

    assert primary.model == DEFAULT_NVIDIA_MODEL
    assert [model.model for model in fallbacks] == NVIDIA_CASCADE_MODELS[1:]


def test_agent_uses_fallback_and_execution_limit_middleware():
    class FakeModel:
        pass

    fake_primary = FakeModel()
    fake_fallbacks = [FakeModel(), FakeModel()]
    with patch(
        "src.services.agent._resolve_primary_and_fallbacks",
        return_value=(fake_primary, fake_fallbacks),
    ), patch("src.services.agent._registered_tools", return_value=[]), patch(
        "src.services.agent.create_agent", side_effect=lambda **kwargs: kwargs
    ):
        get_agent.cache_clear()
        configuration = get_agent(4)

    middleware = configuration["middleware"]
    assert any(isinstance(item, ModelFallbackMiddleware) for item in middleware)
    assert any(isinstance(item, ModelCallLimitMiddleware) for item in middleware)
    assert any(isinstance(item, ToolCallLimitMiddleware) for item in middleware)
    fallback = next(item for item in middleware if isinstance(item, ModelFallbackMiddleware))
    assert fallback.models == fake_fallbacks
    get_agent.cache_clear()


def test_customer_identity_is_not_exposed_in_tool_schema():
    class CustomerToolSchema(BaseModel):
        phone_number: str
        query: str

    public_schema = _public_schema(CustomerToolSchema)
    assert "phone_number" not in public_schema.model_fields
    assert "query" in public_schema.model_fields


def test_persisted_messages_become_langchain_messages():
    messages = _build_openai_messages([
        {"role": "user", "content": [{"type": "input_text", "text": "Find a house"}]},
        {
            "role": "assistant",
            "content": None,
            "reasoning_content": "private reasoning payload",
            "tool_calls": [{
                "id": "call-1",
                "type": "function",
                "function": {
                    "name": "search_properties",
                    "arguments": "{\"location\":\"Kilimani\"}",
                },
            }],
        },
    ])
    converted = _to_langchain_messages(messages)

    assert isinstance(converted[0], SystemMessage)
    assert isinstance(converted[1], HumanMessage)
    assistant = converted[2]
    assert isinstance(assistant, AIMessage)
    assert assistant.additional_kwargs["reasoning_content"] == "private reasoning payload"
    assert assistant.additional_kwargs["_reasoning_api_fields"] == ["reasoning_content"]
    assert assistant.tool_calls[0]["name"] == "search_properties"
    assert assistant.tool_calls[0]["args"] == {"location": "Kilimani"}

    # Verify the actual NVIDIA provider serializer retains its non-standard
    # reasoning field and raw tool-call payload on the next model turn.
    provider_message = convert_message_to_dict(assistant)
    assert provider_message["reasoning_content"] == "private reasoning payload"
    assert provider_message["tool_calls"][0]["id"] == "call-1"


def test_clean_output_text_strips_reasoning_tags():
    assert _clean_output_text("<think>private reasoning</think>answer") == "answer"


def test_resolve_llm_config_prefers_nvidia_when_multiple_keys_exist():
    with patch("src.services.llm.NVIDIA_API_KEY", "nvapi-test"), patch(
        "src.services.llm.OPENROUTER_API_KEY", "or-test"
    ), patch("src.services.llm.GROQ_API_KEY", "groq-test"), patch(
        "src.services.llm.LLM_BASE_URL", ""
    ), patch("src.services.llm.LLM_API_KEY", ""), patch("src.services.llm.LLM_PROVIDER", ""):
        provider, base_url, api_key, model = resolve_llm_config()

    assert provider == "nvidia"
    assert base_url == "https://integrate.api.nvidia.com/v1"
    assert api_key == "nvapi-test"
    assert model == DEFAULT_NVIDIA_MODEL


def test_obsolete_poolside_setting_falls_through_to_nvidia():
    with patch("src.services.llm.NVIDIA_API_KEY", "nvapi-test"), patch(
        "src.services.llm.LLM_PROVIDER", "poolside"
    ), patch("src.services.llm.LLM_BASE_URL", ""), patch(
        "src.services.llm.LLM_API_KEY", ""
    ), patch("src.services.llm.OPENROUTER_API_KEY", None), patch(
        "src.services.llm.GROQ_API_KEY", None
    ):
        provider, base_url, api_key, model = resolve_llm_config()

    assert provider == "nvidia"
    assert base_url == "https://integrate.api.nvidia.com/v1"
    assert api_key == "nvapi-test"
    assert model == DEFAULT_NVIDIA_MODEL


def test_explicit_stk_request_extracts_exact_amount():
    assert _explicit_stk_amount("Please send an STK push for KES 5,000") == 5000
    assert _explicit_stk_amount("Initiate a payment prompt for KSH 125") == 125


def test_stk_request_requires_action_and_one_whole_amount():
    assert _explicit_stk_amount("Check my STK push for KES 100") is None
    assert _explicit_stk_amount("Send an STK push for KES 100 and KES 200") is None
    assert _explicit_stk_amount("Send an STK push for KES 100.50") is None



def test_staff_identity_uses_server_allowlist():
    with patch("src.services.agent.SIMON_STAFF_PHONE_NUMBERS", "0701454854,254711000000"):
        assert is_staff_phone("254701454854")
        assert is_staff_phone("0711000000")
        assert not is_staff_phone("254700000000")
        assert not is_staff_phone(None)


def test_explicit_stk_request_allows_direct_affirmative_requests():
    assert _explicit_stk_amount("Can you send an STK push for KES 5,000?") == 5000
    assert _explicit_stk_amount("I need you to initiate a payment prompt for KSH 125") == 125


def test_explicit_stk_request_rejects_negated_requests():
    assert _explicit_stk_amount("Don't send an STK push for KES 5,000") is None
    assert _explicit_stk_amount("Do not initiate a payment prompt for KSH 125") is None
    assert _explicit_stk_amount("I am not asking you to send an STK push for KES 5,000") is None
    assert _explicit_stk_amount("Never trigger an STK push for KES 5,000") is None
    assert _explicit_stk_amount("Don’t send an STK push for KES 5,000") is None


def test_explicit_stk_request_rejects_questions_and_hypotheticals():
    assert _explicit_stk_amount("How do I send an STK push for KES 5,000?") is None
    assert _explicit_stk_amount("Do you send an STK push for KES 5,000?") is None
    assert _explicit_stk_amount("What happens if you send an STK push for KES 5,000?") is None
    assert _explicit_stk_amount("Could I ask you to send an STK push for KES 5,000?") is None
    assert _explicit_stk_amount("Would it be possible to send an STK push for KES 5,000?") is None
    assert _explicit_stk_amount("Please send an STK push for KES 5,000 only if I confirm") is None
