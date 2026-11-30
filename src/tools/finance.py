"""
Real estate mortgage calculations exposed as a native LangChain tool.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP, localcontext
from typing import Annotated, Any, Literal

from langchain_core.tools import tool
from loguru import logger
from pydantic import BaseModel, Field

from src.configs.types import Money, PositiveMoney


DownPaymentPercentage = Annotated[
    Decimal,
    Field(ge=5, le=90, max_digits=5, decimal_places=2),
]
AnnualInterestRate = Annotated[
    Decimal,
    Field(ge=1, le=30, max_digits=5, decimal_places=2),
]

MONEY_QUANTUM = Decimal("0.01")
HUNDRED = Decimal("100")
MONTHS_PER_YEAR = 12
MONTHLY_INCOME_SHARE = Decimal("0.33")


class MortgageCalculatorSchema(BaseModel):
    """Validated input for calculate_mortgage."""

    property_price: PositiveMoney = Field(
        description="Total property purchase price in KES.",
    )
    down_payment_percentage: DownPaymentPercentage = Field(
        default=Decimal("20.00"),
        description="Down payment percentage (typical: 10% to 20%).",
    )
    interest_rate_annual: AnnualInterestRate = Field(
        default=Decimal("13.50"),
        description="Annual interest rate percentage (typical Kenyan commercial bank rate: 12% to 15%).",
    )
    loan_term_years: int = Field(
        default=20,
        ge=1,
        le=30,
        description="Loan repayment period in years (typical: 15 to 25 years).",
    )


class MortgageDownPayment(BaseModel):
    percentage: DownPaymentPercentage
    amount: Money


class MortgageLoanDetails(BaseModel):
    principal_loan_amount: Money
    interest_rate_annual: AnnualInterestRate
    term_years: int
    term_months: int
    estimated_monthly_payment: Money
    total_interest: Money
    total_repayment: Money


class MortgageAcquisitionCosts(BaseModel):
    stamp_duty_4pct: Money
    legal_fees_approx: Money
    valuation_fee_approx: Money
    total_estimated_closing_costs: Money
    total_upfront_cash_needed: Money


class MortgageAffordability(BaseModel):
    recommended_min_gross_monthly_income: Money
    guideline: str


class MortgageCalculationResult(BaseModel):
    """Structured, decimal-safe result for a Kenyan property mortgage estimate."""

    currency: Literal["KES"] = "KES"
    property_price: Money
    down_payment: MortgageDownPayment
    loan_details: MortgageLoanDetails
    repayment_summary: str
    estimated_acquisition_costs: MortgageAcquisitionCosts
    affordability: MortgageAffordability


def _money(amount: Decimal) -> Decimal:
    """Round a monetary amount to two decimal places using commercial rounding."""
    return amount.quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)


def _calculate_mortgage(payload: MortgageCalculatorSchema) -> MortgageCalculationResult:
    """Calculate a mortgage breakdown from validated, typed input."""
    with localcontext() as context:
        context.prec = 28

        price = payload.property_price
        down_payment = _money(
            price * payload.down_payment_percentage / HUNDRED
        )
        principal = _money(price - down_payment)

        monthly_rate = payload.interest_rate_annual / HUNDRED / MONTHS_PER_YEAR
        term_months = payload.loan_term_years * MONTHS_PER_YEAR
        growth_factor = (Decimal("1") + monthly_rate) ** term_months
        monthly_payment = _money(
            principal
            * monthly_rate
            * growth_factor
            / (growth_factor - Decimal("1"))
        )

        total_repayment = _money(monthly_payment * term_months)
        total_interest = _money(total_repayment - principal)

        # These are estimates; the 4% stamp-duty rate applies to municipalities.
        stamp_duty = _money(price * Decimal("0.04"))
        legal_fees = _money(price * Decimal("0.015"))
        valuation_fee = _money(price * Decimal("0.0025"))
        total_closing_costs = _money(
            stamp_duty + legal_fees + valuation_fee
        )
        upfront_cash_needed = _money(down_payment + total_closing_costs)
        minimum_monthly_income = _money(
            monthly_payment / MONTHLY_INCOME_SHARE
        )

    logger.success(
        "Mortgage calculated | price=KES {:,.2f} monthly=KES {:,.2f} deposit=KES {:,.2f}",
        price,
        monthly_payment,
        down_payment,
    )

    return MortgageCalculationResult(
        property_price=price,
        down_payment=MortgageDownPayment(
            percentage=payload.down_payment_percentage,
            amount=down_payment,
        ),
        loan_details=MortgageLoanDetails(
            principal_loan_amount=principal,
            interest_rate_annual=payload.interest_rate_annual,
            term_years=payload.loan_term_years,
            term_months=term_months,
            estimated_monthly_payment=monthly_payment,
            total_interest=total_interest,
            total_repayment=total_repayment,
        ),
        repayment_summary=(
            f"{payload.loan_term_years} years at "
            f"{payload.interest_rate_annual}% p.a.: "
            f"KES {monthly_payment:,.2f} per month "
            f"(Total repayment: KES {total_repayment:,.2f})"
        ),
        estimated_acquisition_costs=MortgageAcquisitionCosts(
            stamp_duty_4pct=stamp_duty,
            legal_fees_approx=legal_fees,
            valuation_fee_approx=valuation_fee,
            total_estimated_closing_costs=total_closing_costs,
            total_upfront_cash_needed=upfront_cash_needed,
        ),
        affordability=MortgageAffordability(
            recommended_min_gross_monthly_income=minimum_monthly_income,
            guideline=(
                "Banks typically require monthly mortgage installments "
                "to not exceed 33% of gross monthly income."
            ),
        ),
    )


@tool(args_schema=MortgageCalculatorSchema)
async def calculate_mortgage(
    property_price: Decimal,
    down_payment_percentage: Decimal = Decimal("20.00"),
    interest_rate_annual: Decimal = Decimal("13.50"),
    loan_term_years: int = 20,
) -> dict[str, Any]:
    """
    Calculate estimated mortgage repayments, required down payment, statutory acquisition
    costs, and minimum monthly income criteria for buying real estate in Kenya.

    Use this tool ONLY when:
    - The customer explicitly asks for a mortgage breakdown, loan repayment calculation,
      or a specific financing estimate.
    - Do NOT call this tool proactively during casual property discovery.

    Returns the down payment, loan principal, estimated monthly payment, total interest,
    estimated acquisition costs, and recommended minimum gross monthly income.
    Monetary amounts are serialized as decimal strings to avoid binary-float precision loss.
    Acquisition costs are estimates; stamp duty uses the 4% municipal rate and can vary
    with the property's location and transaction details.
    """
    payload = MortgageCalculatorSchema(
        property_price=property_price,
        down_payment_percentage=down_payment_percentage,
        interest_rate_annual=interest_rate_annual,
        loan_term_years=loan_term_years,
    )
    result = _calculate_mortgage(payload)
    return result.model_dump(mode="json")
