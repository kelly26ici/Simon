from typing import List

from loguru import logger

from src.clients.httpx_client import get_http_client
from src.configs.settings import (
    CLOUDFLARE_ACCOUNT_ID,
    CLOUDFLARE_API_TOKEN,
)

CLOUDFLARE_API_URL = (
    f"https://api.cloudflare.com/client/v4/accounts/{CLOUDFLARE_ACCOUNT_ID}"
    "/ai/run/@cf/qwen/qwen3-embedding-0.6b"
) if CLOUDFLARE_ACCOUNT_ID else ""

BATCH_SIZE = 20


async def _embed_batch_cloudflare(batch: list[str]) -> List[List[float]]:
    """Embed a single batch of up to 20 texts via Cloudflare Workers AI."""
    if not CLOUDFLARE_ACCOUNT_ID or not CLOUDFLARE_API_TOKEN:
        raise ValueError("Cloudflare credentials missing")

    headers = {
        "Authorization": f"Bearer {CLOUDFLARE_API_TOKEN}",
        "Content-Type": "application/json",
    }
    payload = {"text": batch}

    client = get_http_client()
    response = await client.post(
        CLOUDFLARE_API_URL,
        headers=headers,
        json=payload,
        timeout=30,
    )
    response.raise_for_status()
    data = response.json()
    return data["result"]["data"]


async def get_embeddings(text_chunks: list[str]) -> List[List[float]]:
    """Generate validated 1024-dimensional Cloudflare embeddings without hidden fallbacks."""
    if not text_chunks:
        return []

    cleaned = [text.strip() for text in text_chunks if text and text.strip()]
    if not cleaned:
        return []

    if not CLOUDFLARE_ACCOUNT_ID or not CLOUDFLARE_API_TOKEN:
        raise RuntimeError("Cloudflare embedding credentials are not configured.")

    all_embeddings: List[List[float]] = []
    for batch_index, start in enumerate(range(0, len(cleaned), BATCH_SIZE), start=1):
        batch = cleaned[start : start + BATCH_SIZE]
        try:
            batch_embeddings = await _embed_batch_cloudflare(batch)
        except Exception as exc:
            logger.exception(
                "Cloudflare embedding request failed | batch={} requested={}",
                batch_index,
                len(batch),
            )
            raise RuntimeError(
                f"Cloudflare embedding request failed for batch {batch_index}: {exc}"
            ) from exc

        if len(batch_embeddings) != len(batch):
            raise RuntimeError(
                f"Cloudflare embedding batch {batch_index} returned "
                f"{len(batch_embeddings)} vectors for {len(batch)} inputs."
            )

        for vector_index, vector in enumerate(batch_embeddings, start=1):
            if len(vector) != 1024:
                raise RuntimeError(
                    f"Cloudflare embedding batch {batch_index}, vector {vector_index} "
                    f"has dimension {len(vector)}; expected 1024."
                )

        all_embeddings.extend(batch_embeddings)

    return all_embeddings
