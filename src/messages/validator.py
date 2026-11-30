# src/messages/validator.py

import hashlib
import hmac

from loguru import logger

from src.configs.settings import LOCAL_DEV, META_APP_SECRET


def verify_signature(payload: bytes, signature_header: str) -> bool:
    """Verify Meta's X-Hub-Signature-256 header.

    Signature verification is bypassed only when LOCAL_DEV is explicitly
    enabled. Production requests without an application secret are rejected.
    """
    if not META_APP_SECRET:
        if LOCAL_DEV:
            logger.warning(
                "META_APP_SECRET is not set; webhook signature verification "
                "is bypassed because LOCAL_DEV is enabled"
            )
            return True

        logger.error("META_APP_SECRET is not set; rejecting webhook for security")
        return False

    if not signature_header.startswith("sha256="):
        return False

    expected = hmac.new(META_APP_SECRET.encode(), payload, hashlib.sha256).hexdigest()
    received = signature_header.removeprefix("sha256=")
    return hmac.compare_digest(expected, received)
