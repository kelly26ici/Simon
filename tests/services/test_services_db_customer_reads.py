"""Tests for strict customer history and payment-history database reads."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.services.db import db


@pytest.mark.asyncio
async def test_get_messages_without_client_raises():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            await db.get_messages("254700000000")


@pytest.mark.asyncio
async def test_get_messages_returns_empty_for_no_matching_rows():
    with (
        patch.object(db, "client", MagicMock()),
        patch.object(db, "_run_sync", new=AsyncMock(return_value=[])),
    ):
        assert await db.get_messages("254700000000") == []


@pytest.mark.asyncio
async def test_get_messages_propagates_query_errors():
    with (
        patch.object(db, "client", MagicMock()),
        patch.object(
            db,
            "_run_sync",
            new=AsyncMock(side_effect=RuntimeError("conversation history unavailable")),
        ),
    ):
        with pytest.raises(RuntimeError, match="conversation history unavailable"):
            await db.get_messages("254700000000")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("limit", "offset"),
    [(0, 0), (101, 0), (20, -1)],
)
async def test_get_messages_rejects_invalid_pagination(limit, offset):
    with patch.object(db, "client", MagicMock()):
        with pytest.raises(ValueError):
            await db.get_messages("254700000000", limit=limit, offset=offset)


@pytest.mark.asyncio
async def test_check_payment_history_without_client_raises():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            await db.check_payment_history("254700000000")


@pytest.mark.asyncio
async def test_check_payment_history_returns_false_for_no_successful_transactions():
    mock_client = MagicMock()
    mock_client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = []

    with patch.object(db, "client", mock_client):
        assert await db.check_payment_history("254700000000") is False


@pytest.mark.asyncio
async def test_check_payment_history_returns_true_for_a_successful_transaction():
    mock_client = MagicMock()
    mock_client.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = [
        {"checkout_request_id": "checkout-123"}
    ]

    with patch.object(db, "client", mock_client):
        assert await db.check_payment_history("254700000000") is True


@pytest.mark.asyncio
async def test_check_payment_history_propagates_query_errors():
    with (
        patch.object(db, "client", MagicMock()),
        patch.object(
            db,
            "_run_sync",
            new=AsyncMock(side_effect=RuntimeError("payment history unavailable")),
        ),
    ):
        with pytest.raises(RuntimeError, match="payment history unavailable"):
            await db.check_payment_history("254700000000")
