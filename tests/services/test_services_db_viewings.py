"""Tests for viewing scheduling database methods in src/services/db.py."""

import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from src.services.db import db


@pytest.mark.asyncio
async def test_create_viewing_when_no_client():
    with patch.object(db, "client", None):
        res = await db.create_scheduled_viewing(
            customer_phone="254700000000",
            customer_name="Alice",
            property_id="prop_123",
            viewing_date="2026-09-01 10:00:00",
        )
        assert res["status"] == "error"


@pytest.mark.asyncio
async def test_get_customer_viewings_without_client_raises():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            await db.get_customer_viewings("254700000000")



@pytest.mark.asyncio
async def test_get_customer_viewings_returns_empty_when_no_rows_match():
    mock_client = MagicMock()
    query = mock_client.table.return_value.select.return_value.eq.return_value
    query.order.return_value.execute.return_value.data = []

    with patch.object(db, "client", mock_client):
        result = await db.get_customer_viewings("254700000000")

    assert result == []


@pytest.mark.asyncio
async def test_get_customer_viewings_propagates_query_errors():
    mock_client = MagicMock()
    query = mock_client.table.return_value.select.return_value.eq.return_value
    query.order.return_value.execute.side_effect = RuntimeError("viewing query unavailable")

    with patch.object(db, "client", mock_client):
        with pytest.raises(RuntimeError, match="viewing query unavailable"):
            await db.get_customer_viewings("254700000000")
