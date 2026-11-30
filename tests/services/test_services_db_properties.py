"""Tests for property query database methods in src/services/db.py."""

import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from src.services.db import db


@pytest.mark.asyncio
async def test_get_property_by_id_without_client_raises():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            await db.get_property_by_id("prop_123")


@pytest.mark.asyncio
async def test_search_properties_without_client_raises():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            await db.search_properties(property_type="apartment")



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



@pytest.mark.asyncio
async def test_get_property_images_returns_ordered_batch_result():
    expected_images = [{"id": "image-1", "url": "https://example.com/image.jpg"}]
    with patch.object(
        db,
        "_run_sync",
        new=AsyncMock(return_value={"prop_123": expected_images}),
    ) as run_sync:
        result = await db.get_property_images("prop_123")

    assert result == expected_images
    run_sync.assert_awaited_once_with(
        db._sync_get_property_images_batch,
        ["prop_123"],
    )



@pytest.mark.asyncio
async def test_get_property_by_id_returns_none_when_row_is_missing():
    from types import SimpleNamespace

    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.maybe_single.return_value.execute.return_value = (
        SimpleNamespace(data=None)
    )
    with patch.object(db, "client", client):
        result = await db.get_property_by_id("missing-property")

    assert result is None
    client.table.assert_called_once_with("properties")
    client.table.return_value.select.return_value.eq.return_value.maybe_single.assert_called_once()


@pytest.mark.asyncio
async def test_get_property_by_id_returns_existing_row():
    from types import SimpleNamespace

    property_row = {"id": "prop_123", "title": "Existing property"}
    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.maybe_single.return_value.execute.return_value = (
        SimpleNamespace(data=property_row)
    )
    with patch.object(db, "client", client):
        result = await db.get_property_by_id("prop_123")

    assert result == property_row


@pytest.mark.asyncio
async def test_get_property_by_id_propagates_database_errors():
    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.maybe_single.return_value.execute.side_effect = (
        RuntimeError("property query unavailable")
    )
    with patch.object(db, "client", client):
        with pytest.raises(RuntimeError, match="property query unavailable"):
            await db.get_property_by_id("prop_123")


@pytest.mark.asyncio
async def test_get_agent_without_id_returns_none():
    with patch.object(db, "client", None):
        assert await db.get_agent(None) is None


@pytest.mark.asyncio
async def test_get_agent_without_client_raises_for_requested_id():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            await db.get_agent("agent_123")


@pytest.mark.asyncio
async def test_get_agent_returns_none_when_profile_is_missing():
    from types import SimpleNamespace

    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.maybe_single.return_value.execute.return_value = (
        SimpleNamespace(data=None)
    )
    with patch.object(db, "client", client):
        result = await db.get_agent("missing-agent")

    assert result is None
    client.table.assert_called_once_with("agents")


@pytest.mark.asyncio
async def test_get_agent_propagates_database_errors():
    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.maybe_single.return_value.execute.side_effect = (
        RuntimeError("agent query unavailable")
    )
    with patch.object(db, "client", client):
        with pytest.raises(RuntimeError, match="agent query unavailable"):
            await db.get_agent("agent_123")


@pytest.mark.asyncio
async def test_get_property_full_returns_none_for_missing_property():
    with (
        patch.object(db, "get_property_by_id", new=AsyncMock(return_value=None)),
        patch.object(db, "get_property_images", new=AsyncMock()) as get_images,
    ):
        result = await db.get_property_full("missing-property")

    assert result is None
    get_images.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_property_full_propagates_listing_agent_lookup_errors():
    property_row = {
        "id": "prop_123",
        "title": "Property with listing agent",
        "agent_id": "agent_123",
    }
    with (
        patch.object(db, "get_property_by_id", new=AsyncMock(return_value=property_row)),
        patch.object(db, "get_property_images", new=AsyncMock(return_value=[])),
        patch.object(
            db,
            "get_agent",
            new=AsyncMock(side_effect=RuntimeError("agent database unavailable")),
        ),
    ):
        with pytest.raises(RuntimeError, match="agent database unavailable"):
            await db.get_property_full("prop_123")



@pytest.mark.asyncio
async def test_upsert_property_without_client_raises():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            await db.upsert_property({"title": "Test property"})


@pytest.mark.asyncio
async def test_upsert_property_propagates_query_errors():
    with (
        patch.object(db, "client", MagicMock()),
        patch.object(
            db,
            "_run_sync",
            new=AsyncMock(side_effect=RuntimeError("property write unavailable")),
        ),
    ):
        with pytest.raises(RuntimeError, match="property write unavailable"):
            await db.upsert_property({"title": "Test property"})


@pytest.mark.asyncio
async def test_add_property_images_returns_empty_only_when_no_images_requested():
    with patch.object(db, "client", None):
        assert await db.add_property_images("prop_123", []) == []


@pytest.mark.asyncio
async def test_add_property_images_without_client_raises_when_images_requested():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            await db.add_property_images("prop_123", [{"url": "https://example.com/1.jpg"}])


@pytest.mark.asyncio
async def test_add_property_images_propagates_query_errors():
    with (
        patch.object(db, "client", MagicMock()),
        patch.object(
            db,
            "_run_sync",
            new=AsyncMock(side_effect=RuntimeError("image write unavailable")),
        ),
    ):
        with pytest.raises(RuntimeError, match="image write unavailable"):
            await db.add_property_images(
                "prop_123",
                [{"url": "https://example.com/1.jpg"}],
            )


@pytest.mark.asyncio
async def test_upsert_agent_without_client_raises():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            await db.upsert_agent({"first_name": "Amina"})



@pytest.mark.asyncio
async def test_upsert_agent_raises_when_supabase_returns_no_row():
    client = MagicMock()
    client.table.return_value.insert.return_value.execute.return_value.data = []

    async def run_sync(callback, *args):
        return callback(*args)

    with (
        patch.object(db, "client", client),
        patch.object(db, "_run_sync", new=AsyncMock(side_effect=run_sync)),
    ):
        with pytest.raises(RuntimeError, match="agent upsert returned no row"):
            await db.upsert_agent({"first_name": "Amina"})


@pytest.mark.asyncio
async def test_upsert_property_raises_when_supabase_returns_no_row():
    client = MagicMock()
    client.table.return_value.upsert.return_value.execute.return_value.data = []

    async def run_sync(callback, *args):
        return callback(*args)

    with (
        patch.object(db, "client", client),
        patch.object(db, "_run_sync", new=AsyncMock(side_effect=run_sync)),
    ):
        with pytest.raises(RuntimeError, match="property upsert returned no row"):
            await db.upsert_property({"title": "Test property"})


@pytest.mark.asyncio
async def test_get_properties_by_ids_empty_input_returns_empty_without_client():
    with patch.object(db, "client", None):
        assert await db.get_properties_by_ids([]) == []


@pytest.mark.asyncio
async def test_get_properties_by_ids_without_client_raises_for_requested_ids():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            await db.get_properties_by_ids(["prop_123"])


@pytest.mark.asyncio
async def test_get_properties_by_ids_propagates_query_errors():
    with (
        patch.object(db, "client", MagicMock()),
        patch.object(
            db,
            "_run_sync",
            new=AsyncMock(side_effect=RuntimeError("properties-by-ID query unavailable")),
        ),
    ):
        with pytest.raises(RuntimeError, match="properties-by-ID query unavailable"):
            await db.get_properties_by_ids(["prop_123"])


@pytest.mark.asyncio
async def test_get_all_properties_without_client_raises():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            await db.get_all_properties()


@pytest.mark.asyncio
async def test_get_all_properties_returns_empty_for_no_rows():
    with (
        patch.object(db, "client", MagicMock()),
        patch.object(db, "_run_sync", new=AsyncMock(return_value=[])),
    ):
        assert await db.get_all_properties(limit=5) == []


@pytest.mark.asyncio
async def test_get_all_properties_propagates_query_errors():
    with (
        patch.object(db, "client", MagicMock()),
        patch.object(
            db,
            "_run_sync",
            new=AsyncMock(side_effect=RuntimeError("property listing query unavailable")),
        ),
    ):
        with pytest.raises(RuntimeError, match="property listing query unavailable"):
            await db.get_all_properties(limit=5)


@pytest.mark.asyncio
async def test_get_all_properties_validates_limit():
    with pytest.raises(ValueError, match="limit must not be negative"):
        await db.get_all_properties(limit=-1)


@pytest.mark.asyncio
async def test_search_properties_returns_empty_for_no_matches():
    with (
        patch.object(db, "client", MagicMock()),
        patch.object(db, "_run_sync", new=AsyncMock(return_value=[])),
    ):
        assert await db.search_properties(property_type="apartment") == []


@pytest.mark.asyncio
async def test_search_properties_propagates_query_errors():
    with (
        patch.object(db, "client", MagicMock()),
        patch.object(
            db,
            "_run_sync",
            new=AsyncMock(side_effect=RuntimeError("simple search unavailable")),
        ),
    ):
        with pytest.raises(RuntimeError, match="simple search unavailable"):
            await db.search_properties(property_type="apartment")


@pytest.mark.asyncio
async def test_upsert_properties_batch_empty_input_returns_empty_without_client():
    with patch.object(db, "client", None):
        assert await db.upsert_properties_batch([]) == []


@pytest.mark.asyncio
async def test_upsert_properties_batch_without_client_raises_for_rows():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            await db.upsert_properties_batch([{"title": "Property"}])


@pytest.mark.asyncio
async def test_upsert_properties_batch_rejects_non_positive_batch_size():
    with pytest.raises(ValueError, match="batch_size must be greater than zero"):
        await db.upsert_properties_batch([{"title": "Property"}], batch_size=0)


@pytest.mark.asyncio
async def test_upsert_properties_batch_propagates_query_errors():
    with (
        patch.object(db, "client", MagicMock()),
        patch.object(
            db,
            "_run_sync",
            new=AsyncMock(side_effect=RuntimeError("batch upsert unavailable")),
        ),
    ):
        with pytest.raises(RuntimeError, match="batch upsert unavailable"):
            await db.upsert_properties_batch([{"title": "Property"}])


@pytest.mark.asyncio
async def test_upsert_properties_batch_rejects_missing_returned_rows():
    client = MagicMock()
    client.table.return_value.upsert.return_value.execute.return_value.data = []

    async def run_sync(callback, *args):
        return callback(*args)

    with (
        patch.object(db, "client", client),
        patch.object(db, "_run_sync", new=AsyncMock(side_effect=run_sync)),
    ):
        with pytest.raises(RuntimeError, match="requested 1 rows but Supabase returned 0"):
            await db.upsert_properties_batch([{"title": "Property"}])


@pytest.mark.asyncio
async def test_upsert_properties_batch_returns_all_verified_rows():
    rows = [{"id": "p1", "title": "One"}, {"id": "p2", "title": "Two"}]
    client = MagicMock()
    client.table.return_value.upsert.return_value.execute.return_value.data = rows

    async def run_sync(callback, *args):
        return callback(*args)

    with (
        patch.object(db, "client", client),
        patch.object(db, "_run_sync", new=AsyncMock(side_effect=run_sync)),
    ):
        result = await db.upsert_properties_batch(
            [{"title": "One"}, {"title": "Two"}],
            batch_size=2,
        )

    assert result == rows


def test_sync_get_agents_by_ids_empty_input_returns_empty_without_client():
    with patch.object(db, "client", None):
        assert db._sync_get_agents_by_ids([]) == {}


def test_sync_get_agents_by_ids_without_client_raises_for_requested_ids():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            db._sync_get_agents_by_ids(["agent_123"])


def test_sync_get_agents_by_ids_propagates_query_errors():
    client = MagicMock()
    client.table.return_value.select.return_value.in_.return_value.execute.side_effect = (
        RuntimeError("agent batch query unavailable")
    )
    with patch.object(db, "client", client):
        with pytest.raises(RuntimeError, match="agent batch query unavailable"):
            db._sync_get_agents_by_ids(["agent_123"])


@pytest.mark.asyncio
async def test_get_agents_by_ids_empty_input_returns_empty_without_client():
    with patch.object(db, "client", None):
        assert await db.get_agents_by_ids([]) == {}


@pytest.mark.asyncio
async def test_get_agents_by_ids_propagates_sync_query_errors():
    with (
        patch.object(db, "client", MagicMock()),
        patch.object(
            db,
            "_run_sync",
            new=AsyncMock(side_effect=RuntimeError("agent batch lookup unavailable")),
        ),
    ):
        with pytest.raises(RuntimeError, match="agent batch lookup unavailable"):
            await db.get_agents_by_ids(["agent_123"])
