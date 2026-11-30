"""Tests for the native compare_properties LangChain tool."""

from unittest.mock import AsyncMock, patch

import pytest
from pydantic import ValidationError

from src.tools.properties.schemas import ComparePropertiesSchema
from src.tools.properties.tools import compare_properties


@pytest.mark.asyncio
async def test_compare_properties_success_uses_decimal_money():
    payload = ComparePropertiesSchema(property_ids=["p1", "p2"])
    p1 = {
        "id": "p1",
        "title": "House 1",
        "price": 10_000_000,
        "bedrooms": 3,
        "bathrooms": 2,
        "square_meters": 150,
        "amenities": ["garden", "gated", "gym"],
        "property_type": "house",
        "listing_type": "sale",
    }
    p2 = {
        "id": "p2",
        "title": "House 2",
        "price": 20_000_000,
        "bedrooms": 4,
        "bathrooms": 3,
        "square_meters": 200,
        "amenities": ["pool", "garden", "pet_allowed"],
        "property_type": "villa",
        "listing_type": "sale",
    }

    async def fake_get(property_id):
        return {"p1": p1, "p2": p2}[property_id]

    with patch(
        "src.tools.properties.tools.db.get_property_by_id",
        new=AsyncMock(side_effect=fake_get),
    ):
        result = await compare_properties.ainvoke(
            payload.model_dump(mode="json")
        )

    assert result["status"] == "success"
    assert result["compared"] == 2
    assert result["missing_ids"] == []
    assert len(result["properties"]) == 2
    assert result["properties"][0]["price"] == "10000000"
    assert result["properties"][0]["price_per_sqm"] == "66666.67"
    assert result["properties"][1]["price_per_sqm"] == "100000.00"
    assert result["analysis"]["best_value"]["title"] == "House 1"
    assert result["analysis"]["best_value"]["price_per_sqm"] == "66666.67"
    assert result["analysis"]["most_spacious"]["title"] == "House 2"
    assert result["analysis"]["most_spacious"]["square_meters"] == "200"
    assert "garden" in result["analysis"]["common_amenities"]
    assert result["analysis"]["unique_amenities"]["House 1"] == ["gated", "gym"]
    assert result["analysis"]["unique_amenities"]["House 2"] == ["pet_allowed", "pool"]


@pytest.mark.asyncio
async def test_compare_properties_reports_insufficient_matches():
    payload = ComparePropertiesSchema(property_ids=["p1", "pX"])
    property_row = {
        "id": "p1",
        "title": "House 1",
        "price": 10_000_000,
        "bedrooms": 3,
        "bathrooms": 2,
        "square_meters": 150,
        "amenities": ["garden"],
        "property_type": "house",
        "listing_type": "sale",
    }

    async def fake_get(property_id):
        return property_row if property_id == "p1" else None

    with patch(
        "src.tools.properties.tools.db.get_property_by_id",
        new=AsyncMock(side_effect=fake_get),
    ):
        result = await compare_properties.ainvoke(
            payload.model_dump(mode="json")
        )

    assert result["status"] == "insufficient_matches"
    assert result["compared"] == 1
    assert result["missing_ids"] == ["pX"]
    assert result["properties"][0]["id"] == "p1"
    assert "At least 2 valid properties" in result["message"]
    assert "analysis" not in result


@pytest.mark.asyncio
async def test_compare_properties_reports_when_no_ids_are_found():
    with patch(
        "src.tools.properties.tools.db.get_property_by_id",
        new=AsyncMock(return_value=None),
    ):
        result = await compare_properties.ainvoke({"property_ids": ["p1", "p2"]})

    assert result["status"] == "not_found"
    assert result["compared"] == 0
    assert result["missing_ids"] == ["p1", "p2"]
    assert result["properties"] == []
    assert "analysis" not in result


@pytest.mark.asyncio
async def test_compare_properties_propagates_database_errors():
    with patch(
        "src.tools.properties.tools.db.get_property_by_id",
        new=AsyncMock(side_effect=RuntimeError("database unavailable")),
    ):
        with pytest.raises(RuntimeError, match="database unavailable"):
            await compare_properties.ainvoke({"property_ids": ["p1", "p2"]})


@pytest.mark.asyncio
async def test_compare_properties_rejects_malformed_database_rows():
    malformed_property = {"id": "p1", "title": "Property without price"}
    with patch(
        "src.tools.properties.tools.db.get_property_by_id",
        new=AsyncMock(return_value=malformed_property),
    ):
        with pytest.raises(ValidationError):
            await compare_properties.ainvoke({"property_ids": ["p1", "p2"]})


def test_compare_properties_rejects_duplicate_ids():
    with pytest.raises(ValidationError, match="must be unique"):
        ComparePropertiesSchema(property_ids=["p1", "p1"])


def test_compare_properties_rejects_blank_ids():
    with pytest.raises(ValidationError, match="must not contain blank"):
        ComparePropertiesSchema(property_ids=["p1", "   "])
