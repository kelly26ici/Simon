"""Tests for customer payment and historical conversation read handlers."""

from unittest.mock import AsyncMock, patch

import pytest

from src.tools.memory.tools import _check_payment_history, _search_past_conversations


@pytest.mark.asyncio
async def test_check_payment_history_returns_payment_status():
    with patch(
        "src.tools.memory.tools.db.check_payment_history",
        new=AsyncMock(return_value=True),
    ) as check_payment:
        result = await _check_payment_history("254701454854")

    assert result == {"has_paid": True}
    check_payment.assert_awaited_once_with("254701454854")


@pytest.mark.asyncio
async def test_check_payment_history_returns_false_when_no_successful_payment_exists():
    with patch(
        "src.tools.memory.tools.db.check_payment_history",
        new=AsyncMock(return_value=False),
    ):
        assert await _check_payment_history("254701454854") == {"has_paid": False}


@pytest.mark.asyncio
async def test_check_payment_history_propagates_database_errors():
    with patch(
        "src.tools.memory.tools.db.check_payment_history",
        new=AsyncMock(side_effect=RuntimeError("payment history unavailable")),
    ):
        with pytest.raises(RuntimeError, match="payment history unavailable"):
            await _check_payment_history("254701454854")


@pytest.mark.asyncio
async def test_search_past_conversations_returns_empty_status_when_no_messages():
    with patch(
        "src.tools.memory.tools.db.get_messages",
        new=AsyncMock(return_value=[]),
    ) as get_messages:
        result = await _search_past_conversations("254701454854", limit=10, offset=5)

    assert result["status"] == "empty"
    assert get_messages.await_args.args == ("254701454854",)
    assert get_messages.await_args.kwargs == {"limit": 10, "offset": 5}


@pytest.mark.asyncio
async def test_search_past_conversations_formats_structured_and_text_content():
    messages = [
        {
            "created_at": "2026-11-30T10:00:00Z",
            "role": "user",
            "content": {"content": [{"type": "input_text", "text": "Looking for a villa"}]},
        },
        {
            "created_at": "2026-11-30T10:01:00Z",
            "role": "assistant",
            "content": "I found two options.",
        },
    ]
    with patch(
        "src.tools.memory.tools.db.get_messages",
        new=AsyncMock(return_value=messages),
    ):
        result = await _search_past_conversations("254701454854")

    assert result["status"] == "success"
    assert "[2026-11-30T10:00:00Z] user: Looking for a villa" in result["history"]
    assert "[2026-11-30T10:01:00Z] assistant: I found two options." in result["history"]


@pytest.mark.asyncio
async def test_search_past_conversations_propagates_history_read_errors():
    with patch(
        "src.tools.memory.tools.db.get_messages",
        new=AsyncMock(side_effect=RuntimeError("history unavailable")),
    ):
        with pytest.raises(RuntimeError, match="history unavailable"):
            await _search_past_conversations("254701454854")
