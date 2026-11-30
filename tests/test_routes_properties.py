"""Tests for the authenticated property creation route."""

from unittest.mock import AsyncMock, patch

import pytest

from src.routes.properties import api_create_property
from src.tools.properties.schemas import CreatePropertySchema, PropertyType, ListingType


def property_payload(**overrides):
    values = {
        "title": "Test Property",
        "description": "A beautiful apartment in the heart of the city.",
        "property_type": PropertyType.apartment,
        "listing_type": ListingType.sale,
        "price": "15000000.10",
        "location": "Westlands",
    }
    values.update(overrides)
    return CreatePropertySchema(**values)


@pytest.mark.asyncio
async def test_api_create_property_serializes_decimal_and_reports_index_failure():
    with (
        patch(
            "src.routes.properties.db.upsert_property",
            new=AsyncMock(return_value={"id": "property-123"}),
        ) as upsert_property,
        patch(
            "src.routes.properties.index_property",
            new=AsyncMock(return_value=False),
        ),
    ):
        result = await api_create_property(property_payload())

    upserted_data = upsert_property.await_args.args[0]
    assert upserted_data["price"] == "15000000.10"
    assert result["id"] == "property-123"
    assert result["status"] == "created_with_warnings"
    assert result["index_status"] == "not_indexed"
    assert result["images_attached"] is None
    assert any("semantic search indexing did not complete" in warning for warning in result["warnings"])


@pytest.mark.asyncio
async def test_api_create_property_reports_image_failure_without_hiding_saved_row():
    payload = property_payload(images=[{"url": "https://example.com/property.jpg"}])
    with (
        patch(
            "src.routes.properties.db.upsert_property",
            new=AsyncMock(return_value={"id": "property-123"}),
        ),
        patch(
            "src.routes.properties.db.add_property_images",
            new=AsyncMock(side_effect=RuntimeError("image store unavailable")),
        ),
        patch(
            "src.routes.properties.index_property",
            new=AsyncMock(return_value=True),
        ),
    ):
        result = await api_create_property(payload)

    assert result["id"] == "property-123"
    assert result["status"] == "created_with_warnings"
    assert result["images_attached"] is False
    assert result["index_status"] == "indexed"
    assert any("image gallery could not be attached" in warning for warning in result["warnings"])
