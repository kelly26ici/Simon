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
async def test_upsert_conversation_summary_fallback_returns_true():
    with patch.object(db, "client", None), \
         patch.object(db, "upsert_customer_profile", new=AsyncMock()):
        res = await db.upsert_conversation_summary("254700000000", "Summary of conversation")
        assert res is True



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
