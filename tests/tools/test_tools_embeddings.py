"""Tests for strict Cloudflare embedding behavior."""

from unittest.mock import AsyncMock, patch

import pytest

from src.tools.embeddings import get_embeddings


@pytest.mark.asyncio
async def test_get_embeddings_empty_input_returns_empty_list():
    assert await get_embeddings([]) == []


@pytest.mark.asyncio
async def test_get_embeddings_whitespace_only_returns_empty_list():
    assert await get_embeddings(["   ", ""]) == []


@pytest.mark.asyncio
async def test_get_embeddings_rejects_missing_cloudflare_credentials():
    with (
        patch("src.tools.embeddings.CLOUDFLARE_ACCOUNT_ID", ""),
        patch("src.tools.embeddings.CLOUDFLARE_API_TOKEN", ""),
    ):
        with pytest.raises(RuntimeError, match="credentials are not configured"):
            await get_embeddings(["A family home in Karen"])


@pytest.mark.asyncio
async def test_get_embeddings_returns_cloudflare_vectors():
    vectors = [[0.1] * 1024, [0.2] * 1024]
    with (
        patch("src.tools.embeddings.CLOUDFLARE_ACCOUNT_ID", "account"),
        patch("src.tools.embeddings.CLOUDFLARE_API_TOKEN", "token"),
        patch(
            "src.tools.embeddings._embed_batch_cloudflare",
            new=AsyncMock(return_value=vectors),
        ) as embed_batch,
    ):
        result = await get_embeddings(["Home near schools", "Quiet villa"])

    assert result == vectors
    embed_batch.assert_awaited_once_with(["Home near schools", "Quiet villa"])


@pytest.mark.asyncio
async def test_get_embeddings_propagates_provider_failures():
    with (
        patch("src.tools.embeddings.CLOUDFLARE_ACCOUNT_ID", "account"),
        patch("src.tools.embeddings.CLOUDFLARE_API_TOKEN", "token"),
        patch(
            "src.tools.embeddings._embed_batch_cloudflare",
            new=AsyncMock(side_effect=RuntimeError("Cloudflare unavailable")),
        ),
    ):
        with pytest.raises(RuntimeError, match="Cloudflare embedding request failed"):
            await get_embeddings(["A family home in Karen"])


@pytest.mark.asyncio
async def test_get_embeddings_rejects_incomplete_batch():
    with (
        patch("src.tools.embeddings.CLOUDFLARE_ACCOUNT_ID", "account"),
        patch("src.tools.embeddings.CLOUDFLARE_API_TOKEN", "token"),
        patch(
            "src.tools.embeddings._embed_batch_cloudflare",
            new=AsyncMock(return_value=[]),
        ),
    ):
        with pytest.raises(RuntimeError, match="returned 0 vectors for 1 inputs"):
            await get_embeddings(["A family home in Karen"])


@pytest.mark.asyncio
async def test_get_embeddings_rejects_incorrect_vector_dimensions():
    with (
        patch("src.tools.embeddings.CLOUDFLARE_ACCOUNT_ID", "account"),
        patch("src.tools.embeddings.CLOUDFLARE_API_TOKEN", "token"),
        patch(
            "src.tools.embeddings._embed_batch_cloudflare",
            new=AsyncMock(return_value=[[0.1] * 768]),
        ),
    ):
        with pytest.raises(RuntimeError, match="has dimension 768; expected 1024"):
            await get_embeddings(["A family home in Karen"])
