"""Tests for owner notification behavior."""

from unittest.mock import AsyncMock, patch

import pytest

from src.tools.memory.schemas import NotifyOwnerSchema
from src.tools.memory.tools import notify_owner


@pytest.mark.asyncio
async def test_notify_owner_still_sends_when_optional_summary_read_fails():
    payload = NotifyOwnerSchema(
        phone_number="254700000000",
        message="Customer requested a viewing tomorrow.",
    )
    with (
        patch(
            "src.tools.memory.tools.db.get_conversation_summary",
            new=AsyncMock(side_effect=RuntimeError("summary store unavailable")),
        ),
        patch(
            "src.services.telegram.send_telegram_message",
            new=AsyncMock(return_value=True),
        ) as send_message,
    ):
        result = await notify_owner(payload)

    assert result["status"] == "success"
    send_message.assert_awaited_once()
    assert "Customer requested a viewing tomorrow." in send_message.await_args.args[0]
    assert "Conversation Summary:" not in send_message.await_args.args[0]
