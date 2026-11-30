"""Tests for calculate_mortgage tool in src/tools/finance.py."""

import pytest
from decimal import Decimal
from src.tools.finance import _money, calculate_mortgage, MortgageCalculatorSchema


@pytest.mark.asyncio
async def test_calculate_mortgage_standard():
    payload = MortgageCalculatorSchema(
        property_price=Decimal("10000000.00"),
        down_payment_percentage=20.0,
        interest_rate_annual=13.5,
        loan_term_years=20,
    )
    result = await calculate_mortgage.ainvoke(payload.model_dump(mode="json"))

    assert Decimal(result["down_payment"]["amount"]) == Decimal("2000000.00")
    assert Decimal(result["loan_details"]["principal_loan_amount"]) == Decimal("8000000.00")
    assert Decimal(result["loan_details"]["estimated_monthly_payment"]) > Decimal("0")
    assert "estimated_acquisition_costs" in result
    assert Decimal(result["estimated_acquisition_costs"]["stamp_duty_4pct"]) == Decimal("400000.00")


def test_mortgage_money_uses_half_up_rounding():
    assert _money(Decimal("1.005")) == Decimal("1.01")
