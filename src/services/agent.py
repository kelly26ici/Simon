"""LangChain agent construction, native tools, and transitional registry adapters."""

from __future__ import annotations

import json
import re
from copy import copy
from functools import lru_cache
from typing import Any, TypedDict

from loguru import logger
from pydantic import create_model

from langchain.agents import create_agent
from langchain.agents.middleware import (
    ModelCallLimitMiddleware,
    ModelFallbackMiddleware,
    ToolCallLimitMiddleware,
)
from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.tools import BaseTool, StructuredTool
from langgraph.prebuilt import ToolRuntime
from langchain_nvidia_ai_endpoints import ChatNVIDIA

from src.configs.constants import DEFAULT_NVIDIA_MODEL, NVIDIA_CASCADE_MODELS
from src.configs.settings import (
    LLM_BASE_URL,
    LLM_API_KEY,
    LLM_MODEL,
    LLM_PROVIDER,
    LLM_TEMPERATURE,
    LLM_MAX_OUTPUT_TOKENS,
    LLM_MAX_TOOL_ITERATIONS,
    NVIDIA_API_KEY,
    SIMON_STAFF_PHONE_NUMBERS,
)
from src.tools.registry import registry


MAX_OUTPUT_TOKENS = LLM_MAX_OUTPUT_TOKENS
DEFAULT_MAX_TOOL_ITERATIONS = LLM_MAX_TOOL_ITERATIONS
NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"

IDENTITY_FIELDS = {
    "phone_number": "customer_phone",
    "customer_phone": "customer_phone",
    "partya": "customer_phone",
}


class SimonAgentContext(TypedDict):
    """Trusted request context. Values are supplied by the application, never the model."""

    customer_phone: str | None
    channel: str
    actor_role: str
    payment_authorized: bool
    payment_amount: int | None


def _normalise_phone(value: str) -> str:
    digits = re.sub(r"\D", "", value)
    if digits.startswith("0") and len(digits) == 10:
        return "254" + digits[1:]
    if len(digits) == 9 and digits.startswith("7"):
        return "254" + digits
    return digits


def is_staff_phone(phone: str | None) -> bool:
    """Check sender identity against the server-configured staff allowlist."""
    if not phone:
        return False
    allowed = {
        _normalise_phone(candidate.strip())
        for candidate in SIMON_STAFF_PHONE_NUMBERS.split(",")
        if candidate.strip()
    }
    return _normalise_phone(phone) in allowed


def _public_schema(tool_schema: type) -> type:
    """Return a schema that deliberately omits customer identity fields."""
    fields: dict[str, tuple[Any, Any]] = {}
    for name, field in tool_schema.model_fields.items():
        if name.lower() in IDENTITY_FIELDS:
            continue
        fields[name] = (field.annotation, copy(field))

    return create_model(
        f"{tool_schema.__name__}AgentInput",
        __config__=tool_schema.model_config,
        **fields,
    )


def registry_tool_adapter(tool: Any) -> StructuredTool:
    """Adapt one existing registry entry without changing its business handler."""
    public_schema = _public_schema(tool.schema)

    async def invoke(runtime: ToolRuntime, **kwargs: Any) -> str:
        context = runtime.context or {}
        payload = dict(kwargs)

        for field_name in tool.schema.model_fields:
            context_key = IDENTITY_FIELDS.get(field_name.lower())
            if context_key:
                trusted_value = context.get(context_key)
                if not trusted_value:
                    return json.dumps({
                        "error": "This action requires a verified customer phone number from the active channel.",
                        "error_type": "missing_trusted_identity",
                        "retry_useful": False,
                    })
                payload[field_name] = _normalise_phone(str(trusted_value))

        if tool.name == "create_property" and context.get("actor_role") != "staff":
            return json.dumps({
                "error": "Property creation is restricted to authenticated staff.",
                "error_type": "forbidden",
                "retry_useful": False,
            })

        if tool.name == "send_stk_push":
            requested_amount = context.get("payment_amount")
            if (
                not context.get("payment_authorized", False)
                or requested_amount is None
                or int(payload.get("Amount", 0)) != int(requested_amount)
            ):
                return json.dumps({
                    "error": "Payment initiation requires an explicit current request for an STK push with the exact amount.",
                    "error_type": "payment_confirmation_required",
                    "retry_useful": False,
                })

        if tool.name == "check_transaction_status":
            trusted_phone = context.get("customer_phone")
            checkout_id = str(payload.get("checkout_request_id") or "")
            if not trusted_phone or not checkout_id:
                return json.dumps({
                    "error": "Payment status checks require the verified customer identity.",
                    "error_type": "missing_trusted_identity",
                    "retry_useful": False,
                })
            from src.services.db import db
            from src.tools.mpesa.store import transaction_store

            payment_record = await db.get_mpesa_transaction(checkout_id)
            if payment_record is None:
                # Compatibility for an accepted STK request whose durable
                # persistence explicitly degraded; this cache may be local-only.
                payment_record = await transaction_store.get(checkout_id)
            recorded_phone = _normalise_phone(str((payment_record or {}).get("phone_number") or ""))
            if not payment_record or recorded_phone != _normalise_phone(str(trusted_phone)):
                return json.dumps({
                    "error": "No payment with that reference belongs to the current customer.",
                    "error_type": "payment_not_found",
                    "retry_useful": False,
                })

        result = await registry.execute(
            call_id=f"langchain:{tool.name}",
            tool_name=tool.name,
            raw_arguments=json.dumps(payload, default=str),
        )
        return str(result.get("output", result))

    invoke.__name__ = f"invoke_{tool.name}"
    return StructuredTool.from_function(
        coroutine=invoke,
        name=tool.name,
        description=(tool.declaration.get("description") or "").strip(),
        args_schema=public_schema,
    )


def _registered_tools() -> list[BaseTool]:
    # Importing src.tools performs registration for tools not yet migrated.
    import src.tools  # noqa: F401
    from src.tools.finance import calculate_mortgage
    from src.tools.support import get_support_contact
    from src.tools.tavily import web_search
    from src.tools.properties.tools import get_property_details, search_properties, semantic_search_properties, compare_properties, create_property
    from src.tools.memory.tools import get_customer_preferences, check_payment_history, search_past_conversations
    from src.tools.schedule_meeting import get_my_scheduled_viewings

    registry_tools = [
        registry_tool_adapter(tool) for tool in registry.get_registered_tools()
    ]
    native_tools: list[BaseTool] = [
        calculate_mortgage,
        get_support_contact,
        web_search,
        get_property_details,
        search_properties,
        semantic_search_properties,
        compare_properties,
        create_property,
        get_customer_preferences,
        check_payment_history,
        search_past_conversations,
        get_my_scheduled_viewings,
    ]
    tools = [*registry_tools, *native_tools]
    logger.info(
        "Prepared {} registry-backed tools and {} native LangChain tools",
        len(registry_tools),
        len(native_tools),
    )
    return tools


def _nvidia_model(model_name: str):
    return ChatNVIDIA(
        model=model_name,
        nvidia_api_key=NVIDIA_API_KEY,
        base_url=NVIDIA_BASE_URL,
        temperature=float(LLM_TEMPERATURE or 0.7),
        max_completion_tokens=MAX_OUTPUT_TOKENS,
        usage_telemetry_enabled=False,
    )


def _resolve_primary_and_fallbacks():
    """Build LangChain chat models while retaining explicit non-NVIDIA overrides."""
    provider = (LLM_PROVIDER or "").strip().lower()

    if LLM_BASE_URL and LLM_API_KEY:
        from langchain_openai import ChatOpenAI

        return (
            ChatOpenAI(
                model=LLM_MODEL or "gpt-4o-mini",
                api_key=LLM_API_KEY,
                base_url=LLM_BASE_URL,
                temperature=float(LLM_TEMPERATURE or 0.7),
                max_tokens=MAX_OUTPUT_TOKENS,
            ),
            [],
        )

    if provider in {"openrouter", "groq"}:
        from langchain_openai import ChatOpenAI

        if provider == "openrouter":
            from src.configs.settings import OPENROUTER_API_KEY
            from src.configs.constants import OPENROUTER_MODEL

            api_key = OPENROUTER_API_KEY
            base_url = "https://openrouter.ai/api/v1"
            model_name = LLM_MODEL or OPENROUTER_MODEL
        else:
            from src.configs.settings import GROQ_API_KEY
            from src.configs.constants import GROQ_MODEL

            api_key = GROQ_API_KEY
            base_url = "https://api.groq.com/openai/v1"
            model_name = LLM_MODEL or GROQ_MODEL

        if api_key:
            return (
                ChatOpenAI(
                    model=model_name,
                    api_key=api_key,
                    base_url=base_url,
                    temperature=float(LLM_TEMPERATURE or 0.7),
                    max_tokens=MAX_OUTPUT_TOKENS,
                ),
                [],
            )

    if not NVIDIA_API_KEY:
        raise RuntimeError("NVIDIA_API_KEY is required for Simon's default model configuration.")

    models = [_nvidia_model(model_name) for model_name in NVIDIA_CASCADE_MODELS]
    if not models or models[0].model != DEFAULT_NVIDIA_MODEL:
        raise RuntimeError("NVIDIA model order must start with Step 5 Preview.")
    return models[0], models[1:]


@lru_cache(maxsize=8)
def get_agent(max_tool_iterations: int = DEFAULT_MAX_TOOL_ITERATIONS):
    """Create and cache Simon's customer-facing LangChain agent."""
    primary_model, fallback_models = _resolve_primary_and_fallbacks()
    middleware = [
        ModelCallLimitMiddleware(
            run_limit=max_tool_iterations + 1,
            exit_behavior="end",
        ),
        ToolCallLimitMiddleware(
            run_limit=max_tool_iterations,
            exit_behavior="end",
        ),
    ]
    if fallback_models:
        middleware.insert(0, ModelFallbackMiddleware(*fallback_models))

    return create_agent(
        model=primary_model,
        tools=_registered_tools(),
        middleware=middleware,
        context_schema=SimonAgentContext,
        name="simon_customer_agent",
    )


def _content_to_text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                text_value = item.get("text") or item.get("input_text") or item.get("output_text")
                if text_value is not None:
                    parts.append(str(text_value))
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts)
    return str(content)


def _to_langchain_messages(messages: list[dict[str, Any]]) -> list[Any]:
    """Convert the app's persisted OpenAI-style history to LangChain messages."""
    converted: list[Any] = []
    for item in messages:
        role = item.get("role", "user")
        content = _content_to_text(item.get("content"))

        if role == "system":
            converted.append(SystemMessage(content=content))
        elif role == "user":
            converted.append(HumanMessage(content=content))
        elif role == "assistant":
            raw_calls = item.get("tool_calls") or []
            tool_calls = []
            for raw_call in raw_calls:
                call = raw_call.model_dump() if hasattr(raw_call, "model_dump") else raw_call
                function = call.get("function", {})
                arguments = function.get("arguments", "{}")
                try:
                    parsed_arguments = json.loads(arguments) if isinstance(arguments, str) else arguments
                except (TypeError, json.JSONDecodeError):
                    parsed_arguments = {}
                tool_calls.append({
                    "name": function.get("name") or call.get("name"),
                    "args": parsed_arguments,
                    "id": call.get("id") or call.get("call_id"),
                    "type": "tool_call",
                })
            additional_kwargs = {}
            if item.get("reasoning_content"):
                additional_kwargs["reasoning_content"] = item["reasoning_content"]
                # ChatNVIDIA forwards provider reasoning only when it is marked
                # as an API field, rather than model-generated <think> text.
                additional_kwargs["_reasoning_api_fields"] = ["reasoning_content"]
            if raw_calls:
                # ChatNVIDIA serializes provider-compatible tool_calls from
                # additional_kwargs when replaying a previous tool-call turn.
                additional_kwargs["tool_calls"] = raw_calls
            converted.append(AIMessage(
                content=content,
                tool_calls=tool_calls,
                additional_kwargs=additional_kwargs,
            ))
        elif role == "tool" and item.get("tool_call_id"):
            converted.append(ToolMessage(
                content=content,
                tool_call_id=item["tool_call_id"],
            ))
    return converted


async def invoke_agent(
    messages: list[dict[str, Any]],
    *,
    customer_phone: str | None = None,
    channel: str = "unknown",
    actor_role: str = "customer",
    payment_authorized: bool = False,
    payment_amount: int | None = None,
    max_tool_iterations: int = DEFAULT_MAX_TOOL_ITERATIONS,
) -> dict[str, Any]:
    """Invoke the shared agent with trusted per-request identity and authorization context."""
    agent = get_agent(max_tool_iterations)
    return await agent.ainvoke(
        {"messages": _to_langchain_messages(messages)},
        context={
            "customer_phone": customer_phone,
            "channel": channel,
            "actor_role": actor_role,
            "payment_authorized": payment_authorized,
            "payment_amount": payment_amount,
        },
        config={"recursion_limit": max_tool_iterations * 4 + 8},
    )
