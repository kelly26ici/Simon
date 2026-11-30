"""Tests for M-Pesa webhook verification and durable callback persistence."""

import json
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from src.tools.mpesa.webhooks import _check_secret, handle_stk_callback, router
from src.tools.mpesa.schemas import TransactionState


def make_request(payload: dict) -> Request:
    body = json.dumps(payload).encode()

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/mpesa/callback/test-secret",
            "headers": [],
            "query_string": b"",
            "server": ("testserver", 80),
            "client": ("testclient", 12345),
            "scheme": "http",
        },
        receive,
    )


def callback_payload(result_code: int, metadata: list[dict] | None = None) -> dict:
    callback = {
        "CheckoutRequestID": "ws_CO_12345",
        "MerchantRequestID": "mr_12345",
        "ResultCode": result_code,
        "ResultDesc": "Payment processed",
    }
    if metadata is not None:
        callback["CallbackMetadata"] = {"Item": metadata}
    return {"Body": {"stkCallback": callback}}


def test_check_secret_valid():
    with patch("src.tools.mpesa.webhooks.MPESA_WEBHOOK_SECRET", "test_secret"):
        _check_secret("test_secret")


def test_check_secret_invalid_raises_404():
    with patch("src.tools.mpesa.webhooks.MPESA_WEBHOOK_SECRET", "test_secret"):
        with pytest.raises(HTTPException) as exc:
            _check_secret("wrong_secret")
        assert exc.value.status_code == 404


def test_mpesa_router_prefix():
    assert router.prefix == "/mpesa"


@pytest.mark.asyncio
async def test_success_callback_persists_before_updating_cache():
    events = []
    metadata = [
        {"Name": "Amount", "Value": 5000},
        {"Name": "MpesaReceiptNumber", "Value": "RCP123"},
        {"Name": "PhoneNumber", "Value": 254700000000},
        {"Name": "AccountReference", "Value": "PROP123"},
    ]

    async def save(checkout_request_id, data):
        events.append(("db", data.copy()))

    async def cache_set(checkout_request_id, data, ex=None):
        events.append(("cache", data.copy()))

    with (
        patch("src.tools.mpesa.webhooks.MPESA_WEBHOOK_SECRET", "test_secret"),
        patch(
            "src.tools.mpesa.webhooks.transaction_store.get",
            new=AsyncMock(return_value={"state": "pending", "amount": 5000}),
        ),
        patch("src.tools.mpesa.webhooks.transaction_store.set", new=AsyncMock(side_effect=cache_set)),
        patch("src.tools.mpesa.webhooks.db.save_mpesa_transaction", new=AsyncMock(side_effect=save)),
        patch("src.tools.mpesa.webhooks._mark_seen", new=AsyncMock(return_value=True)),
    ):
        response = await handle_stk_callback(
            "test_secret",
            make_request(callback_payload(0, metadata)),
        )

    assert response.status_code == 200
    assert response.body
    assert [event[0] for event in events] == ["db", "cache"]
    assert events[0][1]["state"] == TransactionState.SUCCESS.value
    assert events[0][1]["mpesa_receipt"] == "RCP123"
    assert events[1][1]["state"] == TransactionState.SUCCESS.value


@pytest.mark.asyncio
async def test_success_callback_accepts_string_zero_result_code():
    metadata = [
        {"Name": "Amount", "Value": 5000},
        {"Name": "MpesaReceiptNumber", "Value": "RCP123"},
        {"Name": "PhoneNumber", "Value": 254700000000},
    ]
    with (
        patch("src.tools.mpesa.webhooks.MPESA_WEBHOOK_SECRET", "test_secret"),
        patch("src.tools.mpesa.webhooks.transaction_store.get", new=AsyncMock(return_value={})),
        patch("src.tools.mpesa.webhooks.transaction_store.set", new=AsyncMock()),
        patch("src.tools.mpesa.webhooks.db.save_mpesa_transaction", new=AsyncMock()) as save,
        patch("src.tools.mpesa.webhooks._mark_seen", new=AsyncMock(return_value=True)),
    ):
        response = await handle_stk_callback(
            "test_secret",
            make_request(callback_payload("0", metadata)),
        )

    assert response.status_code == 200
    assert save.await_args.args[1]["state"] == TransactionState.SUCCESS.value


@pytest.mark.asyncio
async def test_cancelled_callback_accepts_string_1032_result_code():
    with (
        patch("src.tools.mpesa.webhooks.MPESA_WEBHOOK_SECRET", "test_secret"),
        patch("src.tools.mpesa.webhooks.transaction_store.get", new=AsyncMock(return_value={})),
        patch("src.tools.mpesa.webhooks.transaction_store.set", new=AsyncMock()),
        patch("src.tools.mpesa.webhooks.db.save_mpesa_transaction", new=AsyncMock()) as save,
        patch("src.tools.mpesa.webhooks._mark_seen", new=AsyncMock(return_value=True)),
    ):
        response = await handle_stk_callback(
            "test_secret",
            make_request(callback_payload("1032")),
        )

    assert response.status_code == 200
    assert save.await_args.args[1]["state"] == TransactionState.CANCELLED.value


@pytest.mark.asyncio
async def test_failure_callback_is_persisted_and_acknowledged():
    events = []

    async def save(checkout_request_id, data):
        events.append(("db", data.copy()))

    async def cache_set(checkout_request_id, data, ex=None):
        events.append(("cache", data.copy()))

    with (
        patch("src.tools.mpesa.webhooks.MPESA_WEBHOOK_SECRET", "test_secret"),
        patch(
            "src.tools.mpesa.webhooks.transaction_store.get",
            new=AsyncMock(return_value={
                "phone_number": "254700000000",
                "amount": 5000,
                "state": "pending",
            }),
        ),
        patch("src.tools.mpesa.webhooks.transaction_store.set", new=AsyncMock(side_effect=cache_set)),
        patch("src.tools.mpesa.webhooks.db.save_mpesa_transaction", new=AsyncMock(side_effect=save)),
        patch("src.tools.mpesa.webhooks._mark_seen", new=AsyncMock(return_value=True)),
    ):
        response = await handle_stk_callback(
            "test_secret",
            make_request(callback_payload(1032)),
        )

    assert response.status_code == 200
    assert [event[0] for event in events] == ["db", "cache"]
    assert events[0][1]["state"] == TransactionState.CANCELLED.value
    assert events[0][1]["phone_number"] == "254700000000"


@pytest.mark.asyncio
async def test_callback_still_acknowledges_when_durable_persistence_fails():
    metadata = [
        {"Name": "Amount", "Value": 5000},
        {"Name": "MpesaReceiptNumber", "Value": "RCP123"},
        {"Name": "PhoneNumber", "Value": 254700000000},
    ]
    with (
        patch("src.tools.mpesa.webhooks.MPESA_WEBHOOK_SECRET", "test_secret"),
        patch("src.tools.mpesa.webhooks.transaction_store.get", new=AsyncMock(return_value={})),
        patch("src.tools.mpesa.webhooks.transaction_store.set", new=AsyncMock()) as cache_set,
        patch(
            "src.tools.mpesa.webhooks.db.save_mpesa_transaction",
            new=AsyncMock(side_effect=RuntimeError("Supabase unavailable")),
        ),
        patch("src.tools.mpesa.webhooks._mark_seen", new=AsyncMock(return_value=True)),
    ):
        response = await handle_stk_callback(
            "test_secret",
            make_request(callback_payload(0, metadata)),
        )

    assert response.status_code == 200
    cache_set.assert_awaited_once()
