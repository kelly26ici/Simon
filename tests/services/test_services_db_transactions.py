"""Tests for strict M-Pesa transaction database persistence."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.services.db import db


async def execute_sync(callback, *args):
    return callback(*args)


@pytest.mark.asyncio
async def test_save_mpesa_transaction_without_client_raises():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            await db.save_mpesa_transaction(
                "ws_CO_12345",
                {"amount": 50000, "phone_number": "254700000000", "state": "success"},
            )


@pytest.mark.asyncio
async def test_save_mpesa_transaction_returns_persisted_row():
    expected = {
        "checkout_request_id": "ws_CO_12345",
        "amount": 50000,
        "phone_number": "254700000000",
        "state": "success",
    }
    client = MagicMock()
    client.table.return_value.upsert.return_value.select.return_value.execute.return_value = (
        SimpleNamespace(data=[expected])
    )

    with (
        patch.object(db, "client", client),
        patch.object(db, "_run_sync", new=AsyncMock(side_effect=execute_sync)),
    ):
        result = await db.save_mpesa_transaction(
            "ws_CO_12345",
            {"amount": 50000, "phone_number": "254700000000", "state": "success"},
        )

    assert result == expected
    client.table.assert_called_once_with("mpesa_transactions")
    client.table.return_value.upsert.assert_called_once_with(
        {
            "checkout_request_id": "ws_CO_12345",
            "amount": 50000,
            "phone_number": "254700000000",
            "state": "success",
        }
    )
    client.table.return_value.upsert.return_value.select.assert_called_once_with("*")


@pytest.mark.asyncio
async def test_save_mpesa_transaction_rejects_empty_checkout_id():
    with patch.object(db, "client", MagicMock()):
        with pytest.raises(ValueError, match="checkout_request_id must not be empty"):
            await db.save_mpesa_transaction("  ", {"state": "success"})


@pytest.mark.asyncio
async def test_save_mpesa_transaction_rejects_mismatched_checkout_id():
    with patch.object(db, "client", MagicMock()):
        with pytest.raises(ValueError, match="does not match"):
            await db.save_mpesa_transaction(
                "ws_CO_12345",
                {"checkout_request_id": "ws_CO_other", "state": "success"},
            )


@pytest.mark.asyncio
async def test_save_mpesa_transaction_propagates_database_errors():
    client = MagicMock()
    client.table.return_value.upsert.return_value.select.return_value.execute.side_effect = (
        RuntimeError("transaction write unavailable")
    )

    with patch.object(db, "client", client):
        with pytest.raises(RuntimeError, match="transaction write unavailable"):
            await db.save_mpesa_transaction("ws_CO_12345", {"state": "success"})


@pytest.mark.asyncio
async def test_save_mpesa_transaction_rejects_empty_returned_rows():
    client = MagicMock()
    client.table.return_value.upsert.return_value.select.return_value.execute.return_value = (
        SimpleNamespace(data=[])
    )

    with (
        patch.object(db, "client", client),
        patch.object(db, "_run_sync", new=AsyncMock(side_effect=execute_sync)),
    ):
        with pytest.raises(RuntimeError, match="upsert returned no row"):
            await db.save_mpesa_transaction("ws_CO_12345", {"state": "success"})


@pytest.mark.asyncio
async def test_get_mpesa_transaction_without_client_raises():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            await db.get_mpesa_transaction("ws_CO_12345")


@pytest.mark.asyncio
async def test_get_mpesa_transaction_returns_none_when_no_row_exists():
    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.maybe_single.return_value.execute.return_value = (
        SimpleNamespace(data=None)
    )

    with (
        patch.object(db, "client", client),
        patch.object(db, "_run_sync", new=AsyncMock(side_effect=execute_sync)),
    ):
        result = await db.get_mpesa_transaction("ws_CO_missing")

    assert result is None
    client.table.return_value.select.return_value.eq.assert_called_once_with(
        "checkout_request_id", "ws_CO_missing"
    )


@pytest.mark.asyncio
async def test_get_mpesa_transaction_returns_persisted_row():
    expected = {"checkout_request_id": "ws_CO_12345", "state": "pending"}
    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.maybe_single.return_value.execute.return_value = (
        SimpleNamespace(data=expected)
    )

    with (
        patch.object(db, "client", client),
        patch.object(db, "_run_sync", new=AsyncMock(side_effect=execute_sync)),
    ):
        result = await db.get_mpesa_transaction("ws_CO_12345")

    assert result == expected


@pytest.mark.asyncio
async def test_get_mpesa_transaction_propagates_query_errors():
    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.maybe_single.return_value.execute.side_effect = (
        RuntimeError("transaction query unavailable")
    )

    with patch.object(db, "client", client):
        with pytest.raises(RuntimeError, match="transaction query unavailable"):
            await db.get_mpesa_transaction("ws_CO_12345")


@pytest.mark.asyncio
async def test_get_mpesa_transaction_rejects_empty_checkout_id():
    with patch.object(db, "client", MagicMock()):
        with pytest.raises(ValueError, match="checkout_request_id must not be empty"):
            await db.get_mpesa_transaction(" ")
