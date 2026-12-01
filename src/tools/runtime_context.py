"""Trusted runtime context helpers for customer-scoped tools."""

from collections.abc import Mapping
from typing import Any, TypedDict

from pydantic import BaseModel, ConfigDict


class SimonAgentContext(TypedDict):
    """Trusted request context supplied by the application, never the model."""

    customer_phone: str | None
    channel: str
    actor_role: str
    payment_authorized: bool
    payment_amount: int | None


class EmptyToolInput(BaseModel):
    """Input schema for customer tools whose identity comes only from runtime context."""

    model_config = ConfigDict(extra="forbid")


def normalize_customer_phone(value: str) -> str:
    """Normalize Kenyan WhatsApp phone formats to digits with the country prefix."""
    digits = "".join(character for character in value if character.isdigit())
    if digits.startswith("0") and len(digits) == 10:
        return "254" + digits[1:]
    if len(digits) == 9 and digits.startswith("7"):
        return "254" + digits
    return digits


def get_trusted_customer_phone(context: Any) -> str | None:
    """Return a normalized customer phone only when supplied by trusted runtime context."""
    if not isinstance(context, Mapping):
        return None

    phone = context.get("customer_phone")
    if not isinstance(phone, str) or not phone.strip():
        return None

    normalized = normalize_customer_phone(phone)
    return normalized or None


def missing_customer_identity_result() -> dict[str, Any]:
    """Consistent non-retryable response for tools invoked without trusted identity."""
    return {
        "error": "This action requires a verified customer phone number from the active channel.",
        "error_type": "missing_trusted_identity",
        "retry_useful": False,
    }
