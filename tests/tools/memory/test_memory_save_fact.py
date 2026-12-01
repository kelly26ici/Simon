"""Tests for the native save_customer_fact LangChain tool."""

import pytest
from unittest.mock import AsyncMock, patch

from src.tools.memory.tools import _save_customer_fact, save_customer_fact
from pydantic import ValidationError

from src.tools.memory.schemas import SaveCustomerFactInput, SaveCustomerFactSchema


@pytest.mark.asyncio
async def test_save_customer_fact_persists_for_verified_customer():
    payload = SaveCustomerFactSchema(
        phone_number="254700000000",
        field="preferred_name",
        value="Brian",
    )
    with patch(
        "src.tools.memory.tools.db.upsert_customer_profile",
        new=AsyncMock(return_value={"whatsapp_id": "254700000000"}),
    ) as mock_upsert:
        result = await _save_customer_fact("254700000000", payload)

    assert result["status"] == "success"
    assert "254700000000" not in result["message"]
    mock_upsert.assert_awaited_once_with("254700000000", {"preferred_name": "Brian"})


@pytest.mark.asyncio
async def test_save_customer_fact_propagates_profile_write_failures():
    payload = SaveCustomerFactSchema(
        phone_number="254700000000",
        field="preferred_name",
        value="Brian",
    )
    with patch(
        "src.tools.memory.tools.db.upsert_customer_profile",
        new=AsyncMock(side_effect=RuntimeError("profile write unavailable")),
    ):
        with pytest.raises(RuntimeError, match="profile write unavailable"):
            await _save_customer_fact("254700000000", payload)


def test_save_customer_fact_schema_does_not_expose_customer_identity():
    assert "phone_number" not in save_customer_fact.tool_call_schema.model_fields
    assert "customer_phone" not in save_customer_fact.tool_call_schema.model_fields
    with pytest.raises(ValidationError):
        save_customer_fact.tool_call_schema.model_validate({
            "field": "preferred_name",
            "value": "Brian",
            "phone_number": "254700000000",
        })


def test_save_customer_fact_is_a_native_langchain_tool():
    assert save_customer_fact.name == "save_customer_fact"
    assert set(save_customer_fact.tool_call_schema.model_fields) == {"field", "value"}


def test_save_customer_fact_requires_a_nonempty_snake_case_field_and_value():
    assert SaveCustomerFactInput(field="preferred_area", value="Westlands").field == "preferred_area"

    with pytest.raises(ValidationError):
        SaveCustomerFactInput(field="Preferred Area", value="Westlands")

    with pytest.raises(ValidationError):
        SaveCustomerFactInput(field="preferred_area", value="   ")
