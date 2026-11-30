"""Tests for get_property_details tool in src/tools/properties/tools.py."""

import pytest
from unittest.mock import AsyncMock, patch
from src.tools.properties.tools import get_property_details
from src.tools.properties.schemas import GetPropertyDetailsSchema


@pytest.mark.asyncio
async def test_get_property_details_not_found():
    payload = GetPropertyDetailsSchema(property_id="prop_none")
    with patch("src.tools.properties.tools.db.get_property_full", new=AsyncMock(return_value=None)):
        res = await get_property_details.ainvoke(payload.model_dump(mode="json"))
        assert res["status"] == "not_found"
        assert res["property_id"] == "prop_none"
        assert "error" in res


@pytest.mark.asyncio
async def test_get_property_details_returns_full_profile():
    payload = GetPropertyDetailsSchema(property_id="prop_1")
    fake_full = {
        "id": "prop_1",
        "title": "Kitengela Royal Finesse House",
        "description": "Five bedroom house for sale",
        "property_type": "house",
        "property_subtype": "bungalow",
        "listing_type": "sale",
        "price_period": "one_time",
        "price": 17000000,
        "currency": "KES",
        "bedrooms": 5,
        "bathrooms": 4,
        "square_meters": 259,
        "lot_size_sqm": 400,
        "location": "Kitengela",
        "address": "12 Parliament Rd",
        "town": "Kitengela",
        "city": "Nairobi",
        "county": "Kajiado",
        "country": "Kenya",
        "amenities": ["garden", "security", "parking"],
        "furnished": False,
        "images": [
            {"id": "img1", "url": "https://example.com/1.jpg", "sort_order": 0, "is_featured": True},
            {"id": "img2", "url": "https://example.com/2.jpg", "sort_order": 1, "is_featured": False},
        ],
        "agent_id": "agent-1",
        "agent": {"id": "agent-1", "first_name": "Faith", "last_name": "Wanjiku",
                  "phone": "+254 712 345 678", "email": "faith@realestate.co.ke",
                  "agency_name": "Realtors Round Tables"},
    }
    allowed = {
        "id", "title", "description", "property_type", "property_subtype",
        "listing_type", "price_period", "price", "currency", "price_per_sqm",
        "bedrooms", "bathrooms", "square_meters", "lot_size_sqm", "plot_dimensions",
        "land_size_raw", "year_built", "floor_number", "total_floors",
        "location", "address", "town", "city", "county", "country",
        "latitude", "longitude", "amenities", "furnished", "images", "featured_image",
        "video_url", "agent_id", "listing_agent", "customer_service_executive",
    }
    with patch("src.tools.properties.tools.db.get_property_full", new=AsyncMock(return_value=fake_full)):
        res = await get_property_details.ainvoke(payload.model_dump(mode="json"))
        assert res["status"] == "success"
        prop = res["property"]
        # The output must be confined to the new model's vocabulary.
        assert set(prop.keys()).issubset(allowed), set(prop.keys()) - allowed
        assert prop["property_subtype"] == "bungalow"
        assert prop["price_period"] == "one_time"
        assert prop["price"] == "17000000"
        assert prop["featured_image"] == "https://example.com/1.jpg"
        assert prop["listing_agent"]["name"] == "Faith Wanjiku"
        assert prop["listing_agent"]["phone"] == "+254 712 345 678"
        assert prop["listing_agent"]["email"] == "faith@realestate.co.ke"
        assert prop["customer_service_executive"]["name"] == "Simon"



@pytest.mark.asyncio
async def test_property_without_assigned_agent_does_not_use_company_contact_as_listing_agent():
    payload = GetPropertyDetailsSchema(property_id="prop_unassigned")
    property_row = {
        "id": "prop_unassigned",
        "title": "Unassigned Listing",
        "price": 1_500_000,
        "agent_id": None,
    }

    with patch(
        "src.tools.properties.tools.db.get_property_full",
        new=AsyncMock(return_value=property_row),
    ):
        result = await get_property_details.ainvoke(payload.model_dump(mode="json"))

    assert result["status"] == "success"
    assert result["property"]["listing_agent"]["status"] == "unassigned"
    assert result["property"]["listing_agent"]["phone"] is None
    assert result["property"]["listing_agent"]["whatsapp_link"] is None
    assert result["property"]["customer_service_executive"]["phone"] == "0701454854"
    assert result["property"]["price"] == "1500000"


@pytest.mark.asyncio
async def test_property_with_agent_id_but_missing_profile_is_reported():
    property_row = {
        "id": "prop_agent_missing",
        "title": "Listing With Missing Agent Profile",
        "price": 2_000_000,
        "agent_id": "agent-missing",
        "agent": None,
    }

    with patch(
        "src.tools.properties.tools.db.get_property_full",
        new=AsyncMock(return_value=property_row),
    ):
        result = await get_property_details.ainvoke(
            GetPropertyDetailsSchema(
                property_id="prop_agent_missing"
            ).model_dump(mode="json")
        )

    assert result["property"]["listing_agent"]["status"] == "profile_not_found"
    assert result["property"]["listing_agent"]["phone"] is None


@pytest.mark.asyncio
async def test_property_details_database_errors_are_not_hidden():
    with patch(
        "src.tools.properties.tools.db.get_property_full",
        new=AsyncMock(side_effect=RuntimeError("database unavailable")),
    ):
        with pytest.raises(RuntimeError, match="database unavailable"):
            await get_property_details.ainvoke({"property_id": "prop_1"})


def test_get_property_details_rejects_blank_property_id():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        GetPropertyDetailsSchema(property_id="   ")
