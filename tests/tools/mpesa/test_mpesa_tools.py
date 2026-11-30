"""Tests for M-Pesa tools with durable transaction persistence."""

from unittest.mock import AsyncMock, patch

import pytest

from src.tools.mpesa.tools import check_transaction_status, send_stk_push
from src.tools.mpesa.schemas import (
    CheckStatusSchema,
    MpesaPaymentSchema,
    TransactionState,
)


@pytest.mark.asyncio
async def test_send_stk_push_persists_pending_transaction_before_returning():
    payload = MpesaPaymentSchema(
        Amount=5000,
        PartyA="254700000000",
        AccountReference="PROP123",
        TransactionDesc="Deposit",
    )
    response = {
        "CheckoutRequestID": "ws_CO_001",
        "MerchantRequestID": "mr_001",
        "CustomerMessage": "Prompt sent to phone",
        "ResponseCode": "0",
    }
    transaction = {
        "checkout_request_id": "ws_CO_001",
        "merchant_request_id": "mr_001",
        "amount": 5000,
        "phone_number": "254700000000",
        "account_reference": "PROP123",
        "state": "pending",
    }
    with (
        patch("src.tools.mpesa.tools.mpesa_client.stk_push", new=AsyncMock(return_value=response)),
        patch(
            "src.tools.mpesa.tools.db.create_mpesa_transaction_if_absent",
            new=AsyncMock(return_value=transaction),
        ) as create_transaction,
        patch(
            "src.tools.mpesa.tools.db.get_mpesa_transaction",
            new=AsyncMock(return_value=transaction),
        ),
        patch("src.tools.mpesa.tools.transaction_store.set", new=AsyncMock()) as cache_set,
    ):
        result = await send_stk_push(payload)

    assert result.checkout_request_id == "ws_CO_001"
    assert result.state == TransactionState.PENDING
    assert result.persistence_status == "persisted"
    assert result.warning is None
    create_transaction.assert_awaited_once_with(
        "ws_CO_001",
        {
            "merchant_request_id": "mr_001",
            "amount": 5000,
            "phone_number": "254700000000",
            "account_reference": "PROP123",
            "state": "pending",
        },
    )
    assert cache_set.await_count >= 1


@pytest.mark.asyncio
async def test_send_stk_push_does_not_report_provider_acceptance_as_failure_if_database_write_fails():
    payload = MpesaPaymentSchema(
        Amount=5000,
        PartyA="254700000000",
        AccountReference="PROP123",
        TransactionDesc="Deposit",
    )
    response = {
        "CheckoutRequestID": "ws_CO_002",
        "MerchantRequestID": "mr_002",
        "CustomerMessage": "Prompt sent to phone",
        "ResponseCode": "0",
    }
    with (
        patch("src.tools.mpesa.tools.mpesa_client.stk_push", new=AsyncMock(return_value=response)),
        patch(
            "src.tools.mpesa.tools.db.create_mpesa_transaction_if_absent",
            new=AsyncMock(side_effect=RuntimeError("database unavailable")),
        ),
        patch("src.tools.mpesa.tools.transaction_store.set", new=AsyncMock()) as cache_set,
    ):
        result = await send_stk_push(payload)

    assert result.checkout_request_id == "ws_CO_002"
    assert result.state == TransactionState.PENDING
    assert result.persistence_status == "degraded"
    assert "Do not request another prompt" in result.warning
    cache_set.assert_awaited_once()


@pytest.mark.asyncio
async def test_send_stk_push_returns_terminal_state_when_callback_wins_pending_insert_race():
    payload = MpesaPaymentSchema(
        Amount=5000,
        PartyA="254700000000",
        AccountReference="PROP123",
        TransactionDesc="Deposit",
    )
    response = {
        "CheckoutRequestID": "ws_CO_003",
        "MerchantRequestID": "mr_003",
        "CustomerMessage": "Prompt sent to phone",
        "ResponseCode": "0",
    }
    terminal = {
        "checkout_request_id": "ws_CO_003",
        "merchant_request_id": "mr_003",
        "amount": 5000,
        "phone_number": "254700000000",
        "account_reference": "PROP123",
        "state": "success",
        "mpesa_receipt": "RCP123",
    }
    with (
        patch("src.tools.mpesa.tools.mpesa_client.stk_push", new=AsyncMock(return_value=response)),
        patch(
            "src.tools.mpesa.tools.db.create_mpesa_transaction_if_absent",
            new=AsyncMock(return_value=terminal),
        ),
        patch(
            "src.tools.mpesa.tools.db.get_mpesa_transaction",
            new=AsyncMock(return_value=terminal),
        ),
        patch("src.tools.mpesa.tools.transaction_store.set", new=AsyncMock()),
    ):
        result = await send_stk_push(payload)

    assert result.state == TransactionState.SUCCESS
    assert result.persistence_status == "persisted"


@pytest.mark.asyncio
async def test_check_transaction_status_reads_durable_terminal_state_first():
    payload = CheckStatusSchema(checkout_request_id="ws_CO_001")
    transaction = {
        "checkout_request_id": "ws_CO_001",
        "state": "success",
        "amount": 5000,
        "mpesa_receipt": "REC12345",
        "phone_number": "254700000000",
        "result_desc": "Payment received",
    }
    with (
        patch(
            "src.tools.mpesa.tools.db.get_mpesa_transaction",
            new=AsyncMock(return_value=transaction),
        ) as get_transaction,
        patch("src.tools.mpesa.tools.transaction_store.get", new=AsyncMock()) as cache_get,
        patch("src.tools.mpesa.tools.mpesa_client.query_stk_status", new=AsyncMock()) as query,
    ):
        result = await check_transaction_status(payload)

    assert result.state == TransactionState.SUCCESS
    assert result.amount == 5000
    assert result.mpesa_receipt == "REC12345"
    assert result.persistence_status == "persisted"
    get_transaction.assert_awaited_once_with("ws_CO_001")
    cache_get.assert_not_awaited()
    query.assert_not_awaited()


@pytest.mark.asyncio
async def test_check_transaction_status_propagates_durable_lookup_errors():
    payload = CheckStatusSchema(checkout_request_id="ws_CO_001")
    with patch(
        "src.tools.mpesa.tools.db.get_mpesa_transaction",
        new=AsyncMock(side_effect=RuntimeError("database unavailable")),
    ):
        with pytest.raises(RuntimeError, match="database unavailable"):
            await check_transaction_status(payload)


@pytest.mark.asyncio
async def test_check_transaction_status_persists_resolved_provider_status():
    payload = CheckStatusSchema(checkout_request_id="ws_CO_001")
    pending = {
        "checkout_request_id": "ws_CO_001",
        "state": "pending",
        "amount": 5000,
        "phone_number": "254700000000",
    }
    response = {"ResultCode": "0", "ResultDesc": "Payment received"}
    with (
        patch("src.tools.mpesa.tools.db.get_mpesa_transaction", new=AsyncMock(return_value=pending)),
        patch("src.tools.mpesa.tools.mpesa_client.query_stk_status", new=AsyncMock(return_value=response)),
        patch(
            "src.tools.mpesa.tools.db.save_mpesa_transaction",
            new=AsyncMock(return_value={**pending, "state": "success"}),
        ) as save_transaction,
        patch("src.tools.mpesa.tools.transaction_store.set", new=AsyncMock()),
    ):
        result = await check_transaction_status(payload)

    assert result.state == TransactionState.SUCCESS
    assert result.persistence_status == "persisted"
    save_transaction.assert_awaited_once()
