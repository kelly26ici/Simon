"""Tests for create_property tool in src/tools/properties/tools.py."""

from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest

from src.tools.properties.schemas import CreatePropertySchema, ListingType, PropertyType
from src.tools.properties.tools import _create_property
from src.tools.properties.create_tool import _is_staff_actor, create_property


def property_payload(**overrides):
    values = {
        "title": "Test Property",
        "description": "A beautiful apartment in the heart of the city.",
        "property_type": PropertyType.apartment,
        "listing_type": ListingType.sale,
        "price": 15_000_000,
        "location": "Westlands",
    }
    values.update(overrides)
    return CreatePropertySchema(**values)


def test_create_property_schema_preserves_decimal_price():
    payload = property_payload(price="15000000.10")
    assert payload.price == Decimal("15000000.10")
    assert payload.model_dump(mode="json")["price"] == "15000000.10"


@pytest.mark.asyncio
async def test_create_property_success_reports_verified_indexing():
    fake_property = {
        "id": "new-prop-uuid",
        "title": "Test Property",
        "property_type": "apartment",
        "listing_type": "sale",
        "price": 15_000_000,
    }

    with (
        patch(
            "src.tools.properties.tools.db.upsert_property",
            new=AsyncMock(return_value=fake_property),
        ) as upsert_property,
        patch(
            "src.tools.properties.tools.index_property",
            new=AsyncMock(return_value=True),
        ) as index_property,
    ):
        result = await _create_property(property_payload(price="15000000.10"))

    assert result["status"] == "success"
    assert result["property_id"] == "new-prop-uuid"
    assert upsert_property.await_args.args[0]["price"] == "15000000.10"
    assert result["index_status"] == "indexed"
    assert result["images_attached"] is None
    assert result["warnings"] == []
    assert "is searchable" in result["message"]
    index_property.assert_awaited_once_with("new-prop-uuid")


@pytest.mark.asyncio
async def test_create_property_database_failure_propagates():
    with patch(
        "src.tools.properties.tools.db.upsert_property",
        new=AsyncMock(side_effect=RuntimeError("database unavailable")),
    ):
        with pytest.raises(RuntimeError, match="database unavailable"):
            await _create_property(property_payload())


@pytest.mark.asyncio
async def test_create_property_rejects_missing_upsert_row():
    with patch(
        "src.tools.properties.tools.db.upsert_property",
        new=AsyncMock(return_value=None),
    ):
        with pytest.raises(RuntimeError, match="did not return the property row"):
            await _create_property(property_payload())


@pytest.mark.asyncio
async def test_create_property_requires_saved_agent_row():
    payload = property_payload(
        agent={
            "first_name": "Amina",
            "last_name": "Njoroge",
            "phone": "0712345678",
        }
    )
    with (
        patch(
            "src.tools.properties.tools.db.upsert_agent",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "src.tools.properties.tools.db.upsert_property",
            new=AsyncMock(),
        ) as upsert_property,
    ):
        with pytest.raises(RuntimeError, match="listing-agent record"):
            await _create_property(payload)

    upsert_property.assert_not_awaited()


@pytest.mark.asyncio
async def test_create_property_reports_image_failure_as_partial_success():
    fake_property = {"id": "new-prop-uuid", "title": "Test Property"}
    payload = property_payload(
        images=[{"url": "https://example.com/property.jpg"}]
    )
    with (
        patch(
            "src.tools.properties.tools.db.upsert_property",
            new=AsyncMock(return_value=fake_property),
        ),
        patch(
            "src.tools.properties.tools.db.add_property_images",
            new=AsyncMock(side_effect=RuntimeError("image table unavailable")),
        ),
        patch(
            "src.tools.properties.tools.index_property",
            new=AsyncMock(return_value=True),
        ),
    ):
        result = await _create_property(payload)

    assert result["status"] == "partial_success"
    assert result["property_id"] == "new-prop-uuid"
    assert result["images_attached"] is False
    assert result["index_status"] == "indexed"
    assert any("image gallery could not be attached" in warning for warning in result["warnings"])
    assert "some follow-up work did not complete" in result["message"]


@pytest.mark.asyncio
async def test_create_property_reports_partial_success_when_indexing_fails():
    fake_property = {"id": "new-prop-uuid", "title": "Test Property"}
    with (
        patch(
            "src.tools.properties.tools.db.upsert_property",
            new=AsyncMock(return_value=fake_property),
        ),
        patch(
            "src.tools.properties.tools.index_property",
            new=AsyncMock(return_value=False),
        ),
    ):
        result = await _create_property(property_payload())

    assert result["status"] == "partial_success"
    assert result["property_id"] == "new-prop-uuid"
    assert result["index_status"] == "not_indexed"
    assert any("semantic search indexing did not complete" in warning for warning in result["warnings"])
    assert "is searchable" not in result["message"]


@pytest.mark.asyncio
async def test_create_property_rejects_invalid_listing_input():
    with pytest.raises(Exception):
        property_payload(price=-100)


def test_create_property_staff_authorization_uses_runtime_context():
    assert _is_staff_actor({"actor_role": "staff"}) is True
    assert _is_staff_actor({"actor_role": "customer"}) is False
    assert _is_staff_actor({}) is False
    assert _is_staff_actor(None) is False


def test_create_property_is_native_tool_with_no_model_supplied_actor_role():
    from langchain_core.tools import BaseTool

    assert isinstance(create_property, BaseTool)
    assert "runtime" not in create_property.args_schema.model_fields
    assert "actor_role" not in create_property.args_schema.model_fields
    assert "title" in create_property.args_schema.model_fields
