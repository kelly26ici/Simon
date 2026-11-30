"""Tests for schedule viewing tools in src/tools/schedule_meeting.py."""

import pytest
from unittest.mock import AsyncMock, patch
from src.tools.schedule_meeting import (
    schedule_property_viewing,
    _get_my_scheduled_viewings,
    cancel_property_viewing,
    ScheduleViewingSchema,
    CancelViewingSchema,
)


@pytest.mark.asyncio
async def test_schedule_property_viewing_success():
    payload = ScheduleViewingSchema(
        customer_phone="254700000000",
        customer_name="John Doe",
        preferred_date_time="2026-09-01 14:00",
        property_id="prop_123",
    )
    fake_viewing = {
        "id": "view_abc123",
        "property_id": "prop_123",
        "customer_phone": "254700000000",
        "viewing_date": "2026-09-01 14:00",
        "status": "confirmed",
    }
    fake_property = {"title": "Karen Villa", "agent_id": "agent-1"}
    fake_agent = {
        "id": "agent-1",
        "first_name": "James",
        "last_name": "Maina",
        "phone": "0711223344",
        "email": "james@example.com",
        "agency_name": "Realtors Round Tables",
    }
    with patch("src.tools.schedule_meeting.db.create_scheduled_viewing", new=AsyncMock(return_value=fake_viewing)), \
         patch("src.tools.schedule_meeting.db.get_property_by_id", new=AsyncMock(return_value=fake_property)), \
         patch("src.tools.schedule_meeting.db.get_agent", new=AsyncMock(return_value=fake_agent)), \
         patch("src.tools.schedule_meeting.db.upsert_customer_profile", new=AsyncMock(return_value={"whatsapp_id": "254700000000"})):
        res = await schedule_property_viewing(payload)
        assert res["status"] == "confirmed"
        assert res["booking_id"] == "view_abc123"
        assert "customer_phone" not in res
        assert res["profile_update_status"] == "updated"
        assert res["warnings"] == []


@pytest.mark.asyncio
async def test_get_my_scheduled_viewings():
    fake_list = [{"id": "v1", "viewing_date": "2026-09-01"}]
    with patch("src.tools.schedule_meeting.db.get_customer_viewings", new=AsyncMock(return_value=fake_list)):
        res = await _get_my_scheduled_viewings("254700000000")
        assert res["total"] == 1
        assert len(res["viewings"]) == 1
        assert "customer_phone" not in res


@pytest.mark.asyncio
async def test_cancel_property_viewing():
    payload = CancelViewingSchema(viewing_id="v1", customer_phone="254700000000")
    with patch("src.tools.schedule_meeting.db.cancel_scheduled_viewing", new=AsyncMock(return_value=True)):
        res = await cancel_property_viewing(payload)
        assert res["status"] == "success"



@pytest.mark.asyncio
async def test_viewing_booking_remains_confirmed_when_profile_enrichment_fails():
    payload = ScheduleViewingSchema(
        customer_phone="254700000000",
        customer_name="John Doe",
        preferred_date_time="2026-09-01 14:00",
        property_id="prop_123",
    )
    fake_viewing = {"id": "view_abc123", "status": "confirmed"}
    with (
        patch(
            "src.tools.schedule_meeting.db.create_scheduled_viewing",
            new=AsyncMock(return_value=fake_viewing),
        ) as create_viewing,
        patch(
            "src.tools.schedule_meeting.db.get_property_by_id",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "src.tools.schedule_meeting.db.upsert_customer_profile",
            new=AsyncMock(side_effect=RuntimeError("profile store unavailable")),
        ),
    ):
        result = await schedule_property_viewing(payload)

    assert result["status"] == "confirmed"
    assert result["booking_id"] == "view_abc123"
    assert result["profile_update_status"] == "failed"
    assert result["warnings"] == [
        "The viewing was booked, but the preferred name was not saved to the customer profile."
    ]
    create_viewing.assert_awaited_once()



@pytest.mark.asyncio
async def test_schedule_property_viewing_rejects_response_without_persisted_booking_id():
    payload = ScheduleViewingSchema(
        customer_phone="254700000000",
        customer_name="John Doe",
        preferred_date_time="2026-09-01 14:00",
        property_id="prop_123",
    )
    with (
        patch(
            "src.tools.schedule_meeting.db.get_property_by_id",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "src.tools.schedule_meeting.db.create_scheduled_viewing",
            new=AsyncMock(return_value={"status": "error"}),
        ),
        patch(
            "src.tools.schedule_meeting.db.upsert_customer_profile",
            new=AsyncMock(),
        ) as upsert_profile,
    ):
        with pytest.raises(RuntimeError, match="no persisted booking ID"):
            await schedule_property_viewing(payload)

    upsert_profile.assert_not_awaited()


@pytest.mark.asyncio
async def test_schedule_property_viewing_propagates_booking_insert_errors():
    payload = ScheduleViewingSchema(
        customer_phone="254700000000",
        customer_name="John Doe",
        preferred_date_time="2026-09-01 14:00",
        property_id="prop_123",
    )
    with (
        patch(
            "src.tools.schedule_meeting.db.get_property_by_id",
            new=AsyncMock(return_value=None),
        ),
        patch(
            "src.tools.schedule_meeting.db.create_scheduled_viewing",
            new=AsyncMock(side_effect=RuntimeError("booking database unavailable")),
        ),
        patch(
            "src.tools.schedule_meeting.db.upsert_customer_profile",
            new=AsyncMock(),
        ) as upsert_profile,
    ):
        with pytest.raises(RuntimeError, match="booking database unavailable"):
            await schedule_property_viewing(payload)

    upsert_profile.assert_not_awaited()
