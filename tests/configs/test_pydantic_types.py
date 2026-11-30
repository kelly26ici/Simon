"""Tests for Simon's reusable Pydantic domain types."""

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from src.configs.types import (
    AwareDateTime,
    CurrencyCode,
    E164PhoneNumber,
    EmailAddress,
    Money,
    Percentage,
    PositiveMoney,
)


class Price(BaseModel):
    amount: PositiveMoney
    currency: CurrencyCode


def test_phone_number_is_normalized_to_e164():
    phone = TypeAdapter(E164PhoneNumber).validate_python("0712345678")

    assert phone == "+254712345678"


def test_invalid_phone_number_is_rejected():
    with pytest.raises(ValidationError):
        TypeAdapter(E164PhoneNumber).validate_python("not-a-phone-number")


def test_money_uses_decimal_precision():
    amount = TypeAdapter(Money).validate_python("125000.50")

    assert amount == Decimal("125000.50")
    assert TypeAdapter(Money).dump_python(amount, mode="json") == "125000.50"


def test_money_rejects_excess_fractional_precision():
    with pytest.raises(ValidationError):
        TypeAdapter(Money).validate_python("125.555")


def test_positive_money_rejects_zero():
    with pytest.raises(ValidationError):
        TypeAdapter(PositiveMoney).validate_python("0.00")


def test_currency_code_validates_iso_currency():
    price = Price(amount="125000.00", currency="KES")

    assert price.currency == "KES"


def test_percentage_rejects_values_outside_range():
    with pytest.raises(ValidationError):
        TypeAdapter(Percentage).validate_python("100.01")


def test_email_address_uses_email_validation():
    email = TypeAdapter(EmailAddress).validate_python("kelly@example.com")

    assert str(email) == "kelly@example.com"


def test_aware_datetime_rejects_naive_values():
    adapter = TypeAdapter(AwareDateTime)

    with pytest.raises(ValidationError):
        adapter.validate_python(datetime(2026, 11, 30))

    assert adapter.validate_python(datetime(2026, 11, 30, tzinfo=timezone.utc)).tzinfo is not None
