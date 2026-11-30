"""
Customer support and listing-agent contact tools for Realtors Round Tables.
"""

from __future__ import annotations

from typing import Any, Literal
from urllib.parse import quote

from langchain_core.tools import tool
from loguru import logger
from pydantic import BaseModel, ConfigDict, EmailStr, Field

from src.services.db import db


COMPANY_NAME = "Realtors Round Tables"
WEBSITE_URL = "https://realtorsroundtables.co.ke"
EXECUTIVE_NAME = "Simon"
EXECUTIVE_PHONE = "0701454854"
EXECUTIVE_PHONE_INTL = "+254 701 454 854"
EXECUTIVE_WHATSAPP = "https://wa.me/254701454854"
EXECUTIVE_TEL = "tel:+254701454854"
DEFAULT_EXECUTIVE_MESSAGE = (
    "Hello Simon, I'd like to inquire about properties at Realtors Round Tables."
)


class ContactSupportSchema(BaseModel):
    """Input schema for the get_support_contact tool."""

    model_config = ConfigDict(extra="forbid")

    property_id: str | None = Field(
        default=None,
        min_length=1,
        description="Optional property ID when the customer asks about its listing agent.",
    )
    inquiry_topic: str | None = Field(
        default=None,
        min_length=1,
        description="Brief reason for requesting contact details.",
    )


class PropertyContactRecord(BaseModel):
    """Validated subset of a property row needed for agent contact lookup."""

    model_config = ConfigDict(extra="ignore")

    id: str
    title: str | None = None
    agent_id: str | None = None


class AgentContactRecord(BaseModel):
    """Validated subset of an agent row needed for customer contact."""

    model_config = ConfigDict(extra="ignore")

    first_name: str | None = None
    last_name: str | None = None
    phone: str | None = None
    email: EmailStr | None = None


class ExecutiveContact(BaseModel):
    name: str
    role: str
    phone: str
    international_phone: str
    whatsapp_link: str
    tel_link: str


class ListingAgentContact(BaseModel):
    status: Literal["found", "unassigned", "agent_profile_not_found"]
    property_title: str | None = None
    agent_id: str | None = None
    name: str | None = None
    phone: str | None = None
    email: EmailStr | None = None
    whatsapp_link: str | None = None


class PropertyLookupResult(BaseModel):
    status: Literal["not_found"]
    property_id: str


class ContactSupportResult(BaseModel):
    status: Literal["success"] = "success"
    company: str = COMPANY_NAME
    website: str = WEBSITE_URL
    customer_service_executive: ExecutiveContact
    listing_agent: ListingAgentContact | None = None
    property_lookup: PropertyLookupResult | None = None


def _format_wa_link(phone: str, message: str | None = None) -> str:
    """Normalize a Kenyan phone number for a WhatsApp deep link."""
    digits = "".join(character for character in phone if character.isdigit())

    if digits.startswith("0") and len(digits) == 10:
        digits = "254" + digits[1:]
    elif len(digits) == 9 and digits.startswith("7"):
        digits = "254" + digits
    elif len(digits) == 9 and not digits.startswith("254"):
        digits = "254" + digits

    link = f"https://wa.me/{digits}"
    return f"{link}?text={quote(message)}" if message else link


def _agent_display_name(agent: AgentContactRecord) -> str | None:
    """Build a display name from the optional name fields returned by the database."""
    parts = (agent.first_name, agent.last_name)
    name = " ".join(part.strip() for part in parts if part and part.strip())
    return name or None


async def _get_support_contact(
    payload: ContactSupportSchema,
) -> ContactSupportResult:
    """Build validated support contact data from trusted application records."""
    result = ContactSupportResult(
        customer_service_executive=ExecutiveContact(
            name=EXECUTIVE_NAME,
            role="Customer Service Executive",
            phone=EXECUTIVE_PHONE,
            international_phone=EXECUTIVE_PHONE_INTL,
            whatsapp_link=_format_wa_link(
                EXECUTIVE_PHONE,
                DEFAULT_EXECUTIVE_MESSAGE,
            ),
            tel_link=EXECUTIVE_TEL,
        )
    )

    if payload.property_id is None:
        logger.info(
            "Provided general support contact | topic={}",
            payload.inquiry_topic,
        )
        return result

    property_row = await db.get_property_by_id(payload.property_id)
    if property_row is None:
        result.property_lookup = PropertyLookupResult(
            status="not_found",
            property_id=payload.property_id,
        )
        logger.warning(
            "Support contact property lookup returned no record | property_id={}",
            payload.property_id,
        )
        return result

    property_record = PropertyContactRecord.model_validate(property_row)

    if property_record.agent_id is None:
        result.listing_agent = ListingAgentContact(
            status="unassigned",
            property_title=property_record.title,
        )
        logger.info(
            "Property has no assigned listing agent | property_id={}",
            property_record.id,
        )
        return result

    agent_row = await db.get_agent(property_record.agent_id)
    if agent_row is None:
        result.listing_agent = ListingAgentContact(
            status="agent_profile_not_found",
            property_title=property_record.title,
            agent_id=property_record.agent_id,
        )
        logger.warning(
            "Listing agent profile not found | property_id={} agent_id={}",
            property_record.id,
            property_record.agent_id,
        )
        return result

    agent = AgentContactRecord.model_validate(agent_row)
    name = _agent_display_name(agent)

    result.listing_agent = ListingAgentContact(
        status="found",
        property_title=property_record.title,
        agent_id=property_record.agent_id,
        name=name or "Listing agent",
        phone=agent.phone,
        email=agent.email,
        whatsapp_link=(
            _format_wa_link(
                agent.phone,
                f"Hello {name or 'listing agent'}, I am inquiring about "
                f"'{property_record.title or 'the property'}'.",
            )
            if agent.phone
            else None
        ),
    )

    logger.info(
        "Provided listing-agent contact | property_id={} agent_id={} topic={}",
        property_record.id,
        property_record.agent_id,
        payload.inquiry_topic,
    )
    return result


@tool(args_schema=ContactSupportSchema)
async def get_support_contact(
    property_id: str | None = None,
    inquiry_topic: str | None = None,
) -> dict[str, Any]:
    """
    Provide official contact details for the Customer Service Executive or a listing agent.

    Use this tool when a customer asks to speak with a person, requests a phone number,
    or needs human assistance. Supply property_id only when the customer is asking about
    a specific listing and its assigned agent.

    A property lookup that finds no listing, no assigned agent, or no agent profile is
    reported explicitly. Database and validation failures are allowed to surface rather
    than being disguised as a successful contact lookup.
    """
    payload = ContactSupportSchema(
        property_id=property_id,
        inquiry_topic=inquiry_topic,
    )
    result = await _get_support_contact(payload)
    return result.model_dump(mode="json", exclude_none=True)
