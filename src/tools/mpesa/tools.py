"""
Agent-facing M-Pesa tools, registered with the shared ToolRegistry using
the Responses API declaration shape (see src/tools/registry.py).

Exposes:
    - send_stk_push
    - check_transaction_status

Everything else (auth, C2B registration, callback handling, persistence)
is plumbing the agent never touches directly - that lives in client.py,
store.py and webhooks.py.
"""

from __future__ import annotations

from httpx import TransportError, TimeoutException
from loguru import logger

from src.tools.registry import registry
from src.tools.mpesa.client import mpesa_client
from src.services.db import db
from src.tools.mpesa.store import transaction_store
from src.tools.mpesa.schemas import (
    MpesaPaymentSchema,
    CheckStatusSchema,
    STKPushResult,
    TransactionStatus,
    TransactionState,
)


@registry.register("send_stk_push", MpesaPaymentSchema)
async def send_stk_push(payload: MpesaPaymentSchema) -> STKPushResult:
    """
    Send an M-Pesa STK Push prompt to a customer's phone, asking them to
    authorize a payment.

    Safaricom acceptance is not proof of payment. A durable transaction row
    is written with insert-if-absent semantics so an early callback cannot
    be replaced by a later pending state.
    """
    body = await mpesa_client.stk_push(payload)

    checkout_request_id = body["CheckoutRequestID"]
    merchant_request_id = body["MerchantRequestID"]
    transaction_data = {
        "merchant_request_id": merchant_request_id,
        "amount": payload.Amount,
        "phone_number": payload.PartyA,
        "account_reference": payload.AccountReference,
        "state": TransactionState.PENDING.value,
    }

    persistence_status = "persisted"
    warning = None
    try:
        persisted_record = await db.create_mpesa_transaction_if_absent(
            checkout_request_id,
            transaction_data,
        )
    except Exception:
        # The provider has accepted the prompt already. Returning a tool error
        # here could cause the agent to send a second charge request.
        logger.exception(
            "Safaricom accepted STK request but durable transaction persistence failed."
        )
        persistence_status = "degraded"
        warning = (
            "Safaricom accepted the payment prompt, but Simon could not save its transaction record. "
            "Do not request another prompt; contact support to verify this payment."
        )
        persisted_record = {
            "checkout_request_id": checkout_request_id,
            **transaction_data,
        }

    await transaction_store.set(checkout_request_id, persisted_record)

    if persistence_status == "persisted":
        try:
            latest_record = await db.get_mpesa_transaction(checkout_request_id)
            if latest_record is not None:
                persisted_record = latest_record
                await transaction_store.set(checkout_request_id, latest_record)
        except Exception:
            logger.exception("Could not refresh transaction state after STK acceptance.")
            persistence_status = "degraded"
            warning = (
                "The transaction was saved, but its latest callback state could not be refreshed. "
                "Check the payment status before taking any further action."
            )

    state = TransactionState(persisted_record.get("state", TransactionState.PENDING.value))
    logger.success(
        "STK request accepted | checkout_request_id={} amount=KES {} persistence_status={}",
        checkout_request_id,
        payload.Amount,
        persistence_status,
    )

    return STKPushResult(
        checkout_request_id=checkout_request_id,
        merchant_request_id=merchant_request_id,
        customer_message=body.get("CustomerMessage", "Payment prompt sent to your phone."),
        state=state,
        persistence_status=persistence_status,
        warning=warning,
    )


@registry.register("check_transaction_status", CheckStatusSchema)
async def check_transaction_status(payload: CheckStatusSchema) -> TransactionStatus:
    """
    Check a payment using the durable Supabase record first, with the local
    transaction cache retained only for a request whose first persistence
    attempt was explicitly reported as degraded.
    """
    checkout_request_id = payload.checkout_request_id
    record = await db.get_mpesa_transaction(checkout_request_id)
    persistence_status = "persisted"
    warning = None

    if record is None:
        record = await transaction_store.get(checkout_request_id)
        persistence_status = "degraded"
        warning = (
            "No durable transaction record was found. Any status shown is based "
            "on temporary local state and may not be available on another worker."
        )

    if record and record.get("state") != TransactionState.PENDING.value:
        return TransactionStatus(
            checkout_request_id=checkout_request_id,
            state=TransactionState(record["state"]),
            amount=record.get("amount"),
            mpesa_receipt=record.get("mpesa_receipt"),
            result_desc=record.get("result_desc"),
            persistence_status=persistence_status,
            warning=warning,
        )

    try:
        body = await mpesa_client.query_stk_status(checkout_request_id)
    except (TransportError, TimeoutException) as exc:
        logger.warning("Status query unreachable | checkout_request_id={} error={}", checkout_request_id, exc)
        return TransactionStatus(
            checkout_request_id=checkout_request_id,
            state=TransactionState.PENDING,
            amount=record.get("amount") if record else None,
            persistence_status=persistence_status,
            warning=warning,
        )

    result_code = body.get("ResultCode")
    if result_code is None:
        return TransactionStatus(
            checkout_request_id=checkout_request_id,
            state=TransactionState.PENDING,
            amount=record.get("amount") if record else None,
            persistence_status=persistence_status,
            warning=warning,
        )

    if str(result_code) == "0":
        state = TransactionState.SUCCESS
    elif str(result_code) == "1032":
        state = TransactionState.CANCELLED
    else:
        state = TransactionState.FAILED

    updated_record = {
        **(record or {}),
        "checkout_request_id": checkout_request_id,
        "state": state.value,
        "result_desc": body.get("ResultDesc"),
    }
    try:
        await db.save_mpesa_transaction(checkout_request_id, updated_record)
        persistence_status = "persisted"
        warning = None
    except Exception:
        logger.exception("Daraja status resolved but transaction state could not be persisted.")
        persistence_status = "degraded"
        warning = (
            "Daraja returned a payment status, but Simon could not save the updated "
            "transaction record."
        )

    await transaction_store.set(checkout_request_id, updated_record)
    logger.success(
        "M-Pesa status query resolved | checkout_request_id={} state={} persistence_status={}",
        checkout_request_id,
        state.value,
        persistence_status,
    )

    return TransactionStatus(
        checkout_request_id=checkout_request_id,
        state=state,
        result_desc=body.get("ResultDesc"),
        amount=record.get("amount") if record else None,
        mpesa_receipt=record.get("mpesa_receipt") if record else None,
        persistence_status=persistence_status,
        warning=warning,
    )
