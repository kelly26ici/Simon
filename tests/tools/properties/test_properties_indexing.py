"""Tests for strict bulk Qdrant property indexing."""

from unittest.mock import AsyncMock, patch

import pytest

from src.tools.properties import index_all_properties


def property_row(property_id: str, title: str) -> dict:
    return {
        "id": property_id,
        "title": title,
        "description": f"{title} description",
        "property_type": "apartment",
        "listing_type": "sale",
        "price": 15_000_000,
        "location": "Kilimani",
        "city": "Nairobi",
        "country": "Kenya",
        "amenities": ["parking"],
        "images": [],
        "agent_id": None,
    }


def patch_index_dependencies(properties):
    return (
        patch(
            "src.tools.properties.make_collection",
            new=AsyncMock(return_value=True),
        ),
        patch(
            "src.tools.properties.db.get_all_properties",
            new=AsyncMock(return_value=properties),
        ),
        patch(
            "src.tools.properties.db.get_property_images_batch",
            new=AsyncMock(return_value={}),
        ),
        patch(
            "src.tools.properties.db.get_agents_by_ids",
            new=AsyncMock(return_value={}),
        ),
    )


@pytest.mark.asyncio
async def test_index_all_properties_returns_zero_when_no_properties_exist():
    with (
        patch_index_dependencies([])[0],
        patch_index_dependencies([])[1],
        patch_index_dependencies([])[2],
        patch_index_dependencies([])[3],
    ):
        assert await index_all_properties() == 0


@pytest.mark.asyncio
async def test_index_all_properties_rejects_non_positive_concurrency():
    with patch("src.tools.properties.make_collection", new=AsyncMock()) as make_collection:
        with pytest.raises(ValueError, match="concurrency must be greater than zero"):
            await index_all_properties(concurrency=0)

    make_collection.assert_not_awaited()


@pytest.mark.asyncio
async def test_index_all_properties_requires_ready_qdrant_collection():
    with (
        patch("src.tools.properties.make_collection", new=AsyncMock(return_value=False)),
        patch("src.tools.properties.db.get_all_properties", new=AsyncMock()) as get_properties,
    ):
        with pytest.raises(RuntimeError, match="could not be prepared"):
            await index_all_properties()

    get_properties.assert_not_awaited()


@pytest.mark.asyncio
async def test_index_all_properties_indexes_every_batch_and_waits_for_qdrant():
    properties = [
        property_row("property-1", "One"),
        property_row("property-2", "Two"),
        property_row("property-3", "Three"),
    ]

    async def embeddings(texts):
        return [[0.1] * 1024 for _ in texts]

    with (
        patch_index_dependencies(properties)[0],
        patch_index_dependencies(properties)[1],
        patch_index_dependencies(properties)[2],
        patch_index_dependencies(properties)[3],
        patch("src.tools.properties.BATCH_SIZE", 2),
        patch("src.tools.properties.get_embeddings", new=AsyncMock(side_effect=embeddings)),
        patch("src.tools.properties.qdrant_client.upsert", new=AsyncMock()) as upsert,
    ):
        indexed = await index_all_properties(concurrency=2)

    assert indexed == 3
    assert upsert.await_count == 2
    assert all(call.kwargs["wait"] is True for call in upsert.await_args_list)
    assert sum(len(call.kwargs["points"]) for call in upsert.await_args_list) == 3


@pytest.mark.asyncio
async def test_index_all_properties_raises_for_embedding_batch_failure_after_other_batches_finish():
    properties = [
        property_row("property-1", "Fail this batch"),
        property_row("property-2", "Successful one"),
        property_row("property-3", "Successful two"),
    ]

    async def embeddings(texts):
        if "Fail this batch" in texts[0]:
            raise RuntimeError("Cloudflare unavailable")
        return [[0.1] * 1024 for _ in texts]

    with (
        patch_index_dependencies(properties)[0],
        patch_index_dependencies(properties)[1],
        patch_index_dependencies(properties)[2],
        patch_index_dependencies(properties)[3],
        patch("src.tools.properties.BATCH_SIZE", 1),
        patch("src.tools.properties.get_embeddings", new=AsyncMock(side_effect=embeddings)),
        patch("src.tools.properties.qdrant_client.upsert", new=AsyncMock()) as upsert,
    ):
        with pytest.raises(RuntimeError, match="1 of 3 batches; 2 of 3 properties were indexed"):
            await index_all_properties(concurrency=3)

    assert upsert.await_count == 2


@pytest.mark.asyncio
async def test_index_all_properties_raises_for_qdrant_batch_failure():
    properties = [
        property_row("property-1", "One"),
        property_row("property-2", "Two"),
    ]

    async def embeddings(texts):
        return [[0.1] * 1024 for _ in texts]

    async def upsert(*, points, **kwargs):
        if points[0].id == "property-1":
            raise RuntimeError("Qdrant unavailable")

    with (
        patch_index_dependencies(properties)[0],
        patch_index_dependencies(properties)[1],
        patch_index_dependencies(properties)[2],
        patch_index_dependencies(properties)[3],
        patch("src.tools.properties.BATCH_SIZE", 1),
        patch("src.tools.properties.get_embeddings", new=AsyncMock(side_effect=embeddings)),
        patch("src.tools.properties.qdrant_client.upsert", new=AsyncMock(side_effect=upsert)) as qdrant_upsert,
    ):
        with pytest.raises(RuntimeError, match="Qdrant indexing failed for 1 of 2 batches"):
            await index_all_properties(concurrency=2)

    assert qdrant_upsert.await_count == 2
