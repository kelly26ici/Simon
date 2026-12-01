from typing import Annotated

from langchain.tools import ToolRuntime, tool
from pydantic import Field
from loguru import logger
from src.tools.registry import registry
from src.tools.memory.schemas import (
    SaveCustomerFactSchema,
    SaveCustomerFactInput,
    UpdateConversationSummarySchema,
    NotifyOwnerSchema,
)
from src.services.db import db
from src.tools.runtime_context import (
    get_trusted_customer_phone,
    missing_customer_identity_result,
    SimonAgentContext,
)


async def _save_customer_fact(phone_number: str, payload: SaveCustomerFactSchema) -> dict:
    """Persist a validated customer fact for a trusted customer identity."""
    await db.upsert_customer_profile(phone_number, {payload.field: payload.value})
    logger.success("Customer fact saved | field='{}'", payload.field)
    return {"status": "success", "message": f"Saved {payload.field}."}


@tool(args_schema=SaveCustomerFactInput)
async def save_customer_fact(
    runtime: ToolRuntime[SimonAgentContext],
    field: str,
    value: Annotated[str, Field(min_length=1, max_length=2000, description="The customer fact to save.")],
) -> dict:
    """Save a structured fact about the active customer, such as their name, budget, target area, bedroom needs, or move-in date.

    Call this whenever the customer reveals a preference, constraint, or detail that will help with future property recommendations. Customer identity is resolved from the verified active channel, not from tool arguments.
    """
    phone_number = get_trusted_customer_phone(runtime.context)
    if phone_number is None:
        return missing_customer_identity_result()

    model_input = SaveCustomerFactInput.model_validate({"field": field, "value": value})
    payload = SaveCustomerFactSchema(
        phone_number=phone_number,
        field=model_input.field,
        value=model_input.value,
    )
    return await _save_customer_fact(phone_number, payload)


async def _get_customer_preferences(phone_number: str) -> dict:
    """Retrieve all saved profile facts and preferences for one verified customer."""
    profile = await db.get_customer_profile(phone_number)
    if profile is None:
        logger.info("No customer preference profile exists.")
        return {"status": "not_found", "message": "No recorded profile yet for this customer."}
    safe_profile = {
        key: value
        for key, value in profile.items()
        if key not in {"whatsapp_id", "phone_number", "customer_phone"}
    }
    logger.success("Customer preferences retrieved.")
    return {"status": "success", "profile": safe_profile}


@tool
async def get_customer_preferences(runtime: ToolRuntime[SimonAgentContext]) -> dict:
    """Retrieve the active customer's saved profile and preference metadata."""
    phone_number = get_trusted_customer_phone(runtime.context)
    if phone_number is None:
        return missing_customer_identity_result()
    return await _get_customer_preferences(phone_number)


@registry.register("update_conversation_summary", UpdateConversationSummarySchema)
async def update_conversation_summary(payload: UpdateConversationSummarySchema) -> dict:
    """Update the running summary of the real-estate conversation with this customer.

    Call this tool periodically — after every 3-4 meaningful exchanges — to keep a live,
    concise record of the conversation. The summary should capture:
      - Customer name and phone
      - Key requirements: budget, location, property type, bedrooms, lifestyle needs
      - Properties shown / shortlisted (IDs + titles + prices)
      - Viewing bookings (date, status)
      - Negotiation or decision stage (browsing → interested → viewing booked → offer stage)
      - Any concerns, objections, or special requests
      - Next steps agreed

    Write the FULL updated summary each time — do not append to the previous version,
    replace it with the complete, up-to-date picture.

    The summary is persisted in the database in real time and is used when
    notify_owner is called to brief the owner on the lead.
    """
    await db.upsert_conversation_summary(payload.phone_number, payload.summary)
    logger.success(
        "Conversation summary updated | summary_len={}",
        len(payload.summary),
    )
    return {"status": "success", "message": "Conversation summary updated."}


@registry.register("notify_owner", NotifyOwnerSchema)
async def notify_owner(payload: NotifyOwnerSchema) -> dict:
    """Send a Telegram notification to the owner (Simon) about a customer interaction.

    Use this tool when:
    - A customer has booked a viewing — send the booking details immediately.
    - A customer is seriously interested and ready to proceed (hot lead).
    - A customer has asked to speak directly with an agent.
    - A negotiation has reached a meaningful stage (price discussed, offer made).
    - You have gathered enough information and want to alert Simon proactively.

    The message is delivered via Telegram to Simon's phone in real time.
    Include ALL relevant details: customer name, phone, what they want,
    properties of interest, viewing date/time, urgency, and next steps.
    """
    from src.services.telegram import send_telegram_message

    # Summary is optional enrichment. A read failure must not suppress the
    # requested owner notification.
    try:
        summary = await db.get_conversation_summary(payload.phone_number) or ""
    except Exception:
        logger.exception("Owner notification summary enrichment failed.")
        summary = ""

    lines = [
        "🏠 *New Lead / Customer Update*",
        f"*Customer Phone:* `{payload.phone_number}`",
        "",
        payload.message,
    ]
    if summary:
        lines += [
            "",
            "─────────────────────",
            "*Conversation Summary:*",
            summary,
        ]

    full_text = "\n".join(lines)

    ok = await send_telegram_message(full_text)
    if ok:
        logger.success(
            "Owner notified via Telegram | message_len={}",
            len(full_text),
        )
        return {
            "status": "success",
            "message": "Owner has been notified via Telegram.",
        }

    logger.warning(
        "Telegram notification failed — check TELEGRAM_BOT_TOKEN and owner /start",
    )
    return {
        "status": "failed",
        "message": (
            "Could not send Telegram notification. "
            "Possible causes: TELEGRAM_BOT_TOKEN not set, or owner hasn't pressed /start yet."
        ),
    }


async def _check_payment_history(phone_number: str) -> dict:
    """Check for successful M-Pesa transactions belonging to a verified customer."""
    has_paid = await db.check_payment_history(phone_number)
    logger.success("Customer payment history checked | has_paid={}", has_paid)
    return {"has_paid": has_paid}


@tool
async def check_payment_history(runtime: ToolRuntime[SimonAgentContext]) -> dict:
    """Check whether the active customer has any successful past M-Pesa payments."""
    phone_number = get_trusted_customer_phone(runtime.context)
    if phone_number is None:
        return missing_customer_identity_result()
    return await _check_payment_history(phone_number)


async def _search_past_conversations(
    phone_number: str,
    limit: int = 20,
    offset: int = 0,
) -> dict:
    """Retrieve bounded persistent conversation history for a verified customer."""
    messages = await db.get_messages(
        phone_number,
        limit=limit,
        offset=offset,
    )
    if not messages:
        logger.info("No past conversation messages found.")
        return {
            "status": "empty",
            "history": "No past conversation history found for this customer.",
        }

    lines: list[str] = []
    for message in messages:
        timestamp = message.get("created_at", "") or ""
        role = message.get("role", "unknown")
        content = message.get("content") or {}
        message_text = ""
        if isinstance(content, dict):
            parts = content.get("content") or []
            if parts and isinstance(parts, list):
                first = parts[0]
                if isinstance(first, dict):
                    message_text = first.get("text", "") or ""
        if not message_text and isinstance(content, str):
            message_text = content
        lines.append(f"[{timestamp}] {role}: {message_text[:500]}")

    history = "\n".join(lines)
    logger.success("Past conversation retrieved | messages={}", len(messages))
    return {"status": "success", "history": history}


@tool
async def search_past_conversations(
    runtime: ToolRuntime[SimonAgentContext],
    limit: Annotated[int, Field(ge=1, le=100, description="Maximum number of messages to return.")] = 20,
    offset: Annotated[int, Field(ge=0, description="Number of newest messages to skip.")] = 0,
) -> dict:
    """
    Retrieve the active customer's past messages from durable storage.

    Use this when they refer to something discussed earlier than the current
    conversation window, such as a previously discussed property, viewing, or budget.
    """
    phone_number = get_trusted_customer_phone(runtime.context)
    if phone_number is None:
        return missing_customer_identity_result()
    return await _search_past_conversations(phone_number, limit=limit, offset=offset)
