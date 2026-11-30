from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Type

from loguru import logger
from pydantic import BaseModel, ValidationError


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


@dataclass(slots=True)
class Tool:
    """Represents a single LLM tool."""
    name: str
    schema: Type[BaseModel]
    handler: Callable[[BaseModel], Awaitable[Any]]
    declaration: dict[str, Any]


class ToolRegistry:
    """Registers, validates and executes LLM tools for the Responses API."""

    def __init__(self):
        self._tools: dict[str, Tool] = {}

    def register(self, name: str, schema: Type[BaseModel], *, strict: bool = False):
        """Decorator used to register a tool."""
        def decorator(func: Callable[[BaseModel], Awaitable[Any]]):
            if name in self._tools:
                logger.warning("Attempted to register duplicate tool '{}'.", name)
                raise ValueError(f"Tool '{name}' is already registered.")

            params_schema = schema.model_json_schema()
            if strict:
                params_schema["additionalProperties"] = False

            declaration = {
                "type": "function",
                "name": name,
                "description": (func.__doc__ or "").strip(),
                "parameters": params_schema,
            }
            if strict:
                declaration["strict"] = True

            self._tools[name] = Tool(name=name, schema=schema, handler=func, declaration=declaration)
            logger.success("Registered tool '{}'.", name)
            return func
        return decorator

    def get_llm_declarations(self) -> list[dict[str, Any]]:
        """Returns tool definitions in Responses API format."""
        return [tool.declaration for tool in self._tools.values()]

    def get_registered_tool_names(self) -> list[str]:
        """Returns the list of registered tool names."""
        return list(self._tools.keys())

    def get_registered_tools(self) -> list[Tool]:
        """Returns a snapshot of registered tool entries for integration adapters."""
        return list(self._tools.values())

    def get(self, name: str) -> Tool:
        """Returns a registered tool."""
        tool = self._tools.get(name)
        if tool is None:
            logger.warning("Unknown tool requested: '{}'.", name)
            raise KeyError(f"Tool '{name}' is not registered.")
        return tool

    async def execute(self, call_id: str, tool_name: str, raw_arguments: str) -> dict[str, Any]:
        """Validate arguments, execute a handler and normalize its output."""
        tool = self.get(tool_name)

        try:
            args_dict = json.loads(raw_arguments)
            validated_args = tool.schema.model_validate(args_dict)
        except (json.JSONDecodeError, ValidationError) as e:
            logger.warning("Bad arguments for tool '{}': {}", tool_name, _sanitize(str(e)))
            return self._output(call_id, {"error": f"Invalid arguments supplied to '{tool_name}'."})

        logger.debug("Executing tool '{}' with arguments {}", tool_name, validated_args.model_dump())

        try:
            result = await tool.handler(validated_args)
        except Exception as exc:
            logger.exception("Handler for tool '{}' raised an unexpected error.", tool_name)
            error_cls = type(exc).__name__
            detail = _sanitize(str(exc).strip() or repr(exc))
            cause = self._classify_error(exc)
            return self._output(call_id, {
                "error": f"Tool '{tool_name}' failed: {cause}",
                "error_type": error_cls,
                "detail": detail,
                "retry_useful": cause != "database_unreachable",
            })

        logger.success("Tool '{}' executed successfully.", tool_name)
        return self._output(call_id, result)

    @staticmethod
    def _classify_error(exc: Exception) -> str:
        """Map exceptions to short, agent-actionable cause labels."""
        name = type(exc).__name__
        msg = str(exc)

        if "PGRST205" in msg or "schema cache" in msg:
            return "database_table_missing"
        if name == "APIError" and "PGRST" in msg:
            return "database_query_rejected"
        if name in {"ConnectError", "ConnectTimeout", "ReadTimeout", "TimeoutError"}:
            return "database_unreachable"
        if "Name or service not known" in msg or "gaierror" in msg.lower():
            return "database_unreachable"
        return "unexpected_error"

    @staticmethod
    def _output(call_id: str, result: Any) -> dict[str, Any]:
        if isinstance(result, str):
            output = result
        elif isinstance(result, BaseModel):
            output = result.model_dump_json()
        else:
            output = json.dumps(result)

        return {
            "type": "function_call_output",
            "call_id": call_id,
            "output": output,
        }


registry = ToolRegistry()
