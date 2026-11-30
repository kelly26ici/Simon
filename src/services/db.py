import asyncio
from typing import Any, Dict, Optional, List

from loguru import logger

from src.clients.supabase_client import supabase


class DatabaseClient:
    """Production database client wrapping Supabase for properties, customer profiles,
    scheduled viewings, and M-Pesa transactions."""

    def __init__(self):
        self.client = supabase

    async def _run_sync(self, func, *args, **kwargs):
        """Runs synchronous Supabase calls in a threadpool to prevent blocking the event loop."""
        return await asyncio.to_thread(func, *args, **kwargs)

    # ═══════════════════════════════════════════════════════════════════════════
    # Customer Profiles & Memory
    # ═══════════════════════════════════════════════════════════════════════════

    _CUSTOMER_PROFILE_COLUMNS = {"preferred_name", "budget_range", "preferred_area"}

    async def get_customer_profile(self, whatsapp_id: str) -> Optional[Dict[str, Any]]:
        """Fetch a customer profile; return None only when no row exists."""
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot fetch a customer profile.")

        def _get():
            response = (
                self.client.table("customer_profiles")
                .select("*")
                .eq("whatsapp_id", whatsapp_id)
                .execute()
            )
            return response.data[0] if response.data else None

        try:
            return await self._run_sync(_get)
        except Exception:
            logger.exception("Failed to fetch customer profile.")
            raise

    async def upsert_customer_profile(self, whatsapp_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
        """Persist customer profile facts or raise when the write cannot be confirmed."""
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot save a customer profile.")
        if not whatsapp_id or not whatsapp_id.strip():
            raise ValueError("whatsapp_id must not be empty.")
        whatsapp_id = whatsapp_id.strip()
        if not data:
            raise ValueError("Customer profile update must contain at least one field.")

        known = {
            key: value
            for key, value in data.items()
            if key in self._CUSTOMER_PROFILE_COLUMNS
        }
        unknown = {
            key: value
            for key, value in data.items()
            if key not in self._CUSTOMER_PROFILE_COLUMNS
        }
        payload: Dict[str, Any] = {"whatsapp_id": whatsapp_id, **known}

        if unknown:
            existing = await self.get_customer_profile(whatsapp_id) or {}
            existing_metadata = existing.get("metadata") or {}
            if not isinstance(existing_metadata, dict):
                raise TypeError("Existing customer profile metadata must be a JSON object.")
            payload["metadata"] = {**existing_metadata, **unknown}

        def _upsert():
            response = (
                self.client.table("customer_profiles")
                .upsert(payload)
                .select("*")
                .execute()
            )
            rows = response.data or []
            if not rows:
                raise RuntimeError("Supabase customer profile upsert returned no row.")
            return rows[0]

        try:
            return await self._run_sync(_upsert)
        except Exception:
            logger.exception("Failed to persist customer profile.")
            raise

    # ═══════════════════════════════════════════════════════════════════════════
    # Conversation Summaries
    # ═══════════════════════════════════════════════════════════════════════════

    async def upsert_conversation_summary(
        self,
        whatsapp_id: str,
        summary: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Persist the authoritative conversation summary; profile metadata is a best-effort backup."""
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot save a conversation summary.")
        if not whatsapp_id or not whatsapp_id.strip():
            raise ValueError("whatsapp_id must not be empty.")
        whatsapp_id = whatsapp_id.strip()
        if not summary or not summary.strip():
            raise ValueError("Conversation summary must not be empty.")

        payload = {
            "whatsapp_id": whatsapp_id,
            "summary": summary,
            "metadata": metadata or {},
        }

        def _upsert():
            response = (
                self.client.table("conversation_summaries")
                .upsert(payload)
                .select("whatsapp_id, summary")
                .execute()
            )
            rows = response.data or []
            if not rows:
                raise RuntimeError("Supabase conversation summary upsert returned no row.")
            return rows[0]

        try:
            await self._run_sync(_upsert)
        except Exception:
            logger.exception("Failed to persist authoritative conversation summary.")
            raise

        # The dedicated summary row is already durable. Keep the profile copy as a
        # secondary recovery source, but never report failure for this backup alone.
        try:
            await self.upsert_customer_profile(
                whatsapp_id,
                {"conversation_summary": summary},
            )
        except Exception:
            logger.exception("Conversation summary persisted, but profile metadata backup failed.")

        return True

    async def get_conversation_summary(self, whatsapp_id: str) -> Optional[str]:
        """Retrieve a summary from the dedicated table or the profile metadata backup."""
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot fetch a conversation summary.")

        def _get():
            response = (
                self.client.table("conversation_summaries")
                .select("summary")
                .eq("whatsapp_id", whatsapp_id)
                .execute()
            )
            return response.data[0].get("summary") if response.data else None

        dedicated_table_error: Exception | None = None
        try:
            summary = await self._run_sync(_get)
            if summary:
                return summary
        except Exception as exc:
            dedicated_table_error = exc
            logger.exception("Dedicated conversation summary lookup failed.")

        # Use the intentionally maintained profile metadata copy when it exists.
        profile = await self.get_customer_profile(whatsapp_id)
        if profile:
            metadata = profile.get("metadata") or {}
            if metadata.get("conversation_summary"):
                return metadata["conversation_summary"]

        if dedicated_table_error is not None:
            raise RuntimeError(
                "Conversation summary lookup failed and no profile metadata backup was available."
            ) from dedicated_table_error

        return None

    # ═══════════════════════════════════════════════════════════════════════════
    # Conversation Messages (full persistent history)
    # ═══════════════════════════════════════════════════════════════════════════

    async def save_message(
        self,
        whatsapp_id: str,
        role: str,
        content: Any,
        wamid: Optional[str] = None,
        source: str = "whatsapp",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Persist a single conversation message. Idempotent: if wamid is provided
        and a row with that wamid already exists, the insert is silently skipped
        (no duplicate rows for webhook retries).

        Returns the inserted row (with id + created_at) or None on failure.
        """
        if not self.client:
            return None

        payload = {
            "whatsapp_id": whatsapp_id,
            "role": role,
            "content": content,
            "wamid": wamid,
            "source": source,
            "metadata": metadata or {},
        }

        def _insert():
            try:
                if wamid:
                    res = (
                        self.client.table("conversation_messages")
                        .upsert(payload, on_conflict="wamid")
                        .execute()
                    )
                else:
                    res = (
                        self.client.table("conversation_messages")
                        .insert(payload)
                        .execute()
                    )
                return res.data[0] if res.data else None
            except Exception as exc:
                logger.debug("conversation_messages insert skipped/failed: {}", exc)
                return None

        try:
            return await self._run_sync(_insert)
        except Exception as exc:
            logger.debug("Could not execute conversation_messages insert: {}", exc)
            return None

    async def get_messages(
        self,
        whatsapp_id: str,
        limit: int = 50,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """Fetch persistent message history; empty rows mean no messages, not a query failure."""
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot fetch conversation history.")
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100.")
        if offset < 0:
            raise ValueError("offset must not be negative.")

        def _get():
            response = (
                self.client.table("conversation_messages")
                .select("id, whatsapp_id, role, content, wamid, source, metadata, created_at")
                .eq("whatsapp_id", whatsapp_id)
                .order("created_at", desc=True)
                .order("id", desc=True)
                .range(offset, offset + limit - 1)
                .execute()
            )
            return response.data or []

        try:
            return await self._run_sync(_get)
        except Exception:
            logger.exception(
                "Failed to fetch conversation history | limit={} offset={}",
                limit,
                offset,
            )
            raise

    # ═══════════════════════════════════════════════════════════════════════════
    # Bot / Owner System Settings
    # ═══════════════════════════════════════════════════════════════════════════

    async def save_bot_setting(
        self,
        key: str,
        value: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Saves a system or bot configuration key/value (e.g. SIMON_CHAT_ID)."""
        if not self.client:
            return False

        payload = {
            "key": key,
            "value": str(value),
            "metadata": metadata or {},
        }

        def _upsert():
            try:
                self.client.table("bot_settings").upsert(payload).execute()
                return True
            except Exception as exc:
                logger.warning("bot_settings upsert failed: {}", exc)
                return False

        try:
            return await self._run_sync(_upsert)
        except Exception as exc:
            logger.warning("Failed to save bot setting {}: {}", key, exc)
            return False

    async def get_bot_setting(self, key: str) -> Optional[str]:
        """Fetches a system or bot configuration value by key."""
        if not self.client:
            return None

        def _get():
            try:
                res = self.client.table("bot_settings").select("value").eq("key", key).execute()
                if res.data:
                    return res.data[0].get("value")
            except Exception as exc:
                logger.debug("bot_settings select failed for {}: {}", key, exc)
            return None

        try:
            return await self._run_sync(_get)
        except Exception as exc:
            logger.debug("Failed to get bot setting {}: {}", key, exc)
            return None

    async def save_owner_chat_id(
        self,
        chat_id: str,
        username: Optional[str] = None,
        first_name: Optional[str] = None,
    ) -> bool:
        """Saves the primary owner / Simon's Telegram Chat ID."""
        meta = {}
        if username:
            meta["username"] = username
        if first_name:
            meta["first_name"] = first_name
        return await self.save_bot_setting("SIMON_CHAT_ID", str(chat_id), metadata=meta)

    async def get_owner_chat_id(self) -> Optional[str]:
        """Retrieves Simon's Telegram Chat ID from database settings."""
        return await self.get_bot_setting("SIMON_CHAT_ID")


    # ═══════════════════════════════════════════════════════════════════════════
    # Properties
    # ═══════════════════════════════════════════════════════════════════════════

    async def upsert_property(
        self,
        property_data: Dict[str, Any],
        on_conflict: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Insert or update a property listing; propagate missing configuration and query failures."""
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot save a property.")

        def _upsert():
            kwargs = {}
            if on_conflict:
                kwargs["on_conflict"] = on_conflict
            response = self.client.table("properties").upsert(property_data, **kwargs).execute()
            if not response.data:
                raise RuntimeError("Supabase property upsert returned no row.")
            return response.data[0]

        try:
            return await self._run_sync(_upsert)
        except Exception:
            logger.exception("Failed to upsert property | title={}", property_data.get("title"))
            raise

    async def upsert_properties_batch(
        self,
        properties_data: List[Dict[str, Any]],
        batch_size: int = 100,
        on_conflict: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Upsert every requested property batch or raise on the first failure."""
        if not properties_data:
            return []
        if batch_size <= 0:
            raise ValueError("batch_size must be greater than zero.")
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot upsert property batches.")

        saved_rows: List[Dict[str, Any]] = []
        total_batches = (len(properties_data) + batch_size - 1) // batch_size
        for start in range(0, len(properties_data), batch_size):
            batch_number = start // batch_size + 1
            batch = properties_data[start : start + batch_size]

            def _upsert_batch(batch_rows=batch):
                kwargs = {}
                if on_conflict:
                    kwargs["on_conflict"] = on_conflict
                response = (
                    self.client.table("properties")
                    .upsert(batch_rows, **kwargs)
                    .execute()
                )
                return response.data or []

            try:
                rows = await self._run_sync(_upsert_batch)
                if len(rows) != len(batch):
                    raise RuntimeError(
                        f"Property batch {batch_number}/{total_batches} requested "
                        f"{len(batch)} rows but Supabase returned {len(rows)}."
                    )
                saved_rows.extend(rows)
                logger.info(
                    "Upserted property batch {}/{} ({} rows)",
                    batch_number,
                    total_batches,
                    len(rows),
                )
            except Exception:
                logger.exception(
                    "Property batch upsert failed | batch={}/{} start={} requested={} already_saved={}",
                    batch_number,
                    total_batches,
                    start,
                    len(batch),
                    len(saved_rows),
                )
                raise

        return saved_rows

    async def get_property_by_id(self, property_id: str) -> Optional[Dict[str, Any]]:
        """Fetch a property by UUID; return None only when no row exists."""
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot fetch a property.")

        def _get():
            response = (
                self.client.table("properties")
                .select("*")
                .eq("id", property_id)
                .maybe_single()
                .execute()
            )
            return response.data

        try:
            return await self._run_sync(_get)
        except Exception:
            logger.exception("Failed to fetch property | property_id={}", property_id)
            raise

    async def get_properties_by_ids(self, property_ids: List[str]) -> List[Dict[str, Any]]:
        """Fetch properties by ID; empty input or no matching rows returns an empty list."""
        if not property_ids:
            return []
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot fetch properties by ID.")

        def _get_many():
            response = (
                self.client.table("properties")
                .select("*")
                .in_("id", property_ids)
                .execute()
            )
            return response.data or []

        try:
            return await self._run_sync(_get_many)
        except Exception:
            logger.exception("Failed to fetch properties by IDs | count={}", len(property_ids))
            raise

    async def get_all_properties(self, limit: int = 10000, status: str = "available") -> List[Dict[str, Any]]:
        """Fetch properties across PostgREST pages; database failures are never treated as empty data."""
        if limit < 0:
            raise ValueError("limit must not be negative.")
        if limit == 0:
            return []
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot fetch properties.")

        def _fetch_all():
            all_rows = []
            page_size = 1000
            for start in range(0, limit, page_size):
                end = min(start + page_size - 1, limit - 1)
                query = self.client.table("properties").select("*")
                if status:
                    query = query.eq("status", status)
                response = query.range(start, end).execute()
                rows = response.data or []
                all_rows.extend(rows)
                if len(rows) < min(page_size, limit - start):
                    break
            return all_rows

        try:
            return await self._run_sync(_fetch_all)
        except Exception:
            logger.exception("Failed to fetch all properties | limit={} status={}", limit, status)
            raise

    async def search_properties(self, **filters) -> List[Dict[str, Any]]:
        """Simple equality search; empty matches are distinct from database failures."""
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot search properties.")

        def _search():
            query = self.client.table("properties").select("*")
            for key, value in filters.items():
                if value is not None:
                    query = query.eq(key, value)
            response = query.execute()
            return response.data or []

        try:
            return await self._run_sync(_search)
        except Exception:
            logger.exception("Simple property search failed | filters={}", sorted(filters))
            raise

    async def search_properties_advanced(
        self,
        property_type: Optional[str] = None,
        listing_type: Optional[str] = None,
        price_period: Optional[str] = None,
        property_subtype: Optional[str] = None,
        min_price: Optional[float] = None,
        max_price: Optional[float] = None,
        bedrooms: Optional[int] = None,
        min_bedrooms: Optional[int] = None,
        bathrooms: Optional[int] = None,
        min_sqm: Optional[float] = None,
        max_sqm: Optional[float] = None,
        min_lot_size_sqm: Optional[float] = None,
        max_lot_size_sqm: Optional[float] = None,
        location: Optional[str] = None,
        town: Optional[str] = None,
        city: Optional[str] = None,
        country: Optional[str] = None,
        amenities: Optional[List[str]] = None,
        furnished: Optional[bool] = None,
        sort_by: str = "price",
        sort_order: str = "asc",
        limit: int = 5,
        offset: int = 0,
        include_images: bool = False,
        include_agents: bool = False,
    ) -> List[Dict[str, Any]]:
        """
        Advanced property search with range filters, fuzzy location matching,
        amenity array containment, sorting, and pagination.

        Amenity *feature* booleans that previously lived as dedicated columns
        (garden, pool, pet-friendly, gated community, parking) are now part of
        the `amenities` tag array and are filtered via `amenities`
        (array-contains-ALL). `furnished` is retained as a structured column.
        """
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot search properties.")

        def _advanced_search():
            query = self.client.table("properties").select("*")

            # Exact / Case-insensitive match filters
            if property_type:
                query = query.eq("property_type", property_type)
            if listing_type:
                query = query.eq("listing_type", listing_type)
            if price_period:
                query = query.eq("price_period", price_period)
            if property_subtype:
                query = query.ilike("property_subtype", f"%{property_subtype}%")
            if location:
                query = query.ilike("location", f"%{location}%")
            if town:
                query = query.ilike("town", f"%{town}%")
            if city:
                query = query.ilike("city", f"%{city}%")
            if country:
                query = query.eq("country", country)
            if bedrooms is not None:
                query = query.eq("bedrooms", bedrooms)
            if bathrooms is not None:
                query = query.eq("bathrooms", bathrooms)
            if furnished is not None:
                query = query.eq("furnished", furnished)

            # Range filters
            if min_price is not None:
                query = query.gte("price", min_price)
            if max_price is not None:
                query = query.lte("price", max_price)
            if min_bedrooms is not None:
                query = query.gte("bedrooms", min_bedrooms)
            if min_sqm is not None:
                query = query.gte("square_meters", min_sqm)
            if max_sqm is not None:
                query = query.lte("square_meters", max_sqm)
            if min_lot_size_sqm is not None:
                query = query.gte("lot_size_sqm", min_lot_size_sqm)
            if max_lot_size_sqm is not None:
                query = query.lte("lot_size_sqm", max_lot_size_sqm)

            # Array containment — property must have ALL specified amenities
            if amenities:
                query = query.contains("amenities", amenities)

            # Only available properties
            query = query.eq("status", "available")

            # Sorting
            valid_sort_fields = {"price", "bedrooms", "square_meters", "created_at"}
            effective_sort = sort_by if sort_by in valid_sort_fields else "price"
            query = query.order(effective_sort, desc=(sort_order == "desc"))

            # Pagination
            query = query.range(offset, offset + limit - 1)

            response = query.execute()
            rows = response.data or []

            # Optionally attach ordered image galleries + agent profiles.
            if rows and (include_images or include_agents):
                ids = [str(r["id"]) for r in rows]
                if include_images:
                    images_map = self._sync_get_property_images_batch(ids)
                    for r in rows:
                        r["images"] = images_map.get(str(r["id"]), [])
                if include_agents:
                    agent_ids = [str(r["agent_id"]) for r in rows if r.get("agent_id")]
                    agents_map = self._sync_get_agents_by_ids(agent_ids)
                    for r in rows:
                        aid = r.get("agent_id")
                        r["agent"] = agents_map.get(str(aid)) if aid else None

            return rows

        try:
            return await self._run_sync(_advanced_search)
        except Exception:
            logger.exception("Advanced property search failed.")
            raise

    async def delete_property(self, property_id: str) -> bool:
        """Delete a property by UUID from both Supabase and the Qdrant vector index."""
        if not self.client:
            return False

        def _delete():
            self.client.table("properties").delete().eq("id", property_id).execute()
            return True

        try:
            result = await self._run_sync(_delete)
            # Also remove from the Qdrant vector index so deleted properties
            # don't appear in semantic search results.
            try:
                from src.tools.properties import delete_property_index
                await delete_property_index(property_id)
            except Exception as idx_exc:
                logger.warning("Failed to delete property {} from Qdrant: {}", property_id, idx_exc)
            return result
        except Exception as exc:
            logger.exception("Failed to delete property {}: {}", property_id, exc)
            return False

    # ═══════════════════════════════════════════════════════════════════════════
    # Property Images (normalized ordered gallery)
    # ═══════════════════════════════════════════════════════════════════════════

    def _sync_get_property_images_batch(self, property_ids: List[str]) -> Dict[str, List[Dict[str, Any]]]:
        """Synchronous fetch (callable inside the search worker thread).

        Returns {property_id: [ordered image rows]} with featured first.
        """
        if not property_ids:
            return {}
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot fetch property images.")

        rows = (
            self.client.table("property_images")
            .select("*")
            .in_("property_id", property_ids)
            .order("is_featured", desc=True)
            .order("sort_order")
            .execute()
            .data or []
        )
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for im in rows:
            grouped.setdefault(str(im["property_id"]), []).append(im)
        return grouped

    async def get_property_images(self, property_id: str) -> List[Dict[str, Any]]:
        """Ordered image rows for a property (featured first)."""
        images_by_property = await self._run_sync(
            self._sync_get_property_images_batch,
            [property_id],
        )
        return images_by_property.get(property_id, [])

    async def get_property_images_batch(self, property_ids: List[str]) -> Dict[str, List[Dict[str, Any]]]:
        """Ordered image rows for many properties. {property_id: [rows]}."""
        return await self._run_sync(self._sync_get_property_images_batch, property_ids)  # type: ignore[arg-type]

    async def add_property_image(
        self,
        property_id: str,
        url: str,
        sort_order: int = 0,
        is_featured: bool = False,
    ) -> Optional[Dict[str, Any]]:
        if not self.client:
            return None

        def _insert():
            res = (
                self.client.table("property_images")
                .insert({"property_id": property_id, "url": url, "sort_order": sort_order, "is_featured": is_featured})
                .execute()
            )
            return res.data[0] if res.data else None

        try:
            return await self._run_sync(_insert)
        except Exception as exc:
            logger.debug("add_property_image failed: {}", exc)
            return None

    async def add_property_images(self, property_id: str, images: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Attach an ordered image gallery; return an empty list only when none were supplied."""
        if not images:
            return []
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot save property images.")

        rows = [
            {
                "property_id": property_id,
                "url": im.get("url") if isinstance(im, dict) else str(im),
                "sort_order": int(im.get("sort_order", idx)) if isinstance(im, dict) else idx,
                "is_featured": bool(im.get("is_featured", False)) if isinstance(im, dict) else False,
            }
            for idx, im in enumerate(images)
        ]
        # Promote the first image to featured if none explicitly featured.
        if not any(r["is_featured"] for r in rows) and rows:
            rows[0]["is_featured"] = True

        def _insert():
            response = (
                self.client.table("property_images")
                .upsert(rows, on_conflict="property_id,sort_order")
                .execute()
            )
            return response.data or []

        try:
            return await self._run_sync(_insert)
        except Exception:
            logger.exception("Failed to save property images | property_id={}", property_id)
            raise

    # ═══════════════════════════════════════════════════════════════════════════
    # Agents
    # ═══════════════════════════════════════════════════════════════════════════

    def _sync_get_agents_by_ids(self, agent_ids: List[str]) -> Dict[str, Dict[str, Any]]:
        """Synchronously fetch requested agent rows; only genuine misses return an empty mapping."""
        if not agent_ids:
            return {}
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot fetch agents by ID.")
        try:
            rows = self.client.table("agents").select("*").in_("id", agent_ids).execute().data or []
        except Exception:
            logger.exception("Failed to fetch agents by IDs | count={}", len(agent_ids))
            raise
        return {str(agent["id"]): agent for agent in rows}

    async def get_agent(self, agent_id: Optional[str]) -> Optional[Dict[str, Any]]:
        """Fetch a listing agent; return None only when no ID or no row exists."""
        if not agent_id:
            return None
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot fetch a listing agent.")

        def _get():
            response = (
                self.client.table("agents")
                .select("*")
                .eq("id", agent_id)
                .maybe_single()
                .execute()
            )
            return response.data

        try:
            return await self._run_sync(_get)
        except Exception:
            logger.exception("Failed to fetch listing agent | agent_id={}", agent_id)
            raise

    async def get_agents_by_ids(self, agent_ids: List[str]) -> Dict[str, Dict[str, Any]]:
        """Fetch matching agent records; empty input or missing rows returns an empty mapping."""
        if not agent_ids:
            return {}
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot fetch agents by ID.")
        return await self._run_sync(self._sync_get_agents_by_ids, agent_ids)  # type: ignore[arg-type]

    async def upsert_agent(self, agent_data: Dict[str, Any]) -> Dict[str, Any]:
        """Find-or-create a listing agent and return the persisted row."""
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot save a listing agent.")

        allowed = {"first_name", "last_name", "email", "phone", "agency_name", "bio", "is_verified", "avatar_url"}
        base = {k: v for k, v in agent_data.items() if k in allowed and v is not None}
        phone = base.get("phone")
        email = base.get("email")

        def _upsert():
            found = None
            if phone:
                r = self.client.table("agents").select("*").eq("phone", phone).maybe_single().execute()
                found = getattr(r, "data", None) or None
            if not found and email:
                r = self.client.table("agents").select("*").eq("email", email).maybe_single().execute()
                found = getattr(r, "data", None) or None
            if found:
                response = self.client.table("agents").update(base).eq("id", found["id"]).execute()
            else:
                response = self.client.table("agents").insert(base).execute()

            if not response.data:
                raise RuntimeError("Supabase agent upsert returned no row.")
            return response.data[0]

        try:
            return await self._run_sync(_upsert)
        except Exception:
            logger.exception(
                "Failed to upsert listing agent | phone_present={} email_present={}",
                bool(phone),
                bool(email),
            )
            raise

    async def get_property_full(self, property_id: str) -> Optional[Dict[str, Any]]:
        """Property row + ordered images + agent profile (single source of truth)."""
        prop = await self.get_property_by_id(property_id)
        if prop is None:
            return None
        images = await self.get_property_images(property_id)
        prop["images"] = images
        agent = None
        if prop.get("agent_id"):
            agent = await self.get_agent(prop["agent_id"])
        prop["agent"] = agent
        return prop

    # ═══════════════════════════════════════════════════════════════════════════
    # Leads / Inquiries  (Property254 "Contact Us" contact form)
    # ═══════════════════════════════════════════════════════════════════════════

    async def record_property_inquiry(
        self,
        customer_phone: str,
        customer_name: Optional[str] = None,
        customer_email: Optional[str] = None,
        property_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        inquiry_type: str = "general",
        message: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        if not self.client:
            return None
        payload = {
            "customer_phone": customer_phone,
            "customer_name": customer_name,
            "customer_email": customer_email,
            "property_id": property_id,
            "agent_id": agent_id,
            "inquiry_type": inquiry_type,
            "message": message,
            "metadata": metadata or {},
        }

        def _insert():
            res = self.client.table("property_inquiries").insert(payload).execute()
            return res.data[0] if res.data else None

        try:
            return await self._run_sync(_insert)
        except Exception as exc:
            logger.warning("record_property_inquiry failed: {}", exc)
            return None

    # ═══════════════════════════════════════════════════════════════════════════
    # Scheduled Viewings / Appointments
    # ═══════════════════════════════════════════════════════════════════════════

    async def create_scheduled_viewing(
        self,
        property_id: Optional[str],
        customer_phone: str,
        customer_name: Optional[str],
        viewing_date: str,
        duration_minutes: int = 30,
        notes: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a viewing and return its persisted row; never fabricate booking IDs."""
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot create a scheduled viewing.")
        if not customer_phone or not customer_phone.strip():
            raise ValueError("customer_phone must not be empty.")
        if not viewing_date or not viewing_date.strip():
            raise ValueError("viewing_date must not be empty.")
        if not 15 <= duration_minutes <= 180:
            raise ValueError("duration_minutes must be between 15 and 180.")

        payload = {
            "property_id": property_id,
            "customer_phone": customer_phone.strip(),
            "customer_name": customer_name,
            "viewing_date": viewing_date,
            "duration_minutes": duration_minutes,
            "status": "confirmed",
            "notes": notes,
        }

        def _insert():
            response = (
                self.client.table("scheduled_viewings")
                .insert(payload)
                .select("*")
                .execute()
            )
            rows = response.data or []
            if not rows or not rows[0].get("id"):
                raise RuntimeError("Supabase viewing insert returned no persisted booking ID.")
            return rows[0]

        try:
            return await self._run_sync(_insert)
        except Exception:
            logger.exception("Failed to create scheduled viewing.")
            raise

    async def get_customer_viewings(
        self,
        customer_phone: str,
        status: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Fetch scheduled viewings; an empty list means no matching bookings."""
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot fetch customer viewings.")

        def _get():
            query = self.client.table("scheduled_viewings").select(
                "id, property_id, customer_name, viewing_date, duration_minutes, status, notes, created_at"
            ).eq("customer_phone", customer_phone)
            if status:
                query = query.eq("status", status)
            response = query.order("viewing_date", desc=False).execute()
            return response.data or []

        try:
            return await self._run_sync(_get)
        except Exception:
            logger.exception(
                "Failed to fetch customer viewings | status={}",
                status,
            )
            raise

    async def cancel_scheduled_viewing(self, viewing_id: str, customer_phone: str) -> bool:
        """Cancel a customer's viewing; only a genuine ownership miss returns False.

        Repeating a cancellation is idempotent: an already-cancelled booking
        owned by the supplied customer still returns True.
        """
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot cancel a scheduled viewing.")
        if not viewing_id or not viewing_id.strip():
            raise ValueError("viewing_id must not be empty.")
        if not customer_phone or not customer_phone.strip():
            raise ValueError("customer_phone must not be empty.")

        normalized_phone = customer_phone.strip()
        normalized_viewing_id = viewing_id.strip()

        def _cancel():
            response = (
                self.client.table("scheduled_viewings")
                .update({"status": "cancelled"})
                .eq("id", normalized_viewing_id)
                .eq("customer_phone", normalized_phone)
                .neq("status", "cancelled")
                .select("id")
                .execute()
            )
            if response.data:
                return True

            # No updated row can mean either an ownership miss or an earlier
            # successful cancellation. Read the same owner-scoped row to tell.
            existing = (
                self.client.table("scheduled_viewings")
                .select("id, status")
                .eq("id", normalized_viewing_id)
                .eq("customer_phone", normalized_phone)
                .maybe_single()
                .execute()
            )
            row = existing.data
            return bool(row and row.get("status") == "cancelled")

        try:
            return await self._run_sync(_cancel)
        except Exception:
            logger.exception("Failed to cancel scheduled viewing.")
            raise

    # ═══════════════════════════════════════════════════════════════════════════
    # M-Pesa Transactions
    # ═══════════════════════════════════════════════════════════════════════════

    async def save_mpesa_transaction(
        self,
        checkout_request_id: str,
        data: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Persist an M-Pesa transaction and return its confirmed durable row."""
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot save an M-Pesa transaction.")
        if not checkout_request_id or not checkout_request_id.strip():
            raise ValueError("checkout_request_id must not be empty.")
        if "checkout_request_id" in data and data["checkout_request_id"] != checkout_request_id:
            raise ValueError("Transaction payload checkout_request_id does not match the target record.")

        payload = {"checkout_request_id": checkout_request_id.strip(), **data}

        def _save():
            response = (
                self.client.table("mpesa_transactions")
                .upsert(payload)
                .select("*")
                .execute()
            )
            rows = response.data or []
            if not rows:
                raise RuntimeError("Supabase M-Pesa transaction upsert returned no row.")
            return rows[0]

        try:
            return await self._run_sync(_save)
        except Exception:
            logger.exception("Failed to persist M-Pesa transaction.")
            raise

    async def create_mpesa_transaction_if_absent(
        self,
        checkout_request_id: str,
        data: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Create a pending transaction without overwriting a callback that won the race."""
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot create an M-Pesa transaction.")
        if not checkout_request_id or not checkout_request_id.strip():
            raise ValueError("checkout_request_id must not be empty.")
        if "checkout_request_id" in data and data["checkout_request_id"] != checkout_request_id:
            raise ValueError("Transaction payload checkout_request_id does not match the target record.")

        payload = {"checkout_request_id": checkout_request_id.strip(), **data}

        def _insert_if_absent():
            response = (
                self.client.table("mpesa_transactions")
                .upsert(payload, ignore_duplicates=True)
                .select("*")
                .execute()
            )
            rows = response.data or []
            return rows[0] if rows else None

        try:
            created = await self._run_sync(_insert_if_absent)
            if created is not None:
                return created

            # A callback may have inserted the terminal transaction before the
            # STK response handler writes its pending state. Read and return that
            # existing row rather than overwriting it.
            existing = await self.get_mpesa_transaction(checkout_request_id)
            if existing is not None:
                # A failure callback can arrive before the STK response handler
                # knows the customer phone and merchant metadata. Enrich missing
                # fields without changing the state that the callback persisted.
                enrichment = {
                    key: value
                    for key, value in payload.items()
                    if key != "state" and existing.get(key) is None and value is not None
                }
                if enrichment:
                    response = (
                        self.client.table("mpesa_transactions")
                        .update(enrichment)
                        .eq("checkout_request_id", checkout_request_id.strip())
                        .select("*")
                        .execute()
                    )
                    rows = response.data or []
                    if rows:
                        return rows[0]
                    refreshed = await self.get_mpesa_transaction(checkout_request_id)
                    if refreshed is not None:
                        return refreshed
                    raise RuntimeError("Existing M-Pesa transaction disappeared while adding missing metadata.")
                return existing
            raise RuntimeError("M-Pesa transaction insert returned no row and no existing transaction was found.")
        except Exception:
            logger.exception("Failed to create M-Pesa transaction without overwriting an existing record.")
            raise

    async def get_mpesa_transaction(self, checkout_request_id: str) -> Optional[Dict[str, Any]]:
        """Fetch a transaction; return None only when a successful query finds no row."""
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot fetch an M-Pesa transaction.")
        if not checkout_request_id or not checkout_request_id.strip():
            raise ValueError("checkout_request_id must not be empty.")

        def _get():
            response = (
                self.client.table("mpesa_transactions")
                .select("*")
                .eq("checkout_request_id", checkout_request_id.strip())
                .maybe_single()
                .execute()
            )
            return response.data

        try:
            return await self._run_sync(_get)
        except Exception:
            logger.exception("Failed to fetch M-Pesa transaction.")
            raise

    async def check_payment_history(self, phone_number: str) -> bool:
        """Return whether a customer has a successful payment; query failures raise."""
        if not self.client:
            raise RuntimeError("Supabase client is not configured; cannot check payment history.")

        def _check():
            response = (
                self.client.table("mpesa_transactions")
                .select("checkout_request_id")
                .eq("phone_number", phone_number)
                .eq("state", "success")
                .limit(1)
                .execute()
            )
            return bool(response.data)

        try:
            return await self._run_sync(_check)
        except Exception:
            logger.exception("Failed to check payment history.")
            raise


db = DatabaseClient()

