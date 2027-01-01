"""Reliable two-way Demo Assistant support bridge for the EXISTING Main Bot.

The Demo Assistant sends signed alerts using the Main Bot identity. Only replies
by configured admins to a Main-Bot-authored, signed alert/confirmation are routed
to the customer through DEMO_BOT_TOKEN. No Main Bot payment/membership code or
Turso tables are touched. Outbound message-id dedupe stays in RAM for 2 hours.

Only the actual Demo Assistant polls DEMO_BOT_TOKEN; this bridge only sends.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from typing import Any

import httpx
from telegram import Update
from telegram.ext import (Application, ApplicationHandlerStop, CommandHandler,
                          ContextTypes, MessageHandler, filters)
from route_auth import make_header, parse_header

LOG = logging.getLogger("indian_masala_demo_support")
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
STATE_KEY = "demo_support_reply_dedupe_ram_v19"
# Run after DB-scope middleware (-1000), before posting (-80) and native replies.
BRIDGE_REPLY_GROUP = -90
BRIDGE_STATUS_GROUP = -91
TTL_SECONDS = 2 * 60 * 60


def _admins() -> set[int]:
    raw = os.getenv("DEMO_ASSISTANT_ADMIN_IDS", "").strip().strip('"').strip("'")
    return {int(x.strip()) for x in raw.split(",") if x.strip().isdigit() and int(x.strip()) > 0}


def _missing() -> list[str]:
    names = ("DEMO_BOT_TOKEN", "DEMO_BRIDGE_SECRET", "DEMO_ASSISTANT_ADMIN_IDS")
    missing = [name for name in names if not os.getenv(name, "").strip()]
    if (os.getenv("BOT_TOKEN", "").strip() and os.getenv("DEMO_BOT_TOKEN", "").strip()
            == os.getenv("BOT_TOKEN", "").strip()):
        missing.append("DEMO_BOT_TOKEN (must differ from OLD BOT_TOKEN)")
    if os.getenv("DEMO_BRIDGE_SECRET", "") and len(os.environ["DEMO_BRIDGE_SECRET"]) < 32:
        missing.append("DEMO_BRIDGE_SECRET (minimum 32 characters)")
    if os.getenv("DEMO_ASSISTANT_ADMIN_IDS") and not _admins():
        missing.append("DEMO_ASSISTANT_ADMIN_IDS (invalid numeric IDs)")
    return missing


def _route_markup() -> dict[str, Any]:
    # ForceReply is a real Telegram reply prompt (no dead callback button).
    return {"force_reply": True, "input_field_placeholder": "Reply to support here..."}


class BridgeDeliveryError(Exception):
    """Customer-facing error that never contains an API token."""


async def _telegram_api(method: str, *, payload: dict[str, Any] | None = None,
                        data: dict[str, Any] | None = None,
                        files: dict[str, Any] | None = None) -> int:
    token = os.getenv("DEMO_BOT_TOKEN", "").strip()
    if not token:
        raise BridgeDeliveryError("DEMO_BOT_TOKEN is missing in OLD Main Bot Railway Variables")
    url = "https://api.telegram.org/bot" + token + "/" + method
    try:
        async with httpx.AsyncClient(timeout=50) as client:
            for retry in range(2):
                if files is None:
                    response = await client.post(url, json=payload)
                else:
                    response = await client.post(url, data=data, files=files)
                try:
                    body = response.json()
                except ValueError:
                    body = {}
                if response.status_code == 429 and retry == 0:
                    seconds = body.get("parameters", {}).get("retry_after", 1)
                    await asyncio.sleep(min(max(int(seconds), 1), 8))
                    continue
                if not body.get("ok"):
                    if response.status_code == 403:
                        raise BridgeDeliveryError("Customer must open/start or unblock @Newdemovideobot")
                    if response.status_code == 401:
                        raise BridgeDeliveryError("Invalid DEMO_BOT_TOKEN in OLD Main Bot ENV")
                    if response.status_code == 400:
                        raise BridgeDeliveryError("Telegram rejected the delivery; check customer Bot chat and media")
                    raise BridgeDeliveryError("Telegram delivery failed (HTTP %s)" % response.status_code)
                return int(body["result"]["message_id"])
    except httpx.RequestError as exc:
        LOG.warning("Demo support API connection failed: %s", type(exc).__name__)
        raise BridgeDeliveryError("Network error contacting Demo Bot API; retry") from None
    raise BridgeDeliveryError("Telegram rate limit; retry in a few seconds")


async def _send_customer(message, context, user_id: int) -> int:
    prefix = "Indian Masala Support:\n\n"
    suffix = "\n\nYou can reply here to continue the chat."
    if message.text and message.text.strip():
        return await _telegram_api("sendMessage", payload={
            "chat_id": user_id,
            "text": (prefix + message.text.strip()[:3650] + suffix)[:4096],
            "protect_content": True,
            "reply_markup": _route_markup(),
        })

    media = None
    if message.photo:
        media = (message.photo[-1], "sendPhoto", "photo", "reply.jpg", "image/jpeg")
    elif message.document:
        media = (message.document, "sendDocument", "document", "reply.bin", "application/octet-stream")
    elif message.video:
        media = (message.video, "sendVideo", "video", "reply.mp4", "video/mp4")
    elif message.voice:
        media = (message.voice, "sendVoice", "voice", "reply.ogg", "audio/ogg")
    elif message.audio:
        media = (message.audio, "sendAudio", "audio", "reply.mp3", "audio/mpeg")
    elif message.animation:
        media = (message.animation, "sendAnimation", "animation", "reply.gif", "image/gif")
    elif message.sticker:
        media = (message.sticker, "sendSticker", "sticker", "reply.webp", "image/webp")
    if media is None:
        raise BridgeDeliveryError("Please reply with text, photo, document, video, voice, audio, animation or sticker")

    attachment, method, field, filename, mime = media
    if attachment.file_size and attachment.file_size > 18 * 1024 * 1024:
        raise BridgeDeliveryError("Media is over 18 MB; send a smaller file or a text reply")
    try:
        remote = await context.bot.get_file(attachment.file_id)
        raw = bytes(await remote.download_as_bytearray())
    except Exception as exc:
        LOG.warning("Failed reading Main Bot support attachment: %s", type(exc).__name__)
        raise BridgeDeliveryError("Could not read attachment from Main Bot; send text or retry") from None
    if len(raw) > 18 * 1024 * 1024:
        raise BridgeDeliveryError("Media is over 18 MB; send a smaller file")
    caption = (prefix + (message.caption or "").strip())[:1000]
    extra = {"caption": caption} if method != "sendSticker" else {}
    return await _telegram_api(method,
        data={"chat_id": str(user_id), **extra,
              "protect_content": "true", "reply_markup": json.dumps(_route_markup())},
        files={field: (filename, raw, mime)},
    )


def _cleanup(states: dict) -> None:
    now = time.monotonic()
    for key, record in list(states.items()):
        if now - float(record[0]) > TTL_SECONDS:
            states.pop(key, None)


async def _reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    actor = update.effective_user
    if not message or not actor or not message.reply_to_message:
        return
    original = message.reply_to_message
    # Never route user-provided or forwarded text as an admin reply.
    if not original.from_user or original.from_user.id != context.bot.id:
        return
    source = original.text or original.caption or ""
    if not source.startswith("DEMO_ROUTE v1 "):
        return  # Ordinary paid Main Bot support reply remains unchanged.
    if getattr(update, "edited_message", None) is not None:
        # Editing a previously sent reply must not re-send it or fall through.
        raise ApplicationHandlerStop
    if actor.id not in _admins():
        # Signed Demo alerts must never fall through to the native Main Bot
        # customer lookup, even when the bridge admin config is incomplete.
        await message.reply_text("Demo Support: Admin access not configured. Check DEMO_ASSISTANT_ADMIN_IDS in OLD Bot ENV.")
        raise ApplicationHandlerStop

    missing = _missing()
    if missing:
        await message.reply_text("Demo Support Bridge setup incomplete: " + ", ".join(missing))
        raise ApplicationHandlerStop

    route = parse_header(os.environ["DEMO_BRIDGE_SECRET"], source)
    if not route:
        await message.reply_text("Demo Support route signature invalid. Both Bots must share the SAME DEMO_BRIDGE_SECRET.")
        raise ApplicationHandlerStop
    ticket_id, customer_id = route
    states = context.application.bot_data.setdefault(STATE_KEY, {})
    _cleanup(states)
    event_key = (actor.id, message.message_id)
    if event_key in states:
        await message.reply_text("This particular reply was already handled; send a NEW reply to continue.")
        raise ApplicationHandlerStop
    states[event_key] = (time.monotonic(), "sending")
    try:
        await _send_customer(message, context, customer_id)
    except BridgeDeliveryError as exc:
        states.pop(event_key, None)
        await message.reply_text("Could not deliver to customer: " + str(exc))
        raise ApplicationHandlerStop
    except Exception as exc:
        states.pop(event_key, None)
        LOG.warning("Demo Support unexpected error: %s", type(exc).__name__)
        await message.reply_text("Demo Support delivery failed. Check Railway logs and retry.")
        raise ApplicationHandlerStop
    states[event_key] = (time.monotonic(), "sent")
    # Signed acknowledgement can also be replied to, allowing ongoing admin chat.
    new_route = make_header(os.environ["DEMO_BRIDGE_SECRET"], ticket_id, customer_id)
    await message.reply_text(
        "<tg-spoiler>" + new_route + "</tg-spoiler>\n"
        "Sent via @Newdemovideobot to customer " + str(customer_id) + ".\n"
        "Reply to this confirmation to continue the conversation.",
        parse_mode="HTML",
    )
    raise ApplicationHandlerStop


async def _status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    actor = update.effective_user
    raw_owner = os.getenv("ADMIN_CHAT_ID", "").strip()
    owner = int(raw_owner) if raw_owner.isdigit() else 0
    # Permit the existing Main Bot owner to diagnose missing configuration.
    # Delivery authorization is still restricted to DEMO_ASSISTANT_ADMIN_IDS.
    if not actor or (actor.id not in _admins() and actor.id != owner):
        await update.effective_message.reply_text("Demo Support status: Admin only.")
        raise ApplicationHandlerStop
    missing = _missing()
    body = (
        "Demo Support Bridge v31: REGISTERED\n"
        "Reply routing: Main Bot admin -> New Demo Bot customer\n"
        "Authorized admins: %d\n" % len(_admins())
        + "Config: " + ("READY" if not missing else "MISSING: " + ", ".join(missing))
        + "\nReply access for this account: " + ("YES" if actor.id in _admins() else "NO")
        + "\nSend a reply to a signed Demo Support ticket to test."
    )
    await update.effective_message.reply_text(body)
    raise ApplicationHandlerStop


def install_main_bot_bridge(application: Application) -> bool:
    """Register BEFORE polling, with priority ahead of the legacy admin reply."""
    if application.bot_data.get("demo_support_bridge_installed_v19"):
        return True
    application.add_handler(CommandHandler("demobridgestatus", _status, filters=filters.ChatType.PRIVATE), group=BRIDGE_STATUS_GROUP)
    application.add_handler(MessageHandler(
        filters.ChatType.PRIVATE & filters.REPLY & ~filters.COMMAND, _reply), group=BRIDGE_REPLY_GROUP)
    application.bot_data["demo_support_bridge_installed_v19"] = True
    missing = _missing()
    if missing:
        LOG.warning("Demo Support Bridge v31 registered but ENV incomplete: %s", ", ".join(missing))
    else:
        LOG.info("Demo Support Bridge v31 registered for %d admins", len(_admins()))
    return True
