"""Compact HMAC-authenticated /start links for one-upload two-bot Telegram demos.

Both bots must be admins in the same private video storage channel. The old
bot copies the full video once. The demo bot copies it to consenting visitors.
No file bytes, bot tokens, or Main Bot paid data are transferred between bots.
"""
from __future__ import annotations

import hashlib
import hmac
import re

_SLUG = re.compile(r"^[A-Za-z0-9_-]{1,20}$")
_HEX = re.compile(r"^[a-f0-9]{24}$")


def make_payload(slug: str, message_id: int, channel_id: int, secret: str) -> str:
    if not _SLUG.fullmatch(slug) or not 0 < message_id < 10**12 or channel_id >= 0:
        raise ValueError("Invalid signed demo identifier or storage channel")
    if len(secret) < 32:
        raise ValueError("DEMO_BRIDGE_SECRET must be at least 32 characters")
    data = f"im-demo-v1|{channel_id}|{slug}|{message_id}".encode("utf-8")
    signature = hmac.new(secret.encode("utf-8"), data, hashlib.sha256).hexdigest()[:24]
    payload = f"v_{slug}_{message_id}_{signature}"
    if len(payload) > 64:
        raise ValueError("Telegram deep-link parameter too long")
    return payload


def parse_payload(payload: str, channel_id: int, secret: str) -> tuple[str, int] | None:
    if not payload.startswith("v_") or len(payload) > 64 or channel_id >= 0:
        return None
    try:
        slug, id_str, signature = payload[2:].rsplit("_", 2)
        if not _SLUG.fullmatch(slug) or not id_str.isdigit() or not _HEX.fullmatch(signature):
            return None
        message_id = int(id_str)
        expected = make_payload(slug, message_id, channel_id, secret).rsplit("_", 1)[1]
        if not hmac.compare_digest(signature, expected):
            return None
        return slug, message_id
    except (ValueError, TypeError):
        return None
