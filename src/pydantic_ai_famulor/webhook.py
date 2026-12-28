"""Verify signed Famulor webhook deliveries (`X-Famulor-Signature: sha256=<hex>`)."""

from __future__ import annotations

import hashlib
import hmac
import json
import re

from .client import Secret, as_secret, resolve_secret
from .models import WebhookEvent

_SIG = re.compile(r"sha256=([0-9a-fA-F]{64})")


def verify_signature(secret: str, raw_body: bytes, signature: str | None) -> bool:
    """Verify `X-Famulor-Signature` against the exact raw request body."""
    if not secret or not isinstance(raw_body, (bytes, bytearray)) or not isinstance(signature, str):
        return False
    match = _SIG.fullmatch(signature.strip())
    if not match:
        return False
    expected = hmac.new(secret.encode("utf-8"), bytes(raw_body), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, match.group(1).lower())


def parse_webhook(
    raw_body: bytes,
    signature: str | None,
    secret: str | Secret | None = None,
) -> WebhookEvent:
    """Verify a webhook delivery and return the parsed event.

    Raises `ValueError` if the signature is missing or invalid. The secret defaults to
    the `FAMULOR_WEBHOOK_SECRET` environment variable.
    """
    key = resolve_secret(as_secret(secret, "FAMULOR_WEBHOOK_SECRET"), "FAMULOR_WEBHOOK_SECRET")
    if not verify_signature(key, raw_body, signature):
        raise ValueError("Invalid Famulor webhook signature")
    event = json.loads(bytes(raw_body).decode("utf-8"))
    if not isinstance(event, dict):
        raise ValueError("Famulor webhook payload must be a JSON object")
    return WebhookEvent.model_validate(event)


__all__ = ["parse_webhook", "verify_signature"]
