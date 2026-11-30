"""
Maps CheckoutRequestID → short-lived transaction cache for immediate
callback correlation. Supabase is the durable source of truth. Redis is shared
between workers when available; the in-memory fallback is process-local only
and is never treated as durable transaction storage.
"""

from __future__ import annotations

from typing import Any, Dict, Optional


from src.core.redis import RedisStore

transaction_store = RedisStore(prefix="mpesa_tx")