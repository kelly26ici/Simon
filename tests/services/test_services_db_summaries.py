"""Tests for conversation summary database methods in src/services/db.py."""

import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from src.services.db import db


@pytest.mark.asyncio
async def test_get_conversation_summary_without_client_raises():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            await db.get_conversation_summary("254700000000")


@pytest.mark.asyncio
async def test_upsert_conversation_summary_without_client_raises():
    with patch.object(db, "client", None):
        with pytest.raises(RuntimeError, match="Supabase client is not configured"):
            await db.upsert_conversation_summary("254700000000", "Summary of conversation")



@pytest.mark.asyncio
async def test_get_conversation_summary_returns_none_when_no_summary_exists():
    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.execute.return_value.data = []
    with (
        patch.object(db, "client", client),
        patch.object(db, "get_customer_profile", new=AsyncMock(return_value=None)),
    ):
        assert await db.get_conversation_summary("254700000000") is None


@pytest.mark.asyncio
async def test_get_conversation_summary_uses_profile_metadata_backup():
    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.execute.side_effect = (
        RuntimeError("conversation_summaries table unavailable")
    )
    with (
        patch.object(db, "client", client),
        patch.object(
            db,
            "get_customer_profile",
            new=AsyncMock(return_value={"metadata": {"conversation_summary": "Profile backup"}}),
        ),
    ):
        result = await db.get_conversation_summary("254700000000")

    assert result == "Profile backup"


@pytest.mark.asyncio
async def test_get_conversation_summary_surfaces_error_without_metadata_backup():
    client = MagicMock()
    client.table.return_value.select.return_value.eq.return_value.execute.side_effect = (
        RuntimeError("conversation_summaries table unavailable")
    )
    with (
        patch.object(db, "client", client),
        patch.object(db, "get_customer_profile", new=AsyncMock(return_value={"metadata": {}})),
    ):
        with pytest.raises(RuntimeError, match="no profile metadata backup"):
            await db.get_conversation_summary("254700000000")



@pytest.mark.asyncio
async def test_upsert_conversation_summary_requires_primary_row_and_updates_backup():
    client = MagicMock()
    client.table.return_value.upsert.return_value.select.return_value.execute.return_value.data = [
        {"whatsapp_id": "254700000000", "summary": "Summary"}
    ]
    with (
        patch.object(db, "client", client),
        patch.object(db, "upsert_customer_profile", new=AsyncMock(return_value={"whatsapp_id": "254700000000"})) as backup,
    ):
        result = await db.upsert_conversation_summary("254700000000", "Summary")

    assert result is True
    client.table.return_value.upsert.assert_called_once_with(
        {
            "whatsapp_id": "254700000000",
            "summary": "Summary",
            "metadata": {},
        }
    )
    client.table.return_value.upsert.return_value.select.assert_called_once_with("whatsapp_id, summary")
    backup.assert_awaited_once_with("254700000000", {"conversation_summary": "Summary"})


@pytest.mark.asyncio
async def test_upsert_conversation_summary_raises_when_primary_write_fails():
    client = MagicMock()
    client.table.return_value.upsert.return_value.select.return_value.execute.side_effect = (
        RuntimeError("summary table unavailable")
    )
    with (
        patch.object(db, "client", client),
        patch.object(db, "upsert_customer_profile", new=AsyncMock()) as backup,
    ):
        with pytest.raises(RuntimeError, match="summary table unavailable"):
            await db.upsert_conversation_summary("254700000000", "Summary")

    backup.assert_not_awaited()


@pytest.mark.asyncio
async def test_upsert_conversation_summary_does_not_fail_when_secondary_backup_fails():
    client = MagicMock()
    client.table.return_value.upsert.return_value.select.return_value.execute.return_value.data = [
        {"whatsapp_id": "254700000000", "summary": "Summary"}
    ]
    with (
        patch.object(db, "client", client),
        patch.object(
            db,
            "upsert_customer_profile",
            new=AsyncMock(side_effect=RuntimeError("profile backup unavailable")),
        ),
    ):
        result = await db.upsert_conversation_summary("254700000000", "Summary")

    assert result is True


@pytest.mark.asyncio
async def test_upsert_conversation_summary_rejects_empty_summary():
    with patch.object(db, "client", MagicMock()):
        with pytest.raises(ValueError, match="must not be empty"):
            await db.upsert_conversation_summary("254700000000", " ")



@pytest.mark.asyncio
async def test_upsert_conversation_summary_raises_when_no_primary_row_is_returned():
    client = MagicMock()
    client.table.return_value.upsert.return_value.select.return_value.execute.return_value.data = []
    with (
        patch.object(db, "client", client),
        patch.object(db, "upsert_customer_profile", new=AsyncMock()) as backup,
    ):
        with pytest.raises(RuntimeError, match="summary upsert returned no row"):
            await db.upsert_conversation_summary("254700000000", "Summary")

    backup.assert_not_awaited()
