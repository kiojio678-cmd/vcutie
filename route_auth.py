"""Signed one-line routing tag for Main Bot admin alerts.

This is authentication of *bot-generated* alert metadata, not of a payment.
It prevents forged customer text from being interpreted as an admin ticket.
"""
from __future__ import annotations
import hashlib
import hmac
import re

ROUTE = re.compile(r"^DEMO_ROUTE v1 ticket=([0-9a-f]{12}) user=([1-9][0-9]{0,18}) sig=([0-9a-f]{40})$")


def make_header(secret: str, ticket_id: str, user_id: int) -> str:
    if not re.fullmatch(r"[0-9a-f]{12}", ticket_id) or user_id <= 0:
        raise ValueError("Invalid ticket id or user id")
    payload = f"{ticket_id}:{user_id}".encode("ascii")
    signature = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()[:40]
    return f"DEMO_ROUTE v1 ticket={ticket_id} user={user_id} sig={signature}"


def parse_header(secret: str, text: str) -> tuple[str, int] | None:
    if not text:
        return None
    line = text.split("\n", 1)[0]
    match = ROUTE.fullmatch(line)
    if not match:
        return None
    ticket_id, user_id, signature = match.groups()
    expected = make_header(secret, ticket_id, int(user_id)).rsplit("sig=", 1)[1]
    if not hmac.compare_digest(expected, signature):
        return None
    return ticket_id, int(user_id)
