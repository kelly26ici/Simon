"""Tests for viewing scheduling database methods in src/services/db.py."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest

from src.services.db import db


@pytest.mark.asyncio
async def test_create_viewing_without_client_raises():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            await db.create_scheduled_viewing(
                customer_phone="254700000000",
                customer_name="Alice",
                property_id="prop_123",
                viewing_date="2026-09-01 10:00:00",
            )


@pytest.mark.asyncio
async def test_create_viewing_returns_persisted_row():
    booking = {
        "id": "viewing-123",
        "property_id": "prop_123",
        "customer_phone": "254700000000",
        "status": "confirmed",
    }
    client = MagicMock()
    client.table.return_value.insert.return_value.select.return_value.execute.return_value = (
        SimpleNamespace(data=[booking])
    )

    with patch.object(db, "client", client):
        result = await db.create_scheduled_viewing(
            customer_phone="254700000000",
            customer_name="Alice",
            property_id="prop_123",
            viewing_date="2026-09-01 10:00:00",
        )

    assert result == booking
    client.table.assert_called_once_with("scheduled_viewings")
    client.table.return_value.insert.assert_called_once()
    client.table.return_value.insert.return_value.select.assert_called_once_with("*")


@pytest.mark.asyncio
async def test_create_viewing_raises_when_database_returns_no_row():
    client = MagicMock()
    client.table.return_value.insert.return_value.select.return_value.execute.return_value = (
        SimpleNamespace(data=[])
    )

    with patch.object(db, "client", client):
        with pytest.raises(RuntimeError, match="no persisted booking ID"):
            await db.create_scheduled_viewing(
                customer_phone="254700000000",
                customer_name="Alice",
                property_id="prop_123",
                viewing_date="2026-09-01 10:00:00",
            )


@pytest.mark.asyncio
async def test_create_viewing_propagates_database_errors():
    client = MagicMock()
    client.table.return_value.insert.return_value.select.return_value.execute.side_effect = (
        RuntimeError("viewing insert unavailable")
    )

    with patch.object(db, "client", client):
        with pytest.raises(RuntimeError, match="viewing insert unavailable"):
            await db.create_scheduled_viewing(
                customer_phone="254700000000",
                customer_name="Alice",
                property_id="prop_123",
                viewing_date="2026-09-01 10:00:00",
            )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("customer_phone", "viewing_date", "duration_minutes"),
    [
        ("", "2026-09-01 10:00:00", 30),
        ("254700000000", "", 30),
        ("254700000000", "2026-09-01 10:00:00", 10),
        ("254700000000", "2026-09-01 10:00:00", 181),
    ],
)
async def test_create_viewing_rejects_invalid_input(customer_phone, viewing_date, duration_minutes):
    with patch.object(db, "client", MagicMock()):
        with pytest.raises(ValueError):
            await db.create_scheduled_viewing(
                customer_phone=customer_phone,
                customer_name="Alice",
                property_id="prop_123",
                viewing_date=viewing_date,
                duration_minutes=duration_minutes,
            )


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


@pytest.mark.asyncio
async def test_cancel_viewing_without_client_raises():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            await db.cancel_scheduled_viewing("viewing-123", "254700000000")


@pytest.mark.asyncio
async def test_cancel_viewing_updates_only_matching_customer_booking():
    client = MagicMock()
    client.table.return_value.update.return_value.eq.return_value.eq.return_value.neq.return_value.select.return_value.execute.return_value = (
        SimpleNamespace(data=[{"id": "viewing-123"}])
    )

    with patch.object(db, "client", client):
        result = await db.cancel_scheduled_viewing("viewing-123", "254700000000")

    assert result is True
    client.table.assert_called_once_with("scheduled_viewings")
    assert (
        call.table("scheduled_viewings")
        .update({"status": "cancelled"})
        .eq("id", "viewing-123")
        .eq("customer_phone", "254700000000")
        .neq("status", "cancelled")
        .select("id")
        in client.mock_calls
    )


@pytest.mark.asyncio
async def test_cancel_viewing_is_idempotent_when_already_cancelled():
    client = MagicMock()
    update_query = (
        client.table.return_value.update.return_value
        .eq.return_value.eq.return_value.neq.return_value.select.return_value
    )
    update_query.execute.return_value = SimpleNamespace(data=[])
    client.table.return_value.select.return_value.eq.return_value.eq.return_value.maybe_single.return_value.execute.return_value = (
        SimpleNamespace(data={"id": "viewing-123", "status": "cancelled"})
    )

    with patch.object(db, "client", client):
        result = await db.cancel_scheduled_viewing("viewing-123", "254700000000")

    assert result is True


@pytest.mark.asyncio
async def test_cancel_viewing_returns_false_for_missing_or_wrong_owner_booking():
    client = MagicMock()
    client.table.return_value.update.return_value.eq.return_value.eq.return_value.neq.return_value.select.return_value.execute.return_value = (
        SimpleNamespace(data=[])
    )
    client.table.return_value.select.return_value.eq.return_value.eq.return_value.maybe_single.return_value.execute.return_value = (
        SimpleNamespace(data=None)
    )

    with patch.object(db, "client", client):
        result = await db.cancel_scheduled_viewing("viewing-123", "254700000000")

    assert result is False


@pytest.mark.asyncio
async def test_cancel_viewing_propagates_database_errors():
    client = MagicMock()
    client.table.return_value.update.return_value.eq.return_value.eq.return_value.neq.return_value.select.return_value.execute.side_effect = (
        RuntimeError("viewing cancellation unavailable")
    )

    with patch.object(db, "client", client):
        with pytest.raises(RuntimeError, match="viewing cancellation unavailable"):
            await db.cancel_scheduled_viewing("viewing-123", "254700000000")
