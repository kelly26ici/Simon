# src/messages/chats/text_handler.py

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json
import re
from loguru import logger

from src.messages.chats.conversation import get_history, append_message
from src.messages.sender import send_whatsapp_message, send_typing_indicator
from src.services.llm import (
    ask_llm,
    LLMRateLimitError,
    LLMServiceUnavailableError,
    LLMAuthenticationError,
    LLMError,
)
from src.services.db import db
from src.services.agent import is_staff_phone

logger.add("logs/text_handler.log", rotation="100 MB")


async def _build_customer_context_string(sender: str) -> str:
    """Build optional customer context while isolating independent read failures."""
    context_lines = [
        "Customer identity is resolved server-side. Do not ask for or invent the customer phone number.",
        f"Current Timestamp (UTC): {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}",
    ]

    try:
        profile = await db.get_customer_profile(sender)
    except Exception:
        logger.exception("Customer profile enrichment failed.")
    else:
        if profile:
            if profile.get("preferred_name"):
                context_lines.append(f"Customer Name: {profile['preferred_name']}")
            if profile.get("budget_range"):
                context_lines.append(f"Known Budget: {profile['budget_range']}")
            if profile.get("preferred_area"):
                context_lines.append(f"Preferred Neighborhood: {profile['preferred_area']}")
            metadata = profile.get("metadata") or {}
            if metadata:
                context_lines.append(f"Learned Customer Facts & Preferences: {json.dumps(metadata)}")

    try:
        viewings = await db.get_customer_viewings(sender, status="confirmed")
    except Exception:
        logger.exception("Customer viewing enrichment failed.")
    else:
        if viewings:
            viewing_summaries = [
                f"Booking #{viewing.get('id', '')[:8]}: {viewing.get('viewing_date')} ({viewing.get('status')})"
                for viewing in viewings[:3]
            ]
            context_lines.append(f"Upcoming Viewings: {'; '.join(viewing_summaries)}")

    return "\n".join(context_lines)


def _extract_retry_after(exc: Exception) -> str | None:
    """Try to parse a 'retry after N seconds' hint from the exception message."""
    msg = str(exc)
    # Common formats: "retry after 47.123 seconds", "Please try again in 60s", "Retry-After: 30"
    match = re.search(
        r"(?:retry.{0,15}?|try again in\s*)(\d+(?:\.\d+)?)\s*s(?:econds?)?",
        msg,
        re.IGNORECASE,
    )
    if match:
        seconds = float(match.group(1))
        minutes = round(seconds / 60, 1)
        if minutes >= 1:
            return f"{minutes} minute{'s' if minutes != 1 else ''}"
        return f"{int(seconds)} seconds"
    return None



def _explicit_stk_amount(user_text: str) -> int | None:
    """Return one unambiguous amount only for a clear, affirmative current STK request."""
    normalized_text = " ".join(user_text.split())
    if not normalized_text:
        return None

    action_words = r"(?:send|initiate|trigger|start)"
    payment_words = r"(?:stk[ -]?push|payment prompt)"

    # Negated or conditional actions never authorize a charge, even when the
    # same sentence contains a valid amount and the payment-action keywords.
    negated_or_conditional = re.search(
        rf"\b(?:don't|don’t|dont|do not|never|no need to|not asking you to|"
        rf"can't|can’t|cannot|shouldn't|shouldn’t|should not|"
        rf"wouldn't|wouldn’t|would not|won't|won’t|will not|"
        rf"without|unless|if)\b.{{0,80}}\b{action_words}\b"
        rf"|\b{action_words}\b.{{0,60}}\b(?:not|never|unless|if)\b",
        normalized_text,
        re.IGNORECASE,
    )
    if negated_or_conditional:
        return None

    # Questions about capability, instructions, or hypothetical behavior are
    # not instructions to initiate a payment prompt.
    informational_question = re.search(
        rf"\b(?:how|what|why|when|where|whether|do you|does it|did you)\b"
        rf".{{0,80}}\b{action_words}\b"
        rf"|\b(?:can|could|would)\s+i\b.{{0,30}}\b{action_words}\b"
        rf"|\b(?:is it possible|would it be possible|what happens if|what if|explain how)\b"
        rf".{{0,80}}\b{action_words}\b",
        normalized_text,
        re.IGNORECASE,
    )
    if informational_question:
        return None

    action = re.search(
        rf"\b{action_words}\b.{{0,50}}\b{payment_words}\b"
        rf"|\b{payment_words}\b.{{0,50}}\b{action_words}\b",
        normalized_text,
        re.IGNORECASE,
    )
    if not action:
        return None

    amount_pattern = re.compile(
        r"\b(?:KES|KSHS?)\s*([0-9][0-9,]*)(?:\.([0-9]{1,2}))?"
        r"|\b([0-9][0-9,]*)(?:\.([0-9]{1,2}))?\s*(?:KES|KSHS?)\b",
        re.IGNORECASE,
    )
    amounts: list[int] = []
    for match in amount_pattern.finditer(user_text):
        whole = match.group(1) or match.group(3)
        fraction = match.group(2) or match.group(4) or "0"
        try:
            amount = Decimal(f"{whole.replace(',', '')}.{fraction}")
        except (InvalidOperation, AttributeError):
            return None
        if amount <= 0 or amount != amount.to_integral_value():
            return None
        amounts.append(int(amount))

    if not amounts or len(set(amounts)) != 1:
        return None
    return amounts[0]


def _customer_message_for_llm_error(exc: Exception) -> str:
    """Map a typed LLM exception to a clean, customer-friendly WhatsApp message."""
    if isinstance(exc, LLMRateLimitError):
        retry_hint = _extract_retry_after(exc)
        if retry_hint:
            return (
                f"We're receiving a lot of requests right now and our AI assistant is momentarily busy. "
                f"Please try again in about {retry_hint}. Sorry for the wait! 🙏"
            )
        return (
            "We're receiving a lot of requests right now and our AI assistant is momentarily busy. "
            "Please try again in a few minutes. Sorry for the wait! 🙏"
        )

    if isinstance(exc, LLMAuthenticationError):
        logger.critical("LLM authentication/permission error — check API key and quota: {}", exc)
        return (
            "Our AI assistant is currently undergoing maintenance. "
            "Please contact us directly at 0701 454 854 and we'll be happy to help! 😊"
        )

    if isinstance(exc, LLMServiceUnavailableError):
        return (
            "Our AI assistant is temporarily unavailable due to a service interruption. "
            "Please try again in a few minutes. If it persists, call us at 0701 454 854. 🙏"
        )

    # Generic LLMError or unexpected
    return (
        "Something unexpected happened on our end. Please try again in a moment. "
        "If the problem continues, reach us at 0701 454 854. 😊"
    )


async def handle_text(sender: str, msg: dict, phone_number_id: str | None = None) -> None:
    """Handles one incoming text message using THIS customer's own history and profile."""
    user_text = msg["text"]["body"]
    message_id = msg["id"]  # WAMID of the inbound message — needed for typing indicator

    await append_message(sender, "user", user_text)

    # Write-through: persist user message to Supabase durable store
    try:
        await db.save_message(
            whatsapp_id=sender,
            role="user",
            content={
                "role": "user",
                "content": [{"type": "input_text", "text": user_text}],
            },
            wamid=msg.get("id"),
            source="whatsapp",
            metadata={"phone_number_id": phone_number_id} if phone_number_id else {},
        )
    except Exception as exc:
        logger.warning("DB save_message (user) failed for {}: {}", sender, exc)

    history = await get_history(sender)
    customer_context = await _build_customer_context_string(sender)
    payment_amount = _explicit_stk_amount(user_text)

    try:
        await send_typing_indicator(message_id, phone_number_id=phone_number_id)
    except Exception as exc:
        logger.warning(
            "Typing indicator failed for {}: {}",
            message_id,
            exc,
            exc_info=True,
        )

    try:
        reply = await ask_llm(
            history,
            customer_context=customer_context,
            customer_phone=sender,
            channel="whatsapp",
            actor_role="staff" if is_staff_phone(sender) else "customer",
            payment_authorized=payment_amount is not None,
            payment_amount=payment_amount,
        )
    except (LLMRateLimitError, LLMAuthenticationError, LLMServiceUnavailableError, LLMError) as exc:
        # These are typed, known LLM failures — give the customer a specific message.
        logger.error("LLM error for sender {}: {}: {}", sender, type(exc).__name__, str(exc))
        fallback = _customer_message_for_llm_error(exc)
        await append_message(sender, "assistant", fallback)

        try:
            await db.save_message(
                whatsapp_id=sender,
                role="assistant",
                content={
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": fallback}],
                },
                source="whatsapp",
            )
        except Exception as exc2:
            logger.warning("DB save_message (assistant) failed for {}: {}", sender, exc2)

        await send_whatsapp_message(sender, fallback, phone_number_id=phone_number_id)
        return
    except Exception as exc:
        # Truly unexpected (e.g. network misconfiguration, bug) — generic safe message.
        logger.exception("Unexpected error calling LLM for sender {}", sender)
        fallback = (
            "Something unexpected happened. Please try again in a moment "
            "or call us at 0701 454 854. 😊"
        )
        await append_message(sender, "assistant", fallback)

        try:
            await db.save_message(
                whatsapp_id=sender,
                role="assistant",
                content={
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": fallback}],
                },
                source="whatsapp",
            )
        except Exception as exc2:
            logger.warning("DB save_message (assistant) failed for {}: {}", sender, exc2)

        await send_whatsapp_message(sender, fallback, phone_number_id=phone_number_id)
        return

    reply_text = getattr(reply, "output_text", None) or ""
    if not reply_text:
        logger.warning(
            "LLM returned empty / None output_text for sender={} — sending fallback",
            sender,
        )
        fallback = (
            "I didn't quite get a response there. Could you rephrase that, or try again in a moment? 😊"
        )
        await append_message(sender, "assistant", fallback)

        try:
            await db.save_message(
                whatsapp_id=sender,
                role="assistant",
                content={
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": fallback}],
                },
                source="whatsapp",
            )
        except Exception as exc2:
            logger.warning("DB save_message (assistant) failed for {}: {}", sender, exc2)

        await send_whatsapp_message(sender, fallback, phone_number_id=phone_number_id)
        return

    await append_message(sender, "assistant", reply_text)

    # Write-through: persist assistant reply to Supabase durable store
    try:
        await db.save_message(
            whatsapp_id=sender,
            role="assistant",
            content={
                "role": "assistant",
                "content": [{"type": "output_text", "text": reply_text}],
            },
            source="whatsapp",
        )
    except Exception as exc2:
        logger.warning("DB save_message (assistant) failed for {}: {}", sender, exc2)

    try:
        await send_whatsapp_message(sender, reply_text, phone_number_id=phone_number_id)
    except Exception as exc:
        logger.exception("WhatsApp send failed for sender {}: {}", sender, exc)

