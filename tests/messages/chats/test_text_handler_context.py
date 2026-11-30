"""Tests for _build_customer_context_string in src/messages/chats/text_handler.py."""

import pytest
from unittest.mock import AsyncMock, patch
from src.messages.chats.text_handler import _build_customer_context_string


@pytest.mark.asyncio
async def test_build_context_with_empty_profile():
    with patch("src.messages.chats.text_handler.db.get_customer_profile", new=AsyncMock(return_value=None)), \
         patch("src.messages.chats.text_handler.db.get_customer_viewings", new=AsyncMock(return_value=[])):
        ctx = await _build_customer_context_string("254700000000")
        assert "Customer identity is resolved server-side" in ctx
        assert "254700000000" not in ctx


@pytest.mark.asyncio
async def test_build_context_with_populated_profile():
    fake_profile = {
        "preferred_name": "Alice",
        "budget_range": "10M - 15M KES",
        "preferred_area": "Kilimani",
        "metadata": {"bedrooms": 3}
    }
    with patch("src.messages.chats.text_handler.db.get_customer_profile", new=AsyncMock(return_value=fake_profile)), \
         patch("src.messages.chats.text_handler.db.get_customer_viewings", new=AsyncMock(return_value=[])):
        ctx = await _build_customer_context_string("254700000000")
        assert "Customer Name: Alice" in ctx
        assert "Known Budget: 10M - 15M KES" in ctx
        assert "Preferred Neighborhood: Kilimani" in ctx



@pytest.mark.asyncio
async def test_build_context_still_includes_viewings_when_profile_lookup_fails():
    bookings = [
        {
            "id": "12345678-1234-1234-1234-123456789012",
            "viewing_date": "2026-12-02 10:00",
            "status": "confirmed",
        }
    ]
    with (
        patch(
            "src.messages.chats.text_handler.db.get_customer_profile",
            new=AsyncMock(side_effect=RuntimeError("profile database unavailable")),
        ),
        patch(
            "src.messages.chats.text_handler.db.get_customer_viewings",
            new=AsyncMock(return_value=bookings),
        ) as get_viewings,
    ):
        context = await _build_customer_context_string("254700000000")

    assert "Upcoming Viewings:" in context
    assert "2026-12-02 10:00" in context
    get_viewings.assert_awaited_once_with("254700000000", status="confirmed")


@pytest.mark.asyncio
async def test_build_context_still_includes_profile_when_viewing_lookup_fails():
    profile = {
        "preferred_name": "Alice",
        "budget_range": "KES 10M - 15M",
        "preferred_area": "Kilimani",
        "metadata": {},
    }
    with (
        patch(
            "src.messages.chats.text_handler.db.get_customer_profile",
            new=AsyncMock(return_value=profile),
        ),
        patch(
            "src.messages.chats.text_handler.db.get_customer_viewings",
            new=AsyncMock(side_effect=RuntimeError("viewing database unavailable")),
        ),
    ):
        context = await _build_customer_context_string("254700000000")

    assert "Customer Name: Alice" in context
    assert "Known Budget: KES 10M - 15M" in context
