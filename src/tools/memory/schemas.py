from __future__ import annotations
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

# Suggested field names the model should prefer, kept here as the documented
# contract with the prompt. We accept any snake_case string so the model is never
# forced to drop a sensible fact (e.g. `preferred_city`, `preferred_bedrooms`)
# just because it wasn't on a hardcoded allowlist — the underlying customer_profiles
# table is a free-form JSON-ish row, so unknown fields are stored as-is.
SUGGESTED_CUSTOMER_FIELDS = {
    "preferred_name",
    "budget_range",
    "preferred_area",
}


CustomerFactField = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=64,
        pattern=r"^[a-z][a-z0-9_]*$",
    ),
]


class SaveCustomerFactSchema(BaseModel):
    """Validated persistence input for a customer fact."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    phone_number: str = Field(min_length=9, max_length=15)
    field: CustomerFactField
    value: str = Field(min_length=1, max_length=2000)


class SaveCustomerFactInput(BaseModel):
    """Model-visible arguments; customer identity is injected from trusted runtime context."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    field: CustomerFactField
    value: str = Field(
        min_length=1,
        max_length=2000,
        description="The customer fact to save, such as a preferred name, budget, or target area.",
    )


class UpdateConversationSummarySchema(BaseModel):
    """Input for update_conversation_summary tool."""
    phone_number: str = Field(..., description="The customer's WhatsApp ID/phone number")
    summary: str = Field(
        ...,
        description=(
            "A concise, updated summary of the conversation so far. Include: "
            "customer name, key requirements (budget, location, property type, bedrooms), "
            "properties they showed interest in (IDs + titles), viewing status, "
            "negotiation stage, and any concerns or special requests. "
            "Overwrite the previous summary with the complete latest version — do NOT append."
        ),
    )


class NotifyOwnerSchema(BaseModel):
    """Input for notify_owner tool."""
    phone_number: str = Field(..., description="The customer's WhatsApp ID/phone number")
    message: str = Field(
        ...,
        description=(
            "The detailed message to send to the owner (Simon) via Telegram. "
            "Include: customer name and phone, what they are looking for, "
            "properties discussed, booking status, any pending actions, and urgency level."
        ),
    )


class SearchPastConversationsInput(BaseModel):
    """Model-visible controls for customer conversation-history retrieval."""

    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of messages to return (1-100)")
    offset: int = Field(default=0, ge=0, description="Number of newest messages to skip")


class SaveCustomerFactInput(BaseModel):
    """Model-visible fields for saving a fact; customer identity comes from runtime context."""

    field: Optional[str] = Field(
        default=None,
        description=(
            "The profile field to update (snake_case). Suggested fields: "
            "preferred_name, budget_range, preferred_area — but any descriptive "
            "snake_case field is accepted."
        ),
    )
    value: Optional[str] = Field(default=None, description="The value to save for this field")
    fact_key: Optional[str] = Field(default=None, description="Alternative key name for field")
    fact_value: Optional[str] = Field(default=None, description="Alternative value name for value")
