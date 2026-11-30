"""Tests for the LangChain-backed ask_llm compatibility wrapper."""

from unittest.mock import AsyncMock, patch

import pytest
from langchain_core.messages import AIMessage

from src.services.llm import ask_llm


@pytest.mark.asyncio
async def test_ask_llm_returns_text_response():
    agent_result = {
        "messages": [
            AIMessage(content="I found 3 great houses in Karen."),
        ],
    }

    with patch(
        "src.services.agent.invoke_agent",
        new_callable=AsyncMock,
        return_value=agent_result,
    ) as invoke:
        result = await ask_llm(
            history=[{"role": "user", "content": "Find houses in Karen"}],
            customer_context="Customer: Alice",
            customer_phone="254700000000",
            channel="whatsapp",
        )

    assert result.output_text == "I found 3 great houses in Karen."
    assert invoke.await_args.kwargs["customer_phone"] == "254700000000"
    assert invoke.await_args.kwargs["channel"] == "whatsapp"
    assert invoke.await_args.args[0][0]["role"] == "system"
