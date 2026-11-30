"""Tests for the native web_search tool in src/tools/tavily.py."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError

from src.tools.tavily import TavilySearchSchema, web_search


@pytest.mark.asyncio
async def test_web_search_requires_api_key():
    payload = TavilySearchSchema(query="Real estate prices Nairobi 2026")

    with patch("src.tools.tavily.TAVILY_API_KEY", ""):
        with pytest.raises(RuntimeError, match="TAVILY_API_KEY is required"):
            await web_search.ainvoke(payload.model_dump(mode="json"))


@pytest.mark.asyncio
async def test_web_search_success():
    mock_client = MagicMock()
    mock_client.search = AsyncMock(
        return_value={
            "query": "Nairobi property tax 2026",
            "answer": "A concise answer with sources.",
            "results": [
                {
                    "title": "Nairobi Market Report",
                    "url": "https://example.com/market-report",
                    "content": "Market information from the report.",
                    "score": 0.98,
                }
            ],
            "response_time": 0.42,
        }
    )

    with patch("src.tools.tavily.TAVILY_API_KEY", "tvly-test-123"), patch(
        "src.tools.tavily._get_tavily_client",
        return_value=mock_client,
    ):
        payload = TavilySearchSchema(query="Nairobi property tax 2026")
        result = await web_search.ainvoke(payload.model_dump(mode="json"))

    mock_client.search.assert_awaited_once_with(**payload.model_dump(mode="json"))
    assert result["query"] == payload.query
    assert result["answer"] == "A concise answer with sources."
    assert len(result["results"]) == 1
    assert result["results"][0]["title"] == "Nairobi Market Report"
    assert result["results"][0]["url"] == "https://example.com/market-report"


@pytest.mark.asyncio
async def test_web_search_propagates_provider_errors():
    mock_client = MagicMock()
    mock_client.search = AsyncMock(side_effect=RuntimeError("Tavily API unavailable"))

    with patch("src.tools.tavily.TAVILY_API_KEY", "tvly-test-123"), patch(
        "src.tools.tavily._get_tavily_client",
        return_value=mock_client,
    ):
        with pytest.raises(RuntimeError, match="Tavily API unavailable"):
            await web_search.ainvoke(
                TavilySearchSchema(query="Nairobi property tax").model_dump(mode="json")
            )


def test_tavily_search_schema_rejects_invalid_queries_and_result_limits():
    with pytest.raises(ValidationError):
        TavilySearchSchema(query="  ")

    with pytest.raises(ValidationError):
        TavilySearchSchema(query="Nairobi property market", max_results=21)
