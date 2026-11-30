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


@pytest.mark.asyncio
async def test_create_pending_mpesa_transaction_without_client_raises():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            await db.create_mpesa_transaction_if_absent(
                "ws_CO_12345",
                {"state": "pending", "amount": 50000},
            )


@pytest.mark.asyncio
async def test_create_pending_mpesa_transaction_inserts_and_returns_new_row():
    expected = {
        "checkout_request_id": "ws_CO_12345",
        "phone_number": "254700000000",
        "amount": 50000,
        "state": "pending",
    }
    client = MagicMock()
    client.table.return_value.upsert.return_value.select.return_value.execute.return_value = (
        SimpleNamespace(data=[expected])
    )
    with (
        patch.object(db, "client", client),
        patch.object(db, "_run_sync", new=AsyncMock(side_effect=execute_sync)),
    ):
        result = await db.create_mpesa_transaction_if_absent(
            "ws_CO_12345",
            {"phone_number": "254700000000", "amount": 50000, "state": "pending"},
        )

    assert result == expected
    client.table.return_value.upsert.assert_called_once_with(
        {
            "checkout_request_id": "ws_CO_12345",
            "phone_number": "254700000000",
            "amount": 50000,
            "state": "pending",
        },
        ignore_duplicates=True,
    )


@pytest.mark.asyncio
async def test_create_pending_mpesa_transaction_preserves_callback_row_when_it_wins_race():
    callback_row = {
        "checkout_request_id": "ws_CO_12345",
        "phone_number": "254700000000",
        "amount": 50000,
        "state": "success",
        "mpesa_receipt": "RCP123",
    }
    client = MagicMock()
    client.table.return_value.upsert.return_value.select.return_value.execute.return_value = (
        SimpleNamespace(data=[])
    )
    with (
        patch.object(db, "client", client),
        patch.object(db, "_run_sync", new=AsyncMock(side_effect=execute_sync)),
        patch.object(
            db,
            "get_mpesa_transaction",
            new=AsyncMock(return_value=callback_row),
        ) as get_transaction,
    ):
        result = await db.create_mpesa_transaction_if_absent(
            "ws_CO_12345",
            {"phone_number": "254700000000", "amount": 50000, "state": "pending"},
        )

    assert result == callback_row
    assert result["state"] == "success"
    assert result["mpesa_receipt"] == "RCP123"
    get_transaction.assert_awaited_once_with("ws_CO_12345")


@pytest.mark.asyncio
async def test_create_pending_mpesa_transaction_raises_if_insert_returns_no_row_and_no_existing_record():
    client = MagicMock()
    client.table.return_value.upsert.return_value.select.return_value.execute.return_value = (
        SimpleNamespace(data=[])
    )
    with (
        patch.object(db, "client", client),
        patch.object(db, "_run_sync", new=AsyncMock(side_effect=execute_sync)),
        patch.object(db, "get_mpesa_transaction", new=AsyncMock(return_value=None)),
    ):
        with pytest.raises(RuntimeError, match="no existing transaction was found"):
            await db.create_mpesa_transaction_if_absent(
                "ws_CO_12345",
                {"state": "pending"},
            )


@pytest.mark.asyncio
async def test_create_pending_mpesa_transaction_propagates_query_errors():
    client = MagicMock()
    client.table.return_value.upsert.return_value.select.return_value.execute.side_effect = (
        RuntimeError("pending transaction insert unavailable")
    )
    with patch.object(db, "client", client):
        with pytest.raises(RuntimeError, match="pending transaction insert unavailable"):
            await db.create_mpesa_transaction_if_absent(
                "ws_CO_12345",
                {"state": "pending"},
            )


@pytest.mark.asyncio
async def test_create_pending_mpesa_transaction_enriches_early_callback_row_without_changing_state():
    existing_callback_row = {
        "checkout_request_id": "ws_CO_12345",
        "state": "failed",
        "result_desc": "Request cancelled",
        "phone_number": None,
        "merchant_request_id": None,
    }
    enriched_callback_row = {
        **existing_callback_row,
        "phone_number": "254700000000",
        "merchant_request_id": "mr_12345",
        "amount": 50000,
        "account_reference": "PROP123",
    }
    client = MagicMock()
    client.table.return_value.upsert.return_value.select.return_value.execute.return_value = (
        SimpleNamespace(data=[])
    )
    client.table.return_value.update.return_value.eq.return_value.select.return_value.execute.return_value = (
        SimpleNamespace(data=[enriched_callback_row])
    )
    with (
        patch.object(db, "client", client),
        patch.object(db, "_run_sync", new=AsyncMock(side_effect=execute_sync)),
        patch.object(
            db,
            "get_mpesa_transaction",
            new=AsyncMock(return_value=existing_callback_row),
        ),
    ):
        result = await db.create_mpesa_transaction_if_absent(
            "ws_CO_12345",
            {
                "phone_number": "254700000000",
                "merchant_request_id": "mr_12345",
                "amount": 50000,
                "account_reference": "PROP123",
                "state": "pending",
            },
        )

    assert result == enriched_callback_row
    update_payload = client.table.return_value.update.call_args.args[0]
    assert update_payload == {
        "phone_number": "254700000000",
        "merchant_request_id": "mr_12345",
        "amount": 50000,
        "account_reference": "PROP123",
    }
    assert "state" not in update_payload
