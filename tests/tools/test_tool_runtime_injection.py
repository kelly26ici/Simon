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
from src.tools.properties.create_tool import create_property
from src.tools.schedule_meeting import get_my_scheduled_viewings

from unittest.mock import AsyncMock, patch

import pytest
from pydantic import PrivateAttr
from langchain.agents import create_agent
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from src.tools.runtime_context import SimonAgentContext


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


class FakeToolCallingModel(BaseChatModel):
    """Small deterministic model that requests one tool, then returns a final answer."""

    tool_name: str
    _call_count: int = PrivateAttr(default=0)

    @property
    def _llm_type(self) -> str:
        return "fake-tool-calling"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self._call_count += 1
        if self._call_count == 1:
            message = AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": self.tool_name,
                        "args": {},
                        "id": "tool-call-1",
                        "type": "tool_call",
                    }
                ],
            )
        else:
            message = AIMessage(content="Tool completed.")
        return ChatResult(generations=[ChatGeneration(message=message)])


@pytest.mark.asyncio
async def test_create_agent_injects_trusted_runtime_for_customer_preferences():
    with patch(
        "src.tools.memory.tools.db.get_customer_profile",
        new=AsyncMock(return_value={"preferred_name": "Amina"}),
    ) as get_profile:
        agent = create_agent(
            model=FakeToolCallingModel(tool_name="get_customer_preferences"),
            tools=[get_customer_preferences],
            context_schema=SimonAgentContext,
        )
        result = await agent.ainvoke(
            {"messages": [HumanMessage(content="Retrieve my saved preferences.")]},
            context={
                "customer_phone": "254700000000",
                "channel": "whatsapp",
                "actor_role": "customer",
                "payment_authorized": False,
                "payment_amount": None,
            },
        )

    get_profile.assert_awaited_once_with("254700000000")
    assert result["messages"][-1].content == "Tool completed."


@pytest.mark.asyncio
async def test_create_agent_injects_trusted_runtime_for_payment_history():
    with patch(
        "src.tools.memory.tools.db.check_payment_history",
        new=AsyncMock(return_value=True),
    ) as check_history:
        agent = create_agent(
            model=FakeToolCallingModel(tool_name="check_payment_history"),
            tools=[check_payment_history],
            context_schema=SimonAgentContext,
        )
        result = await agent.ainvoke(
            {"messages": [HumanMessage(content="Check my payment history.")]},
            context={
                "customer_phone": "254700000000",
                "channel": "whatsapp",
                "actor_role": "customer",
                "payment_authorized": False,
                "payment_amount": None,
            },
        )

    check_history.assert_awaited_once_with("254700000000")
    assert result["messages"][-1].content == "Tool completed."
