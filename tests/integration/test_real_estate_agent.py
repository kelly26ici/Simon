# tests/test_real_estate_agent.py
"""
Tests for Simon Real Estate Agent Tools and Workflows.
"""

import pytest
from decimal import Decimal
from langchain_core.tools import BaseTool
from unittest.mock import AsyncMock, patch, MagicMock

import src.tools  # noqa: F401
from src.tools.registry import registry
from src.tools.schedule_meeting import (
    ScheduleViewingSchema,
    CancelViewingSchema,
    schedule_property_viewing,
    get_my_scheduled_viewings,
    _get_my_scheduled_viewings,
    cancel_property_viewing,
)
from src.tools.finance import MortgageCalculatorSchema, calculate_mortgage
from src.tools.properties.schemas import GetPropertyDetailsSchema
from src.tools.properties.tools import get_property_details, search_properties, semantic_search_properties, compare_properties
from src.tools.properties.create_tool import create_property
from src.tools.memory.tools import save_customer_fact, get_customer_preferences, check_payment_history, search_past_conversations, _get_customer_preferences
from src.messages.chats.text_handler import _build_customer_context_string
from src.services.llm import _build_openai_messages


from src.tools.support import ContactSupportSchema, get_support_contact
from src.tools.tavily import web_search


@pytest.mark.asyncio
async def test_tool_registry_contains_real_estate_tools():
    names = registry.get_registered_tool_names()
    assert "search_properties" not in names
    assert isinstance(search_properties, BaseTool)
    assert "semantic_search_properties" not in names
    assert isinstance(semantic_search_properties, BaseTool)
    assert "get_property_details" not in names
    assert isinstance(get_property_details, BaseTool)
    assert "schedule_property_viewing" in names
    assert "get_my_scheduled_viewings" not in names
    assert isinstance(get_my_scheduled_viewings, BaseTool)
    assert "cancel_property_viewing" in names
    assert "calculate_mortgage" not in names
    assert isinstance(calculate_mortgage, BaseTool)
    assert "save_customer_fact" not in names
    assert isinstance(save_customer_fact, BaseTool)
    assert "get_customer_preferences" not in names
    assert isinstance(get_customer_preferences, BaseTool)
    assert "check_payment_history" not in names
    assert isinstance(check_payment_history, BaseTool)
    assert "search_past_conversations" not in names
    assert isinstance(search_past_conversations, BaseTool)
    assert "get_support_contact" not in names
    assert isinstance(get_support_contact, BaseTool)
    assert "compare_properties" not in names
    assert isinstance(compare_properties, BaseTool)
    assert "create_property" not in names
    assert isinstance(create_property, BaseTool)
    assert "web_search" not in names
    assert isinstance(web_search, BaseTool)

    from src.services.agent import _registered_tools

    agent_tools = _registered_tools()
    assert any(tool.name == "calculate_mortgage" for tool in agent_tools)
    assert any(tool.name == "get_support_contact" for tool in agent_tools)
    assert any(tool.name == "web_search" for tool in agent_tools)
    assert any(tool.name == "get_property_details" for tool in agent_tools)
    assert any(tool.name == "search_properties" for tool in agent_tools)
    assert any(tool.name == "semantic_search_properties" for tool in agent_tools)
    assert any(tool.name == "compare_properties" for tool in agent_tools)
    assert any(tool.name == "create_property" for tool in agent_tools)
    assert any(tool.name == "save_customer_fact" for tool in agent_tools)
    assert any(tool.name == "get_customer_preferences" for tool in agent_tools)
    assert any(tool.name == "check_payment_history" for tool in agent_tools)
    assert any(tool.name == "search_past_conversations" for tool in agent_tools)
    assert any(tool.name == "get_my_scheduled_viewings" for tool in agent_tools)


@pytest.mark.asyncio
async def test_get_support_contact():
    # Test general executive contact
    res = await get_support_contact.ainvoke(ContactSupportSchema(inquiry_topic="general inquiry").model_dump(mode="json"))
    assert res["status"] == "success"
    assert res["company"] == "Realtors Round Tables"
    assert res["website"] == "https://realtorsroundtables.co.ke"
    assert res["customer_service_executive"]["name"] == "Simon"
    assert res["customer_service_executive"]["phone"] == "0701454854"
    assert "https://wa.me/254701454854" in res["customer_service_executive"]["whatsapp_link"]

    # Test with property id
    fake_prop = {"id": "prop-999", "title": "Riverside Green Duplex", "agent_id": "agent-1"}
    fake_agent = {
        "id": "agent-1",
        "first_name": "David",
        "last_name": "Mwangi",
        "phone": "0701234567",
        "email": "david@realtorsroundtables.co.ke",
        "agency_name": "Realtors Round Tables",
    }
    with patch("src.tools.support.db.get_property_by_id", new=AsyncMock(return_value=fake_prop)), \
         patch("src.tools.support.db.get_agent", new=AsyncMock(return_value=fake_agent)):
        prop_res = await get_support_contact.ainvoke(ContactSupportSchema(property_id="prop-999").model_dump(mode="json"))
        assert prop_res["status"] == "success"
        assert "listing_agent" in prop_res
        assert prop_res["listing_agent"]["name"] == "David Mwangi"
        assert prop_res["listing_agent"]["phone"] == "0701234567"
        assert "https://wa.me/254701234567" in prop_res["listing_agent"]["whatsapp_link"]


@pytest.mark.asyncio
async def test_calculate_mortgage():
    payload = MortgageCalculatorSchema(
        property_price=Decimal("20000000.00"),
        down_payment_percentage=Decimal("20.00"),
        interest_rate_annual=Decimal("13.50"),
        loan_term_years=20,
    )
    result = await calculate_mortgage.ainvoke(payload.model_dump(mode="json"))
    assert result["currency"] == "KES"
    assert Decimal(result["down_payment"]["amount"]) == Decimal("4000000.00")
    assert Decimal(result["loan_details"]["principal_loan_amount"]) == Decimal("16000000.00")
    assert Decimal(result["loan_details"]["estimated_monthly_payment"]) > Decimal("0")
    assert Decimal(result["estimated_acquisition_costs"]["stamp_duty_4pct"]) == Decimal("800000.00")
    assert Decimal(result["affordability"]["recommended_min_gross_monthly_income"]) > Decimal("0")


@pytest.mark.asyncio
async def test_schedule_and_get_viewing():
    fake_prop = {
        "id": "prop-123",
        "title": "Rhapta Heights Luxury Penthouse",
        "location": "Westlands",
        "agent_id": "agent-1",
    }
    fake_agent = {
        "id": "agent-1",
        "first_name": "Kevin",
        "last_name": "Mutua",
        "phone": "+254 722 890 123",
        "email": "kevin@realtorsroundtables.co.ke",
        "agency_name": "Realtors Round Tables",
    }
    with patch("src.tools.schedule_meeting.db") as mock_db:
        mock_db.get_property_by_id = AsyncMock(return_value=fake_prop)
        mock_db.get_agent = AsyncMock(return_value=fake_agent)
        mock_db.create_scheduled_viewing = AsyncMock(return_value={
            "id": "viewing-uuid-1",
            "status": "confirmed",
        })
        mock_db.upsert_customer_profile = AsyncMock(return_value={})

        payload = ScheduleViewingSchema(
            property_id="prop-123",
            customer_phone="254706716616",
            customer_name="Rex Kelly",
            preferred_date_time="2026-08-22 14:00",
            duration_minutes=45,
            notes="Client is looking for immediate occupancy",
        )
        result = await schedule_property_viewing(payload)
        assert result["status"] == "confirmed"
        assert result["booking_id"] == "viewing-uuid-1"
        assert result["assigned_agent"]["name"] == "Kevin Mutua"
        assert result["location"] == "Westlands"

        mock_db.get_customer_viewings = AsyncMock(return_value=[
            {"id": "viewing-uuid-1", "status": "confirmed", "viewing_date": "2026-08-22 14:00"}
        ])
        get_res = await _get_my_scheduled_viewings("254706716616")
        assert get_res["total"] == 1
        assert len(get_res["viewings"]) == 1

        mock_db.cancel_scheduled_viewing = AsyncMock(return_value=True)
        cancel_res = await cancel_property_viewing(CancelViewingSchema(viewing_id="viewing-uuid-1", customer_phone="254706716616"))
        assert cancel_res["status"] == "success"


@pytest.mark.asyncio
async def test_get_property_details():
    full = {
        "id": "prop-456",
        "title": "Karen Brooks 5-Bedroom Luxury Villa",
        "description": "Spectacular 5-bedroom villa with pool",
        "price": 95000000,
        "currency": "KES",
        "bedrooms": 5,
        "bathrooms": 6,
        "location": "Karen",
        "city": "Nairobi",
        "property_type": "house",
        "property_subtype": "bungalow",
        "listing_type": "sale",
        "price_period": "one_time",
        "square_meters": 450,
        "lot_size_sqm": 1200,
        "amenities": ["swimming_pool", "garden"],
        "agent_id": "agent-1",
        "images": [{"id": "img1", "url": "https://example.com/photo1.jpg", "sort_order": 0, "is_featured": True}],
        "agent": {"id": "agent-1", "first_name": "Grace", "last_name": "Nyambura",
                  "phone": "0701454854", "email": "grace@realtorsroundtables.co.ke",
                  "agency_name": "Realtors Round Tables"},
    }
    with patch("src.tools.properties.tools.db.get_property_full", new=AsyncMock(return_value=full)):
        payload = GetPropertyDetailsSchema(property_id="prop-456")
        res = await get_property_details.ainvoke(payload.model_dump(mode="json"))
        assert res["status"] == "success"
        assert res["property"]["title"] == "Karen Brooks 5-Bedroom Luxury Villa"
        assert res["property"]["price"] == "95000000"
        assert res["property"]["listing_agent"]["name"] == "Grace Nyambura"


@pytest.mark.asyncio
async def test_get_customer_preferences():
    with patch("src.tools.memory.tools.db") as mock_db:
        mock_db.get_customer_profile = AsyncMock(return_value={
            "whatsapp_id": "254706716616",
            "preferred_name": "Rex Kelly",
            "budget_range": "KES 20M - 40M",
            "preferred_area": "Westlands & Kilimani",
        })
        res = await _get_customer_preferences("254706716616")
        assert res["status"] == "success"
        assert res["profile"]["preferred_name"] == "Rex Kelly"


@pytest.mark.asyncio
async def test_customer_context_building():
    with patch("src.messages.chats.text_handler.db") as mock_db:
        mock_db.get_customer_profile = AsyncMock(return_value={
            "whatsapp_id": "254706716616",
            "preferred_name": "Rex Kelly",
            "budget_range": "KES 20M - 40M",
            "preferred_area": "Westlands & Kilimani",
            "metadata": {"property_type": "Penthouse"},
        })
        mock_db.get_customer_viewings = AsyncMock(return_value=[
            {"id": "12345678-abcd", "viewing_date": "2026-08-22 14:00", "status": "confirmed"}
        ])

        ctx_str = await _build_customer_context_string("254706716616")
        assert "Customer identity is resolved server-side" in ctx_str
        assert "254706716616" not in ctx_str
        assert "Rex Kelly" in ctx_str
        assert "KES 20M - 40M" in ctx_str
        assert "Westlands & Kilimani" in ctx_str
        assert "2026-08-22 14:00" in ctx_str

        msgs = _build_openai_messages([{"role": "user", "content": "Show me penthouses"}], customer_context=ctx_str)
        assert len(msgs) == 2
        assert msgs[0]["role"] == "system"
        assert "CURRENT CONVERSATION CONTEXT" in msgs[0]["content"]
        assert "Rex Kelly" in msgs[0]["content"]


def test_customer_read_tool_schemas_never_expose_phone_numbers():
    from src.tools.runtime_context import EmptyToolInput

    for customer_read_tool in (
        get_customer_preferences,
        check_payment_history,
        get_my_scheduled_viewings,
    ):
        assert customer_read_tool.tool_call_schema.model_fields == EmptyToolInput.model_fields

    assert set(search_past_conversations.tool_call_schema.model_fields) == {"limit", "offset"}
    assert "phone_number" not in search_past_conversations.tool_call_schema.model_fields
    assert "customer_phone" not in search_past_conversations.tool_call_schema.model_fields
