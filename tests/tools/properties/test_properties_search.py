"""Tests for the native search_properties LangChain tool."""

from unittest.mock import AsyncMock, patch

import pytest
from pydantic import ValidationError

from src.tools.properties.schemas import PropertyType, SearchPropertiesSchema
from src.tools.properties.tools import search_properties


@pytest.mark.asyncio
async def test_search_properties_returns_validated_matches():
    payload = SearchPropertiesSchema(property_type=PropertyType.apartment)
    fake_properties = [
        {
            "id": "prop_1",
            "title": "2BR Apartment",
            "price": 8500000,
            "property_type": "apartment",
        }
    ]

    with patch(
        "src.tools.properties.tools.db.search_properties_advanced",
        new=AsyncMock(return_value=fake_properties),
    ):
        result = await search_properties.ainvoke(payload.model_dump(mode="json"))

    assert result["total"] == 1
    assert result["limit"] == payload.limit
    assert len(result["results"]) == 1
    assert result["results"][0]["title"] == "2BR Apartment"
    assert result["results"][0]["price"] == "8500000"


@pytest.mark.asyncio
async def test_search_properties_returns_empty_page_for_no_matches():
    with patch(
        "src.tools.properties.tools.db.search_properties_advanced",
        new=AsyncMock(return_value=[]),
    ):
        result = await search_properties.ainvoke({})

    assert result["total"] == 0
    assert result["results"] == []


@pytest.mark.asyncio
async def test_search_properties_propagates_database_errors():
    with patch(
        "src.tools.properties.tools.db.search_properties_advanced",
        new=AsyncMock(side_effect=RuntimeError("database unavailable")),
    ):
        with pytest.raises(RuntimeError, match="database unavailable"):
            await search_properties.ainvoke({})


@pytest.mark.asyncio
async def test_search_properties_rejects_malformed_database_rows():
    malformed_properties = [{"id": "prop_1", "title": "Missing price"}]

    with patch(
        "src.tools.properties.tools.db.search_properties_advanced",
        new=AsyncMock(return_value=malformed_properties),
    ):
        with pytest.raises(ValidationError):
            await search_properties.ainvoke({})
