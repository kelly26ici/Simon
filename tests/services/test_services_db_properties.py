"""Tests for property query database methods in src/services/db.py."""

import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from src.services.db import db


@pytest.mark.asyncio
async def test_get_property_by_id_when_no_client():
    with patch.object(db, "client", None):
        res = await db.get_property_by_id("prop_123")
        assert res is None


@pytest.mark.asyncio
async def test_search_properties_when_no_client():
    with patch.object(db, "client", None):
        res = await db.search_properties(property_type="apartment")
        assert res == []



@pytest.mark.asyncio
async def test_search_properties_advanced_without_client_raises():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            await db.search_properties_advanced()


@pytest.mark.asyncio
async def test_search_properties_advanced_propagates_query_errors():
    with (
        patch.object(db, "client", MagicMock()),
        patch.object(
            db,
            "_run_sync",
            new=AsyncMock(side_effect=RuntimeError("database unavailable")),
        ),
    ):
        with pytest.raises(RuntimeError, match="database unavailable"):
            await db.search_properties_advanced()


def test_property_image_batch_without_client_raises():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            db._sync_get_property_images_batch(["prop_123"])


def test_property_image_batch_query_errors_propagate():
    query = MagicMock()
    query.select.return_value.in_.return_value.order.return_value.order.return_value.execute.side_effect = (
        RuntimeError("property image query unavailable")
    )
    client = MagicMock()
    client.table.return_value = query

    with patch.object(db, "client", client):
        with pytest.raises(RuntimeError, match="property image query unavailable"):
            db._sync_get_property_images_batch(["prop_123"])
