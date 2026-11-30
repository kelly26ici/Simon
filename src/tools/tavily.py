"""Native LangChain web-search tool backed by the official Tavily async SDK."""

from __future__ import annotations

from typing import Any, Literal
from urllib.parse import urlparse

from langchain_core.tools import tool
from loguru import logger
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints
from typing_extensions import Annotated

from tavily import AsyncTavilyClient

from src.configs.settings import TAVILY_API_KEY


SearchQuery = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=3, max_length=400),
]


class TavilySearchSchema(BaseModel):
    """Validated model-facing input for web search."""

    model_config = ConfigDict(extra="forbid")

    query: SearchQuery = Field(
        description="A focused natural-language search query. Keep it under 400 characters.",
    )
    search_depth: Literal["basic", "advanced"] = Field(
        default="basic",
        description="Use advanced for complex queries needing higher relevance. It consumes more API credits.",
    )
    topic: Literal["general", "news", "finance"] = Field(
        default="general",
        description="Choose news for recent events and finance for financial information.",
    )
    max_results: int = Field(
        default=5,
        ge=1,
        le=20,
        description="Maximum number of search results to return.",
    )
    include_answer: bool = Field(
        default=True,
        description="Include Tavily's synthesized answer alongside source results.",
    )


class TavilySearchResult(BaseModel):
    """Validated subset of one Tavily search result; retain additional SDK fields."""

    model_config = ConfigDict(extra="allow")

    title: str
    url: HttpUrl
    content: str
    score: float | None = None
    raw_content: str | None = None


class TavilySearchResponse(BaseModel):
    """Validated Tavily response returned to the agent."""

    model_config = ConfigDict(extra="allow")

    query: str
    results: list[TavilySearchResult]
    answer: str | None = None
    follow_up_questions: list[str] | None = None
    response_time: float | None = None


def _get_tavily_client() -> AsyncTavilyClient:
    """Build a Tavily client from the validated application settings."""
    if not TAVILY_API_KEY:
        raise RuntimeError(
            "TAVILY_API_KEY is required to use the web_search tool."
        )
    return AsyncTavilyClient(api_key=TAVILY_API_KEY)


async def _search_web(payload: TavilySearchSchema) -> TavilySearchResponse:
    """Execute a validated search and validate the provider response."""
    client = _get_tavily_client()
    try:
        response = await client.search(**payload.model_dump(mode="json"))
    except Exception:
        logger.exception("Tavily search request failed.")
        raise

    validated_response = TavilySearchResponse.model_validate(response)
    logger.success(
        "Tavily search succeeded | results={}",
        len(validated_response.results),
    )
    return validated_response


@tool(args_schema=TavilySearchSchema)
async def web_search(
    query: str,
    search_depth: Literal["basic", "advanced"] = "basic",
    topic: Literal["general", "news", "finance"] = "general",
    max_results: int = 5,
    include_answer: bool = True,
) -> dict[str, Any]:
    """
    Search the web for current information that Simon cannot reliably answer from
    its own property and customer records.

    Use this for current market information, property-related regulations, recent
    news, financial information, and specific factual questions that require sources.
    The result includes source titles, URLs, content, relevance scores, and an optional
    synthesized answer. Search failures and configuration errors are surfaced rather
    than replaced with an empty result or generic success response.
    """
    payload = TavilySearchSchema(
        query=query,
        search_depth=search_depth,
        topic=topic,
        max_results=max_results,
        include_answer=include_answer,
    )
    response = await _search_web(payload)
    return response.model_dump(mode="json", exclude_none=True)
