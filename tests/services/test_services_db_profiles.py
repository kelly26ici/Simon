"""Tests for customer profile database methods in src/services/db.py."""

import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from src.services.db import db


@pytest.mark.asyncio
async def test_get_customer_profile_without_client_raises():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            await db.get_customer_profile("254700000000")


@pytest.mark.asyncio
async def test_upsert_customer_profile_without_client_raises():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            await db.upsert_customer_profile("254700000000", {"preferred_name": "Alice"})


@pytest.mark.asyncio
async def test_get_customer_profile_success():
    mock_table = MagicMock()
    mock_select = MagicMock()
    mock_eq = MagicMock()
    mock_res = MagicMock()
    mock_res.data = [{"whatsapp_id": "254700000000", "preferred_name": "Bob"}]

    mock_eq.execute.return_value = mock_res
    mock_select.eq.return_value = mock_eq
    mock_table.select.return_value = mock_select

    mock_client = MagicMock()
    mock_client.table.return_value = mock_table

    with patch.object(db, "client", mock_client):
        res = await db.get_customer_profile("254700000000")
        assert res == {"whatsapp_id": "254700000000", "preferred_name": "Bob"}



@pytest.mark.asyncio
async def test_get_customer_profile_returns_none_when_no_row_exists():
    mock_client = MagicMock()
    mock_client.table.return_value.select.return_value.eq.return_value.execute.return_value.data = []

    with patch.object(db, "client", mock_client):
        result = await db.get_customer_profile("254700000000")

    assert result is None


@pytest.mark.asyncio
async def test_get_customer_profile_propagates_query_errors():
    mock_client = MagicMock()
    mock_client.table.return_value.select.return_value.eq.return_value.execute.side_effect = (
        RuntimeError("profile query unavailable")
    )

    with patch.object(db, "client", mock_client):
        with pytest.raises(RuntimeError, match="profile query unavailable"):
            await db.get_customer_profile("254700000000")



@pytest.mark.asyncio
async def test_upsert_customer_profile_returns_persisted_row():
    expected = {"whatsapp_id": "254700000000", "preferred_name": "Alice"}
    client = MagicMock()
    client.table.return_value.upsert.return_value.select.return_value.execute.return_value.data = [
        expected
    ]

    with patch.object(db, "client", client):
        result = await db.upsert_customer_profile(
            "254700000000",
            {"preferred_name": "Alice"},
        )

    assert result == expected
    client.table.return_value.upsert.assert_called_once_with(
        {"whatsapp_id": "254700000000", "preferred_name": "Alice"}
    )
    client.table.return_value.upsert.return_value.select.assert_called_once_with("*")


@pytest.mark.asyncio
async def test_upsert_customer_profile_merges_dynamic_facts_into_existing_metadata():
    existing = {"whatsapp_id": "254700000000", "metadata": {"bedrooms": 3, "area": "Kilimani"}}
    expected = {
        "whatsapp_id": "254700000000",
        "metadata": {"bedrooms": 3, "area": "Kilimani", "budget": "20M"},
    }
    client = MagicMock()
    client.table.return_value.upsert.return_value.select.return_value.execute.return_value.data = [
        expected
    ]
    with (
        patch.object(db, "client", client),
        patch.object(db, "get_customer_profile", new=AsyncMock(return_value=existing)) as get_profile,
    ):
        result = await db.upsert_customer_profile("254700000000", {"budget": "20M"})

    assert result == expected
    get_profile.assert_awaited_once_with("254700000000")
    client.table.return_value.upsert.assert_called_once_with(expected)


@pytest.mark.asyncio
async def test_upsert_customer_profile_propagates_query_errors():
    with (
        patch.object(db, "client", MagicMock()),
        patch.object(
            db,
            "_run_sync",
            new=AsyncMock(side_effect=RuntimeError("profile write unavailable")),
        ),
    ):
        with pytest.raises(RuntimeError, match="profile write unavailable"):
            await db.upsert_customer_profile("254700000000", {"preferred_name": "Alice"})


@pytest.mark.asyncio
async def test_upsert_customer_profile_rejects_empty_updates():
    with patch.object(db, "client", MagicMock()):
        with pytest.raises(ValueError, match="at least one field"):
            await db.upsert_customer_profile("254700000000", {})



@pytest.mark.asyncio
async def test_upsert_customer_profile_raises_when_no_row_is_returned():
    client = MagicMock()
    client.table.return_value.upsert.return_value.select.return_value.execute.return_value.data = []
    with patch.object(db, "client", client):
        with pytest.raises(RuntimeError, match="profile upsert returned no row"):
            await db.upsert_customer_profile("254700000000", {"preferred_name": "Alice"})
