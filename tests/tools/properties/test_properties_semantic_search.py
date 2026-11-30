"""Tests for the native semantic_search_properties LangChain tool."""

from unittest.mock import AsyncMock, patch

import pytest
from pydantic import ValidationError

from src.tools.properties.schemas import SemanticSearchSchema
from src.tools.properties.tools import semantic_search_properties


@pytest.mark.asyncio
async def test_semantic_search_properties_returns_validated_results():
    fake_results = [
        {
            "id": "prop_v1",
            "title": "Karen Sanctuary Villa",
            "price": 45000000,
            "score": 0.89,
        }
    ]
    with patch(
        "src.tools.properties.tools.semantic_search",
        new=AsyncMock(return_value=fake_results),
    ):
        result = await semantic_search_properties.ainvoke(
            {"query": "Serene family villa with pool in Karen"}
        )

    assert result["total"] == 1
    assert result["query"] == "Serene family villa with pool in Karen"
    assert result["results"][0]["id"] == "prop_v1"
    assert result["results"][0]["price"] == "45000000"
    assert result["results"][0]["score"] == 0.89
    assert "message" not in result


@pytest.mark.asyncio
async def test_semantic_search_properties_returns_empty_results_for_no_matches():
    with patch(
        "src.tools.properties.tools.semantic_search",
        new=AsyncMock(return_value=[]),
    ):
        result = await semantic_search_properties.ainvoke(
            {"query": "A quiet family home near schools"}
        )

    assert result["total"] == 0
    assert result["results"] == []
    assert result["query"] == "A quiet family home near schools"
    assert "No properties matched" in result["message"]


@pytest.mark.asyncio
async def test_semantic_search_properties_propagates_embedding_or_vector_store_errors():
    with patch(
        "src.tools.properties.tools.semantic_search",
        new=AsyncMock(side_effect=RuntimeError("Qdrant unavailable")),
    ):
        with pytest.raises(RuntimeError, match="Qdrant unavailable"):
            await semantic_search_properties.ainvoke(
                {"query": "A quiet family home near schools"}
            )


@pytest.mark.asyncio
async def test_semantic_search_properties_rejects_malformed_vector_payloads():
    malformed_results = [
        {"id": "prop_v1", "title": "Missing price", "score": 0.89}
    ]
    with patch(
        "src.tools.properties.tools.semantic_search",
        new=AsyncMock(return_value=malformed_results),
    ):
        with pytest.raises(ValidationError):
            await semantic_search_properties.ainvoke(
                {"query": "A quiet family home near schools"}
            )


def test_semantic_search_schema_rejects_inverted_price_range():
    with pytest.raises(ValidationError):
        SemanticSearchSchema(
            query="A quiet family home",
            min_price=2_000_000,
            max_price=1_000_000,
        )


@pytest.mark.asyncio
async def test_semantic_search_properties_passes_structured_filters_to_qdrant():
    with patch(
        "src.tools.properties.tools.semantic_search",
        new=AsyncMock(return_value=[]),
    ) as semantic_search:
        await semantic_search_properties.ainvoke(
            {
                "query": "A spacious villa close to schools",
                "limit": 7,
                "min_price": 10_000_000,
                "max_price": 40_000_000,
                "location": "Karen",
                "city": "Nairobi",
                "property_type": "villa",
                "listing_type": "sale",
                "price_period": "one_time",
                "bedrooms": 4,
                "country": "Kenya",
            }
        )

    semantic_search.assert_awaited_once_with(
        query="A spacious villa close to schools",
        limit=7,
        price_min=10_000_000,
        price_max=40_000_000,
        city="Nairobi",
        location="Karen",
        property_type="villa",
        listing_type="sale",
        price_period="one_time",
        property_subtype=None,
        town=None,
        country="Kenya",
        bedrooms=4,
    )
