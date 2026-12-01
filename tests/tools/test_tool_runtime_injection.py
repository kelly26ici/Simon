"""Regression tests for LangChain ToolRuntime injection metadata.

LangChain's StructuredTool must detect the runtime parameter from each wrapped
function signature. If it does not, ToolNode invokes the coroutine without the
trusted runtime context and customer-scoped tools fail at runtime.
"""

from src.tools.memory.tools import (
    check_payment_history,
    get_customer_preferences,
    save_customer_fact,
    search_past_conversations,
)
from src.tools.properties.tools import create_property
from src.tools.schedule_meeting import get_my_scheduled_viewings


def test_native_runtime_tools_register_injected_runtime_and_hide_it_from_models():
    runtime_tools = (
        save_customer_fact,
        get_customer_preferences,
        check_payment_history,
        search_past_conversations,
        get_my_scheduled_viewings,
        create_property,
    )

    for runtime_tool in runtime_tools:
        assert "runtime" in runtime_tool._injected_args_keys, runtime_tool.name
        assert "runtime" not in runtime_tool.tool_call_schema.model_fields, runtime_tool.name
        assert "customer_phone" not in runtime_tool.tool_call_schema.model_fields, runtime_tool.name
        assert "phone_number" not in runtime_tool.tool_call_schema.model_fields, runtime_tool.name


def test_registry_adapter_detects_runtime_injection():
    from src.services.agent import _registered_tools
    from src.tools.registry import registry

    registry_names = set(registry.get_registered_tool_names())
    registry_adapters = [
        registered_tool
        for registered_tool in _registered_tools()
        if registered_tool.name in registry_names
    ]

    assert registry_adapters
    for registry_tool in registry_adapters:
        assert "runtime" in registry_tool._injected_args_keys, registry_tool.name
