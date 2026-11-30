"""LangChain-backed LLM service for Simon."""

from __future__ import annotations

import os
import re
from types import SimpleNamespace
from typing import Any, Optional, Tuple

from openai import (
    APIConnectionError,
    APIError,
    APIStatusError,
    AuthenticationError,
    PermissionDeniedError,
    RateLimitError,
)
from loguru import logger

from src.configs.constants import (
    DEFAULT_NVIDIA_MODEL,
    GROQ_MODEL,
    NVIDIA_CASCADE_MODELS,
    OPENROUTER_MODEL,
)
from src.configs.prompts import system_prompt
from src.configs.settings import (
    GROQ_API_KEY,
    LLM_API_KEY,
    LLM_BASE_URL,
    LLM_MODEL,
    LLM_PROVIDER,
    LLM_TEMPERATURE,
    NVIDIA_API_KEY,
    OPENROUTER_API_KEY,
)


class LLMRateLimitError(Exception):
    """Raised when all configured model attempts are rate limited."""


class LLMServiceUnavailableError(Exception):
    """Raised when all configured model attempts are unavailable."""


class LLMAuthenticationError(Exception):
    """Raised when model authentication or permissions fail."""


class LLMError(Exception):
    """Generic model or agent execution error."""


_SECRET_PATTERNS = [
    ("api_key", r"(?i)(api[_-]?key|apikey)\s*[:=]\s*['\"]?([A-Za-z0-9_\-]{20,})['\"]?"),
    ("token", r"(?i)(token|access_token)\s*[:=]\s*['\"]?([A-Za-z0-9_\-\.]{20,})['\"]?"),
    ("password", r"(?i)(password|passkey|pass)\s*[:=]\s*['\"]?([^\s'\"]{8,})['\"]?"),
    ("secret", r"(?i)(secret)\s*[:=]\s*['\"]?([A-Za-z0-9_\-]{20,})['\"]?"),
]


def _sanitize(text: str) -> str:
    sanitized = text
    for _name, pattern in _SECRET_PATTERNS:
        sanitized = re.sub(pattern, r"\1: [REDACTED]", sanitized)
    return sanitized


def resolve_llm_config() -> Tuple[str, str, str, str]:
    """Resolve configured provider credentials, keeping NVIDIA as the default."""
    if LLM_BASE_URL and LLM_API_KEY:
        return "custom", LLM_BASE_URL, LLM_API_KEY, LLM_MODEL or "gpt-4o-mini"

    provider = (LLM_PROVIDER or "").lower().strip()
    if provider == "nvidia" and NVIDIA_API_KEY:
        return "nvidia", "https://integrate.api.nvidia.com/v1", NVIDIA_API_KEY, DEFAULT_NVIDIA_MODEL
    if provider == "openrouter" and OPENROUTER_API_KEY:
        return "openrouter", "https://openrouter.ai/api/v1", OPENROUTER_API_KEY, LLM_MODEL or OPENROUTER_MODEL
    if provider == "groq" and GROQ_API_KEY:
        return "groq", "https://api.groq.com/openai/v1", GROQ_API_KEY, LLM_MODEL or GROQ_MODEL

    # NVIDIA has priority when multiple provider keys are present.
    if NVIDIA_API_KEY:
        return "nvidia", "https://integrate.api.nvidia.com/v1", NVIDIA_API_KEY, DEFAULT_NVIDIA_MODEL
    if OPENROUTER_API_KEY:
        return "openrouter", "https://openrouter.ai/api/v1", OPENROUTER_API_KEY, LLM_MODEL or OPENROUTER_MODEL
    if GROQ_API_KEY:
        return "groq", "https://api.groq.com/openai/v1", GROQ_API_KEY, LLM_MODEL or GROQ_MODEL

    return "nvidia", "https://integrate.api.nvidia.com/v1", "", DEFAULT_NVIDIA_MODEL


_active_provider, _active_base_url, _active_key, _active_model = resolve_llm_config()
MODEL_NAME = _active_model


def _build_openai_messages(
    history: list[dict],
    customer_context: Optional[str] = None,
) -> list[dict]:
    """Build standard chat messages from persisted conversation history."""
    sys_content = system_prompt
    if customer_context:
        sys_content += f"\n\n--- CURRENT CONVERSATION CONTEXT ---\n{customer_context}"

    messages: list[dict[str, Any]] = [{"role": "system", "content": sys_content}]
    for item in history:
        if not isinstance(item, dict):
            continue

        role = item.get("role", "user")
        content = item.get("content", "")
        if isinstance(content, list):
            text_parts = []
            for part in content:
                if isinstance(part, dict):
                    if "text" in part:
                        text_parts.append(str(part["text"]))
                    elif "input_text" in part:
                        text_parts.append(str(part["input_text"]))
                    elif "output_text" in part:
                        text_parts.append(str(part["output_text"]))
                elif isinstance(part, str):
                    text_parts.append(part)
            content_str = "\n".join(text_parts) if text_parts else str(content)
        else:
            content_str = str(content) if content is not None else ""

        message: dict[str, Any] = {"role": role, "content": content_str}
        if role == "assistant" and "tool_calls" in item and not content_str:
            message["content"] = None
        for key in ("tool_calls", "tool_call_id", "reasoning_content", "name"):
            if key in item:
                raw_value = item[key]
                if key == "tool_calls":
                    raw_value = [
                        call.model_dump() if hasattr(call, "model_dump") else call
                        for call in raw_value
                    ]
                message[key] = raw_value
        messages.append(message)

    return messages


def _format_tools(tools: list[dict]) -> list[dict]:
    """Retained for compatibility with callers that still format OpenAI tool declarations."""
    formatted = []
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        if "function" in tool and isinstance(tool["function"], dict):
            formatted.append(tool)
        elif tool.get("type") == "function" and "name" in tool:
            function = {
                "name": tool["name"],
                "description": tool.get("description", ""),
                "parameters": tool.get("parameters", {}),
            }
            if "strict" in tool:
                function["strict"] = tool["strict"]
            formatted.append({"type": "function", "function": function})
        else:
            formatted.append(tool)
    return formatted


def _clean_output_text(raw_text: str | None, msg: Any = None) -> str:
    """Strip reasoning tags so only customer-facing text is returned."""
    text = raw_text or ""
    if text:
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    return text


def _response_status(exc: Exception) -> int | None:
    status = getattr(exc, "status_code", None)
    if status is None:
        response = getattr(exc, "response", None)
        status = getattr(response, "status_code", None)
    try:
        return int(status) if status is not None else None
    except (TypeError, ValueError):
        return None


def _classify_openai_exception(exc: Exception) -> Exception:
    """Map provider and LangChain exceptions into the service's stable error types."""
    sanitized = _sanitize(str(exc))
    status = _response_status(exc)
    message = sanitized.lower()

    if isinstance(exc, RateLimitError) or status == 429 or "rate limit" in message or "too many requests" in message:
        return LLMRateLimitError(f"LLM API rate limited: {sanitized}")
    if isinstance(exc, (AuthenticationError, PermissionDeniedError)) or status in (401, 403):
        return LLMAuthenticationError(f"LLM API authentication/permission error: {sanitized}")
    if status is not None and status >= 500:
        return LLMServiceUnavailableError(f"LLM API server error {status}: {sanitized}")
    if isinstance(exc, (APIConnectionError, ConnectionError, TimeoutError, OSError)):
        return LLMServiceUnavailableError(f"LLM API connection error: {sanitized}")
    if isinstance(exc, APIStatusError):
        return LLMError(f"LLM API status error {status}: {sanitized}")
    if isinstance(exc, APIError):
        return LLMError(f"LLM API error: {sanitized}")
    return LLMError(f"Agent execution failed: {sanitized}")


def _message_text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                value = block.get("text") or block.get("output_text")
                if value is not None:
                    parts.append(str(value))
            elif isinstance(block, str):
                parts.append(block)
        return "\n".join(parts)
    return str(content)


async def ask_llm(
    history: list[dict],
    customer_context: Optional[str] = None,
    max_tool_iterations: int = int(os.getenv("LLM_MAX_TOOL_ITERATIONS", "10")),
    *,
    customer_phone: str | None = None,
    channel: str = "unknown",
    actor_role: str = "customer",
    payment_authorized: bool = False,
    payment_amount: int | None = None,
):
    """Run the shared LangChain agent and return the legacy output_text shape."""
    from src.services.agent import invoke_agent

    messages = _build_openai_messages(history, customer_context=customer_context)
    try:
        result = await invoke_agent(
            messages,
            customer_phone=customer_phone,
            channel=channel,
            actor_role=actor_role,
            payment_authorized=payment_authorized,
            payment_amount=payment_amount,
            max_tool_iterations=max_tool_iterations,
        )
    except Exception as exc:
        mapped = _classify_openai_exception(exc)
        logger.error("LangChain agent failed: {}", _sanitize(str(exc)))
        raise mapped from exc

    final_message = next(
        (
            message
            for message in reversed(result.get("messages", []))
            if getattr(message, "type", None) == "ai"
        ),
        None,
    )
    reply_text = _clean_output_text(_message_text(getattr(final_message, "content", None)))
    if not reply_text:
        raise LLMError("LangChain agent completed without a customer-facing response.")

    return SimpleNamespace(output_text=reply_text, messages=result.get("messages", []))


# Backwards-compatible alias
ask_gpt = ask_llm
