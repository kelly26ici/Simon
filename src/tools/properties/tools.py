"""
Agent-facing property tools for the LangChain agent.

Structured property search, semantic property search, property details, and property
comparison, and staff-only listing creation are native LangChain tools with Pydantic-validated
inputs, database records, and structured output. Other sensitive write tools remain on the transitional adapter.

Data-model notes (Property254-compatible, see SQl/schema.sql):
    * Listing agent lives in the normalized `agents` table, referenced by
      `agent_id` — it is JOINed in at read time, not denormalized on the row.
    * Images live in the `property_images` table (ordered gallery + featured),
      also JOINed at read time.
    * Feature booleans (garden, pool, pet-friendly, gated community, parking)
      are folded into the `amenities` tag array.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Literal

from langchain.tools import ToolRuntime
from langchain_core.tools import tool
from loguru import logger
from pydantic import BaseModel, ConfigDict, Field

from src.tools.registry import registry
from src.tools.properties.schemas import (
	SearchPropertiesSchema,
	SemanticSearchSchema,
	PropertyType,
	ListingType,
	PricePeriod,
	SortBy,
	SortOrder,
	GetPropertyDetailsSchema,
	ComparePropertiesSchema,
	CreatePropertySchema,
)
from src.tools.properties import semantic_search, index_property
from src.services.db import db


# ── Shared Simon defaults ────────────────────────────────────────────────────

COMPANY_NAME = "Realtors Round Tables"
WEBSITE_URL = "https://realtorsroundtables.co.ke"
DEFAULT_AGENT_NAME = "Simon | Realtors Round Tables"
DEFAULT_AGENT_PHONE = "0701454854"
DEFAULT_AGENT_EMAIL = "info@realtorsroundtables.co.ke"
DEFAULT_AGENT_WA = "https://wa.me/254701454854"


def _wa_link(phone: str) -> str:
	"""Build a clickable WhatsApp link from a phone number string."""
	if not phone:
		return DEFAULT_AGENT_WA
	digits = "".join(ch for ch in phone if ch.isdigit())
	if digits.startswith("254") and len(digits) == 12:
		pass
	elif digits.startswith("0") and len(digits) == 10:
		digits = "254" + digits[1:]
	elif len(digits) == 9 and digits.startswith("7"):
		digits = "254" + digits
	return f"https://wa.me/{digits}"


def _summarize_property(p: Dict[str, Any]) -> Dict[str, Any]:
	"""Validate and serialize one concise property summary."""
	record = PropertySearchRecord.model_validate(p)
	image_urls = [
		image.url if isinstance(image, PropertyImageRecord) else image
		for image in (record.images or [])
		if isinstance(image, str)
		or (isinstance(image, PropertyImageRecord) and image.url is not None)
	]
	amenities = record.amenities[:6] if record.amenities is not None else None
	summary = PropertySearchSummary(
		id=record.id,
		title=record.title,
		price=record.price,
		currency=record.currency,
		price_period=record.price_period,
		bedrooms=record.bedrooms,
		bathrooms=record.bathrooms,
		property_type=record.property_type,
		property_subtype=record.property_subtype,
		listing_type=record.listing_type,
		location=record.location,
		city=record.city,
		country=record.country,
		amenities=amenities,
		image=image_urls[0] if image_urls else None,
		agent_id=record.agent_id,
		score=record.score,
	)
	output = summary.model_dump(mode="json")
	if record.score is None:
		output.pop("score")
	return output


# ═══════════════════════════════════════════════════════════════════════════════
# Tool 1: Structured Filter Search
# ═══════════════════════════════════════════════════════════════════════════════

async def _search_properties(
	payload: SearchPropertiesSchema,
) -> PropertySearchPage:
	"""Execute a validated structured search and validate every returned row."""
	filters: Dict[str, Any] = {}

	if payload.property_type is not None:
		filters["property_type"] = payload.property_type.value
	if payload.listing_type is not None:
		filters["listing_type"] = payload.listing_type.value
	if payload.price_period is not None:
		filters["price_period"] = payload.price_period.value
	if payload.property_subtype:
		filters["property_subtype"] = payload.property_subtype
	if payload.location:
		filters["location"] = payload.location
	if payload.city:
		filters["city"] = payload.city
	if payload.town:
		filters["town"] = payload.town
	if payload.country:
		filters["country"] = payload.country
	if payload.bedrooms is not None:
		filters["bedrooms"] = payload.bedrooms
	if payload.bathrooms is not None:
		filters["bathrooms"] = payload.bathrooms
	if payload.furnished is not None:
		filters["furnished"] = payload.furnished
	if payload.min_price is not None:
		filters["min_price"] = payload.min_price
	if payload.max_price is not None:
		filters["max_price"] = payload.max_price
	if payload.min_bedrooms is not None:
		filters["min_bedrooms"] = payload.min_bedrooms
	if payload.min_sqm is not None:
		filters["min_sqm"] = payload.min_sqm
	if payload.max_sqm is not None:
		filters["max_sqm"] = payload.max_sqm
	if payload.min_lot_size_sqm is not None:
		filters["min_lot_size_sqm"] = payload.min_lot_size_sqm
	if payload.max_lot_size_sqm is not None:
		filters["max_lot_size_sqm"] = payload.max_lot_size_sqm
	if payload.amenities:
		filters["amenities"] = payload.amenities

	filters["sort_by"] = payload.sort_by.value
	filters["sort_order"] = payload.sort_order.value
	filters["limit"] = payload.limit
	filters["offset"] = payload.offset

	logger.info("Structured property search | filters={}", filters)
	try:
		rows = await db.search_properties_advanced(**filters, include_images=True)
	except Exception:
		logger.exception("Structured property search failed")
		raise

	summaries = [_summarize_property(row) for row in rows]
	result = PropertySearchPage(
		total=len(summaries),
		limit=payload.limit,
		offset=payload.offset,
		results=summaries,
	)
	logger.success("Structured property search succeeded | found={} properties", len(summaries))
	return result


@tool(args_schema=SearchPropertiesSchema)
async def search_properties(
	property_type: PropertyType | None = None,
	listing_type: ListingType | None = None,
	price_period: PricePeriod | None = None,
	property_subtype: str | None = None,
	min_price: float | None = None,
	max_price: float | None = None,
	bedrooms: int | None = None,
	min_bedrooms: int | None = None,
	bathrooms: int | None = None,
	min_sqm: float | None = None,
	max_sqm: float | None = None,
	min_lot_size_sqm: float | None = None,
	max_lot_size_sqm: float | None = None,
	location: str | None = None,
	town: str | None = None,
	city: str | None = None,
	country: str | None = None,
	amenities: List[str] | None = None,
	furnished: bool | None = None,
	sort_by: SortBy = SortBy.price,
	sort_order: SortOrder = SortOrder.asc,
	limit: int = 5,
	offset: int = 0,
) -> Dict[str, Any]:
	"""
	Search available properties using measurable requirements such as price,
	bedrooms, location, property type, listing purpose, size, and amenities.

	Use this for specific requirements (for example, a two-bedroom apartment
	in Kilimani under KES 15 million). Use semantic_search_properties instead
	for vague or lifestyle-based descriptions.

	Returns a paginated list of validated property summaries. A valid search with
	no matches returns an empty results list. Database failures and malformed
	property rows are surfaced rather than disguised as zero matches.
	"""
	payload = SearchPropertiesSchema(
		property_type=property_type,
		listing_type=listing_type,
		price_period=price_period,
		property_subtype=property_subtype,
		min_price=min_price,
		max_price=max_price,
		bedrooms=bedrooms,
		min_bedrooms=min_bedrooms,
		bathrooms=bathrooms,
		min_sqm=min_sqm,
		max_sqm=max_sqm,
		min_lot_size_sqm=min_lot_size_sqm,
		max_lot_size_sqm=max_lot_size_sqm,
		location=location,
		town=town,
		city=city,
		country=country,
		amenities=amenities,
		furnished=furnished,
		sort_by=sort_by,
		sort_order=sort_order,
		limit=limit,
		offset=offset,
	)
	result = await _search_properties(payload)
	return result.model_dump(mode="json")


# ═══════════════════════════════════════════════════════════════════════════════
# Tool 2: Semantic (Natural Language) Search
# ═══════════════════════════════════════════════════════════════════════════════

async def _semantic_search_properties(
	payload: SemanticSearchSchema,
) -> SemanticPropertySearchPage:
	"""Run semantic retrieval and validate every Qdrant property payload."""
	logger.info("Semantic search | query='{}' limit={}", payload.query, payload.limit)

	try:
		results = await semantic_search(
			query=payload.query,
			limit=payload.limit,
			price_min=payload.min_price,
			price_max=payload.max_price,
			city=payload.city,
			location=payload.location,
			property_type=payload.property_type.value if payload.property_type else None,
			listing_type=payload.listing_type.value if payload.listing_type else None,
			price_period=payload.price_period.value if payload.price_period else None,
			property_subtype=payload.property_subtype,
			town=payload.town,
			country=payload.country,
			bedrooms=payload.bedrooms,
		)
	except Exception:
		logger.exception("Semantic property search failed | query='{}'", payload.query)
		raise

	if not results:
		message = (
			"No properties matched your description. Try broadening your search "
			"or using search_properties with specific filters."
		)
		logger.info("Semantic property search returned no matches | query='{}'", payload.query)
		return SemanticPropertySearchPage(
			total=0,
			query=payload.query,
			message=message,
			results=[],
		)

	summaries = [_summarize_property(property_row) for property_row in results]
	logger.success(
		"Semantic property search succeeded | query='{}' found={}",
		payload.query,
		len(summaries),
	)
	return SemanticPropertySearchPage(
		total=len(summaries),
		query=payload.query,
		results=summaries,
	)


@tool(args_schema=SemanticSearchSchema)
async def semantic_search_properties(
	query: str,
	limit: int = 5,
	min_price: float | None = None,
	max_price: float | None = None,
	location: str | None = None,
	city: str | None = None,
	property_type: PropertyType | None = None,
	listing_type: ListingType | None = None,
	price_period: PricePeriod | None = None,
	property_subtype: str | None = None,
	bedrooms: int | None = None,
	town: str | None = None,
	country: str | None = None,
) -> Dict[str, Any]:
	"""
	Find properties by natural-language meaning using Cloudflare embeddings
	and Qdrant vector similarity.

	Use this for descriptions of lifestyle, atmosphere, or preferences such as
	a quiet family home near schools. Use search_properties for exact measurable
	requirements like a fixed price ceiling or exact room count.

	Valid searches with no matches return an empty results list. Embedding,
	vector-store, and malformed-record failures are surfaced as tool errors.
	"""
	payload = SemanticSearchSchema(
		query=query,
		limit=limit,
		min_price=min_price,
		max_price=max_price,
		location=location,
		city=city,
		property_type=property_type,
		listing_type=listing_type,
		price_period=price_period,
		property_subtype=property_subtype,
		bedrooms=bedrooms,
		town=town,
		country=country,
	)
	page = await _semantic_search_properties(payload)
	result = page.model_dump(mode="json")
	if page.message is None:
		result.pop("message")
	return result


# ═══════════════════════════════════════════════════════════════════════════════
# Tool 3: Get Property Details
# ═══════════════════════════════════════════════════════════════════════════════

class PropertyImageRecord(BaseModel):
	"""Validated property image record returned by the database."""
	model_config = ConfigDict(extra="ignore")
	url: str | None = None


class PropertySearchRecord(BaseModel):
	"""Validated property row used to build concise search results."""
	model_config = ConfigDict(extra="ignore")

	id: str
	title: str
	price: Decimal = Field(ge=0)
	currency: str = "KES"
	price_period: str | None = None
	bedrooms: int | None = None
	bathrooms: int | None = None
	property_type: str | None = None
	property_subtype: str | None = None
	listing_type: str | None = None
	location: str | None = None
	city: str | None = None
	country: str | None = None
	amenities: list[str] | None = Field(default_factory=list)
	images: list[PropertyImageRecord | str] | None = Field(default_factory=list)
	agent_id: str | None = None
	score: float | None = None


class PropertySearchSummary(BaseModel):
	"""Structured property search result returned to the agent."""
	id: str
	title: str
	price: Decimal
	currency: str
	price_period: str | None = None
	bedrooms: int | None = None
	bathrooms: int | None = None
	property_type: str | None = None
	property_subtype: str | None = None
	listing_type: str | None = None
	location: str | None = None
	city: str | None = None
	country: str | None = None
	amenities: list[str] | None = None
	image: str | None = None
	agent_id: str | None = None
	score: float | None = None


class PropertySearchPage(BaseModel):
	"""Paginated property search response."""
	total: int
	limit: int
	offset: int
	results: list[PropertySearchSummary]


class SemanticPropertySearchPage(BaseModel):
	"""Structured response for semantic property retrieval."""
	total: int
	query: str
	results: list[PropertySearchSummary]
	message: str | None = None


class PropertyComparisonRecord(BaseModel):
	"""Validated Supabase property row used for side-by-side comparison."""
	model_config = ConfigDict(extra="ignore")
	id: str
	title: str
	property_type: str | None = None
	property_subtype: str | None = None
	listing_type: str | None = None
	price_period: str | None = None
	price: Decimal = Field(ge=0)
	bedrooms: int | None = Field(default=None, ge=0)
	bathrooms: int | None = Field(default=None, ge=0)
	square_meters: Decimal | None = Field(default=None, ge=0)
	lot_size_sqm: Decimal | None = Field(default=None, ge=0)
	location: str | None = None
	city: str | None = None
	town: str | None = None
	country: str | None = None
	amenities: list[str] | None = Field(default_factory=list)
	furnished: bool | None = None
	year_built: int | None = None
	description: str | None = None


class PropertyComparisonSummary(BaseModel):
	"""Typed comparison row returned to the agent."""
	id: str
	title: str
	property_type: str | None = None
	property_subtype: str | None = None
	listing_type: str | None = None
	price_period: str | None = None
	price: Decimal
	price_per_sqm: Decimal | None = None
	bedrooms: int | None = None
	bathrooms: int | None = None
	square_meters: Decimal | None = None
	lot_size_sqm: Decimal | None = None
	location: str | None = None
	city: str | None = None
	town: str | None = None
	country: str | None = None
	amenities: list[str] = Field(default_factory=list)
	furnished: bool | None = None
	year_built: int | None = None
	description: str | None = None


class BestValueSummary(BaseModel):
	title: str
	price_per_sqm: Decimal


class MostSpaciousSummary(BaseModel):
	title: str
	square_meters: Decimal


class BestForFamiliesSummary(BaseModel):
	title: str
	bedrooms: int | None = None
	family_friendly_amenities: list[str]


class PropertyComparisonAnalysis(BaseModel):
	best_value: BestValueSummary | None = None
	most_spacious: MostSpaciousSummary | None = None
	best_for_families: BestForFamiliesSummary
	common_amenities: list[str]
	unique_amenities: dict[str, list[str]]


class PropertyComparisonPage(BaseModel):
	"""Structured outcome for a two-to-four property comparison."""
	status: Literal["success", "not_found", "insufficient_matches"]
	compared: int
	missing_ids: list[str]
	properties: list[PropertyComparisonSummary]
	analysis: PropertyComparisonAnalysis | None = None
	message: str | None = None


class ListingAgentRecord(BaseModel):
	"""Validated listing-agent fields returned with a property."""
	model_config = ConfigDict(extra="ignore")
	first_name: str | None = None
	last_name: str | None = None
	phone: str | None = None
	email: str | None = None
	agency_name: str | None = None


class PropertyDetailsRecord(BaseModel):
	"""Validated database record needed to construct public property details."""
	model_config = ConfigDict(extra="ignore")
	id: str
	title: str
	description: str | None = None
	property_type: str | None = None
	property_subtype: str | None = None
	listing_type: str | None = None
	price_period: str | None = None
	price: Decimal = Field(ge=0)
	currency: str = "KES"
	price_per_sqm: Decimal | None = None
	bedrooms: int | None = None
	bathrooms: int | None = None
	square_meters: float | None = None
	lot_size_sqm: float | None = None
	plot_dimensions: str | None = None
	land_size_raw: str | None = None
	year_built: int | None = None
	floor_number: int | None = None
	total_floors: int | None = None
	location: str | None = None
	address: str | None = None
	town: str | None = None
	city: str | None = None
	county: str | None = None
	country: str | None = None
	latitude: float | None = None
	longitude: float | None = None
	amenities: list[str] = Field(default_factory=list)
	furnished: bool = False
	images: list[PropertyImageRecord | str] = Field(default_factory=list)
	video_url: str | None = None
	agent_id: str | None = None
	agent: ListingAgentRecord | None = None


class ListingAgentDetails(BaseModel):
	"""Listing-agent details; company support is deliberately kept separate."""
	status: Literal["found", "unassigned", "profile_not_found"]
	name: str | None = None
	phone: str | None = None
	email: str | None = None
	agency_name: str | None = None
	whatsapp_link: str | None = None


class CustomerServiceExecutiveDetails(BaseModel):
	name: str
	phone: str
	whatsapp: str
	website: str


class PropertyDetailsOutput(BaseModel):
	"""Typed, JSON-safe public details for one property."""
	id: str
	title: str
	description: str | None = None
	property_type: str | None = None
	property_subtype: str | None = None
	listing_type: str | None = None
	price_period: str | None = None
	price: Decimal
	currency: str
	price_per_sqm: Decimal | None = None
	bedrooms: int | None = None
	bathrooms: int | None = None
	square_meters: Decimal | None = None
	lot_size_sqm: Decimal | None = None
	plot_dimensions: str | None = None
	land_size_raw: str | None = None
	year_built: int | None = None
	floor_number: int | None = None
	total_floors: int | None = None
	location: str | None = None
	address: str | None = None
	town: str | None = None
	city: str | None = None
	county: str | None = None
	country: str | None = None
	latitude: float | None = None
	longitude: float | None = None
	amenities: list[str]
	furnished: bool
	images: list[str]
	featured_image: str | None = None
	video_url: str | None = None
	agent_id: str | None = None
	listing_agent: ListingAgentDetails
	customer_service_executive: CustomerServiceExecutiveDetails


class PropertyDetailsResult(BaseModel):
	"""Structured success or not-found result for a property detail lookup."""
	status: Literal["success", "not_found"]
	property_id: str
	property: PropertyDetailsOutput | None = None
	error: str | None = None


async def _get_property_details(
	payload: GetPropertyDetailsSchema,
) -> PropertyDetailsResult:
	"""Fetch and validate one property record before creating its response."""
	logger.info("Fetching details for property ID: {}", payload.property_id)
	try:
		property_row = await db.get_property_full(payload.property_id)
	except Exception:
		logger.exception(
			"Property detail lookup failed | property_id={}",
			payload.property_id,
		)
		raise

	if property_row is None:
		message = (
			f"Property with ID '{payload.property_id}' was not found. "
			"It may have been sold or removed."
		)
		logger.warning("Property with ID '{}' was not found", payload.property_id)
		return PropertyDetailsResult(
			status="not_found",
			property_id=payload.property_id,
			error=message,
		)

	property_record = PropertyDetailsRecord.model_validate(property_row)
	image_urls = [
		image.url if isinstance(image, PropertyImageRecord) else image
		for image in property_record.images
		if isinstance(image, str)
		or (isinstance(image, PropertyImageRecord) and image.url is not None)
	]

	if property_record.agent is None:
		listing_agent = ListingAgentDetails(
			status="profile_not_found" if property_record.agent_id else "unassigned"
		)
	else:
		agent = property_record.agent
		agent_name = " ".join(
			part.strip()
			for part in (agent.first_name, agent.last_name)
			if part and part.strip()
		)
		listing_agent = ListingAgentDetails(
			status="found",
			name=agent_name or "Listing agent",
			phone=agent.phone,
			email=agent.email,
			agency_name=agent.agency_name,
			whatsapp_link=_wa_link(agent.phone) if agent.phone else None,
		)

	property_details = PropertyDetailsOutput(
		id=property_record.id,
		title=property_record.title,
		description=property_record.description,
		property_type=property_record.property_type,
		property_subtype=property_record.property_subtype,
		listing_type=property_record.listing_type,
		price_period=property_record.price_period,
		price=property_record.price,
		currency=property_record.currency,
		price_per_sqm=property_record.price_per_sqm,
		bedrooms=property_record.bedrooms,
		bathrooms=property_record.bathrooms,
		square_meters=property_record.square_meters,
		lot_size_sqm=property_record.lot_size_sqm,
		plot_dimensions=property_record.plot_dimensions,
		land_size_raw=property_record.land_size_raw,
		year_built=property_record.year_built,
		floor_number=property_record.floor_number,
		total_floors=property_record.total_floors,
		location=property_record.location,
		address=property_record.address,
		town=property_record.town,
		city=property_record.city,
		county=property_record.county,
		country=property_record.country,
		latitude=property_record.latitude,
		longitude=property_record.longitude,
		amenities=property_record.amenities,
		furnished=property_record.furnished,
		images=image_urls,
		featured_image=image_urls[0] if image_urls else None,
		video_url=property_record.video_url,
		agent_id=property_record.agent_id,
		listing_agent=listing_agent,
		customer_service_executive=CustomerServiceExecutiveDetails(
			name="Simon",
			phone=DEFAULT_AGENT_PHONE,
			whatsapp=DEFAULT_AGENT_WA,
			website=WEBSITE_URL,
		),
	)
	logger.success(
		"Retrieved property details | property_id={} title='{}'",
		property_record.id,
		property_record.title,
	)
	return PropertyDetailsResult(
		status="success",
		property_id=property_record.id,
		property=property_details,
	)


@tool(args_schema=GetPropertyDetailsSchema)
async def get_property_details(property_id: str) -> Dict[str, Any]:
	"""
	Retrieve complete public information about a specific property by its ID.

	Use this when a customer asks for more information or photos about a listing
	that was already discovered through property search.

	The result includes property attributes, location, amenities, images, and
	customer-service contact. Listing-agent contact is reported separately as
	found, unassigned, or profile_not_found. Company support contact details are
	never substituted for an absent listing agent. Monetary values are serialized
	as decimal strings to preserve precision.
	"""
	payload = GetPropertyDetailsSchema(property_id=property_id)
	result = await _get_property_details(payload)
	return result.model_dump(mode="json")


# ═══════════════════════════════════════════════════════════════════════════════
# Tool 4: Property Comparison
# ═══════════════════════════════════════════════════════════════════════════════

async def _compare_properties(
	payload: ComparePropertiesSchema,
) -> PropertyComparisonPage:
	"""Load requested properties and calculate a typed, decimal-safe comparison."""
	property_records: list[PropertyComparisonRecord] = []
	missing_ids: list[str] = []

	for property_id in payload.property_ids:
		property_row = await db.get_property_by_id(property_id)
		if property_row is None:
			missing_ids.append(property_id)
			continue
		property_records.append(PropertyComparisonRecord.model_validate(property_row))

	if not property_records:
		logger.warning("Property comparison found no matching records | ids={}", payload.property_ids)
		return PropertyComparisonPage(
			status="not_found",
			compared=0,
			missing_ids=missing_ids,
			properties=[],
			message="None of the requested properties were found. They may have been removed or sold.",
		)

	comparison_rows: list[PropertyComparisonSummary] = []
	for property_record in property_records:
		price_per_sqm = None
		if property_record.square_meters is not None and property_record.square_meters > 0:
			price_per_sqm = (
				property_record.price / Decimal(str(property_record.square_meters))
			).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

		comparison_rows.append(
			PropertyComparisonSummary(
				id=property_record.id,
				title=property_record.title,
				property_type=property_record.property_type,
				property_subtype=property_record.property_subtype,
				listing_type=property_record.listing_type,
				price_period=property_record.price_period,
				price=property_record.price,
				price_per_sqm=price_per_sqm,
				bedrooms=property_record.bedrooms,
				bathrooms=property_record.bathrooms,
				square_meters=property_record.square_meters,
				lot_size_sqm=property_record.lot_size_sqm,
				location=property_record.location,
				city=property_record.city,
				town=property_record.town,
				country=property_record.country,
				amenities=property_record.amenities or [],
				furnished=property_record.furnished,
				year_built=property_record.year_built,
				description=property_record.description,
			)
		)

	if len(comparison_rows) < 2:
		logger.warning(
			"Property comparison has insufficient matches | found={} missing_ids={}",
			len(comparison_rows),
			missing_ids,
		)
		return PropertyComparisonPage(
			status="insufficient_matches",
			compared=len(comparison_rows),
			missing_ids=missing_ids,
			properties=comparison_rows,
			message=(
				f"At least 2 valid properties are needed for comparison. "
				f"Only {len(comparison_rows)} was found."
			),
		)

	best_value = min(
		(property_row for property_row in comparison_rows if property_row.price_per_sqm is not None),
		key=lambda property_row: property_row.price_per_sqm,
		default=None,
	)
	properties_with_known_area = [
		property_row for property_row in comparison_rows
		if property_row.square_meters is not None
	]
	most_spacious = max(
		properties_with_known_area,
		key=lambda property_row: property_row.square_meters,
		default=None,
	)

	family_amenity_weights = {
		"garden": 3,
		"gated": 2,
		"pet_allowed": 1,
		"security": 2,
		"parking": 1,
	}

	def family_score(property_row: PropertyComparisonSummary) -> int:
		score = (property_row.bedrooms or 0) * 2 + (property_row.bathrooms or 0)
		amenity_tags = {amenity.lower() for amenity in property_row.amenities}
		return score + sum(
			weight
			for amenity, weight in family_amenity_weights.items()
			if amenity in amenity_tags
		)

	best_for_families = max(comparison_rows, key=family_score)

	amenity_sets = [
		{amenity.lower() for amenity in property_row.amenities}
		for property_row in comparison_rows
	]
	common_amenities = set.intersection(*amenity_sets) if amenity_sets else set()
	unique_amenities = {
		property_row.title: sorted(
			{amenity.lower() for amenity in property_row.amenities} - common_amenities
		)
		for property_row in comparison_rows
	}

	analysis = PropertyComparisonAnalysis(
		best_value=(
			BestValueSummary(
				title=best_value.title,
				price_per_sqm=best_value.price_per_sqm,
			)
			if best_value is not None
			else None
		),
		most_spacious=(
			MostSpaciousSummary(
				title=most_spacious.title,
				square_meters=most_spacious.square_meters,
			)
			if most_spacious is not None
			else None
		),
		best_for_families=BestForFamiliesSummary(
			title=best_for_families.title,
			bedrooms=best_for_families.bedrooms,
			family_friendly_amenities=[
				amenity
				for amenity in family_amenity_weights
				if amenity in {tag.lower() for tag in best_for_families.amenities}
			],
		),
		common_amenities=sorted(common_amenities),
		unique_amenities=unique_amenities,
	)

	logger.success("Property comparison computed successfully | compared={}", len(comparison_rows))
	return PropertyComparisonPage(
		status="success",
		compared=len(comparison_rows),
		missing_ids=missing_ids,
		properties=comparison_rows,
		analysis=analysis,
	)


@tool(args_schema=ComparePropertiesSchema)
async def compare_properties(property_ids: List[str]) -> Dict[str, Any]:
	"""
	Compare two to four listings using validated property details.

	The result includes decimal-safe price and price-per-square-metre values,
	space and family-fit summaries, shared amenities, and amenities unique to
	each property. Database errors are raised; missing records are listed
	explicitly and do not prevent comparing the remaining valid records.
	"""
	payload = ComparePropertiesSchema(property_ids=property_ids)
	result = await _compare_properties(payload)
	response = result.model_dump(mode="json")
	if result.message is None:
		response.pop("message")
	if result.analysis is None:
		response.pop("analysis")
	return response


# ═══════════════════════════════════════════════════════════════════════════════
# Tool 5: Create / Update Property
# ═══════════════════════════════════════════════════════════════════════════════

async def _create_property(payload: CreatePropertySchema) -> Dict[str, Any]:
	"""
	Create or update a property listing in the database. Image attachment and
	Qdrant indexing are reported separately so a partial result is never described
	as fully searchable.

	The listing agent (if provided via the ``agent`` object or ``agent_id``)
	is find-or-created in the normalized ``agents`` table and linked by
	``agent_id``; the image gallery is stored in the ordered ``property_images``
	table.

	Use this tool only for an authenticated staff member adding or updating
	a live listing — e.g. a new home for sale, a rental available for rent, or
	an existing listing's price/amenities. Customer requests cannot authorize
	property writes by themselves.

	Returns the new property's UUID and either a full-success or partial-success outcome.
	"""
	# mode="json" serializes enum values (PropertyType/ListingType/PricePeriod)
	# to their string values so the Supabase client inserts valid enum text.
	prop_data = payload.model_dump(exclude_none=True, mode="json")

	# ── Agent (normalized into `agents`, linked by agent_id) ─────────────
	agent_obj = prop_data.pop("agent", None)
	agent_id = prop_data.pop("agent_id", None)
	if agent_obj and not agent_id:
		agent_row = await db.upsert_agent(agent_obj)
		if agent_row is None:
			raise RuntimeError("Supabase did not return the listing-agent record after saving it.")
		agent_id = str(agent_row["id"])
	if agent_id:
		prop_data["agent_id"] = str(agent_id)

	# ── Images (stored in `property_images`, not on the property row) ────
	images = prop_data.pop("images", None) or []

	logger.info("Creating property | title='{}' type={} listing={}", prop_data["title"], prop_data["property_type"], prop_data["listing_type"])

	result = await db.upsert_property(
		prop_data,
		on_conflict="title,location,price,listing_type,property_type,price_period",
	)
	if result is None:
		raise RuntimeError("Supabase did not return the property row after saving it.")
	prop_id = str(result["id"])

	warnings: list[str] = []
	images_attached: bool | None = None
	if images:
		images_attached = False
		try:
			attached_images = await db.add_property_images(prop_id, images)
			images_attached = len(attached_images) == len(images)
			if not images_attached:
				warnings.append(
					f"Expected {len(images)} property images to be saved, but the database returned {len(attached_images)}."
				)
		except Exception:
			logger.exception("Property row saved but image attachment failed | property_id={}", prop_id)
			warnings.append("The property was saved, but its image gallery could not be attached.")

	# Indexing is a separate best-effort operation after the database write.
	# Report its status explicitly so a saved listing is not misrepresented as searchable.
	try:
		indexed = await index_property(prop_id)
	except Exception:
		logger.exception("Property row saved but Qdrant indexing raised an error | property_id={}", prop_id)
		indexed = False
	if not indexed:
		warnings.append("The property was saved, but semantic search indexing did not complete.")

	status = "partial_success" if warnings else "success"
	logger.log("SUCCESS" if not warnings else "WARNING", "Property write completed | id={} status={}", prop_id, status)
	return {
		"status": status,
		"property_id": prop_id,
		"title": prop_data["title"],
		"agent_id": agent_id,
		"images_attached": images_attached,
		"index_status": "indexed" if indexed else "not_indexed",
		"warnings": warnings,
		"message": (
			f"Property '{prop_data['title']}' was saved and is searchable."
			if not warnings
			else f"Property '{prop_data['title']}' was saved, but some follow-up work did not complete."
		),
	}


def _is_staff_actor(context: Any) -> bool:
	"""Return whether trusted runtime context authorizes staff listing writes."""
	return isinstance(context, dict) and context.get("actor_role") == "staff"


@tool(args_schema=CreatePropertySchema)
async def create_property(runtime: ToolRuntime, **kwargs: Any) -> Dict[str, Any]:
	"""
	Create or update a property listing. This tool is available only to authenticated
	staff. Authorization is read from trusted runtime context, never from model input.
	"""
	context = runtime.context or {}
	if not _is_staff_actor(context):
		logger.warning("Rejected create_property call without staff runtime authorization.")
		return {
			"error": "Property creation is restricted to authenticated staff.",
			"error_type": "forbidden",
			"retry_useful": False,
		}

	payload = CreatePropertySchema.model_validate(kwargs)
	return await _create_property(payload)
