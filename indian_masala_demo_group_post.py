"""Manual OLD Main Bot -> Sub Group demo teaser -> NEW Demo Bot video.

This add-on does not touch any payments, Turso, memberships, or broadcast logic.
Only a whitelisted admin can create a preview and press Publish.
Requires python-telegram-bot 20+.
"""
from __future__ import annotations

import os
import logging
import re
import secrets
import time
from dataclasses import dataclass
from typing import Any

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, filters

_SLUG = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_USERNAME = re.compile(r"^[A-Za-z0-9_]{5,32}$")
_TTL_SECONDS = 900


@dataclass
class Draft:
    author_id: int
    slug: str
    text: str
    photo_file_id: str | None
    entities: tuple[Any, ...]
    created: float


def _settings() -> tuple[int, str, frozenset[int]]:
    group = int(os.getenv("DEMO_GROUP_POST_CHAT_ID", "0") or 0)
    bot_username = os.getenv("DEMO_ASSISTANT_USERNAME", "Newdemovideobot").lstrip("@").strip()
    admin_raw = os.getenv("DEMO_GROUP_POST_ADMIN_IDS", "") or os.getenv("ADMIN_CHAT_ID", "")
    try:
        admins = frozenset(int(i.strip()) for i in admin_raw.split(",") if i.strip())
    except ValueError as exc:
        raise ValueError("DEMO_GROUP_POST_ADMIN_IDS requires numeric user IDs") from exc
    if group >= 0:
        raise ValueError("DEMO_GROUP_POST_CHAT_ID must be the negative Telegram Group ID")
    if not _USERNAME.fullmatch(bot_username):
        raise ValueError("DEMO_ASSISTANT_USERNAME must be a valid Telegram bot username")
    if not admins or any(x <= 0 for x in admins):
        raise ValueError("DEMO_GROUP_POST_ADMIN_IDS must specify at least one admin user ID")
    return group, bot_username, admins


def _view_url(bot_username: str, slug: str) -> str:
    if not _SLUG.fullmatch(slug):
        raise ValueError("Invalid demo ID")
    return f"https://t.me/{bot_username}?start=demo_{slug}"


def _watch_button(bot_username: str, slug: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("▶ Watch Full Demo", url=_view_url(bot_username, slug))]])


def _control_buttons(key: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Publish to Group", callback_data=f"imdp:post:{key}"),
        InlineKeyboardButton("❌ Cancel", callback_data=f"imdp:cancel:{key}"),
    ]])


async def _send_post(bot: Any, chat_id: int, draft: Draft, bot_username: str):
    markup = _watch_button(bot_username, draft.slug)
    if draft.photo_file_id:
        return await bot.send_photo(
            chat_id=chat_id, photo=draft.photo_file_id,
            caption=draft.text, caption_entities=draft.entities or None,
            parse_mode=None, reply_markup=markup,
        )
    return await bot.send_message(
        chat_id=chat_id, text=draft.text,
        entities=draft.entities or None, parse_mode=None, reply_markup=markup,
        disable_web_page_preview=True,
    )


async def prepare_demo_group_post(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if not message or not update.effective_user or not update.effective_chat or update.effective_chat.type != "private":
        return
    group_id, bot_username, admin_ids = _settings()
    if update.effective_user.id not in admin_ids:
        await message.reply_text("Admin access only.")
        return
    if not context.args:
        await message.reply_text(
            "Use: reply to a Photo (with SHORT GROUP caption) and send /demogrouppost 01\n"
            "or /demogrouppost 01 Your short teaser text"
        )
        return
    slug = context.args[0].strip()
    if not _SLUG.fullmatch(slug):
        await message.reply_text("Demo ID: letters, numbers, underscore, hyphen (max 32).")
        return
    ref = message.reply_to_message
    if ref and (ref.video or ref.document or ref.animation):
        await message.reply_text("Send a preview PHOTO or TEXT, not the full video, in the Group.")
        return
    photo = None
    entities: tuple[Any, ...] = ()
    if ref and ref.photo:
        photo = ref.photo[-1].file_id
        caption = ref.caption or f"🎬 नवीन Demo उपलब्ध! पाहण्यासाठी खाली क्लिक करा."
        entities = tuple(ref.caption_entities or ()) if ref.caption else ()
    elif ref and ref.text:
        caption = ref.text
        entities = tuple(ref.entities or ())
    else:
        caption = " ".join(context.args[1:]).strip() or "🎬 नवीन Demo उपलब्ध! पाहण्यासाठी खाली क्लिक करा."
    limit = 1024 if photo else 4096
    if len(caption) > limit:
        await message.reply_text(f"Group caption too long. Maximum {limit} characters.")
        return
    key = secrets.token_urlsafe(9)
    drafts = context.application.bot_data.setdefault("im_demo_post_drafts", {})
    # Remove expired previews so no old draft can be published unexpectedly.
    now = time.monotonic()
    for name, old in list(drafts.items()):
        if now - old.created > _TTL_SECONDS:
            drafts.pop(name, None)
    draft = Draft(update.effective_user.id, slug, caption, photo, entities, now)
    drafts[key] = draft
    await message.reply_text(f"PREVIEW ONLY — Destination: {group_id}\nVideo ID: {slug}\nDemo Bot: @{bot_username}")
    await _send_post(context.bot, message.chat_id, draft, bot_username)
    await message.reply_text("Preview correct? Publish only after confirming:", reply_markup=_control_buttons(key))


async def confirm_demo_group_post(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.from_user or not query.message or query.message.chat.type != "private":
        return
    group_id, bot_username, admin_ids = _settings()
    if query.from_user.id not in admin_ids:
        await query.answer("Admin only", show_alert=True)
        return
    parts = (query.data or "").split(":", 2)
    if len(parts) != 3:
        return
    _, action, key = parts
    drafts = context.application.bot_data.setdefault("im_demo_post_drafts", {})
    draft = drafts.get(key)
    if not draft or draft.author_id != query.from_user.id:
        await query.answer("Draft not found / not yours", show_alert=True)
        return
    if time.monotonic() - draft.created > _TTL_SECONDS:
        drafts.pop(key, None)
        await query.answer("Draft expired. Create a new preview.", show_alert=True)
        return
    if action == "cancel":
        drafts.pop(key, None)
        await query.answer("Cancelled")
        await query.edit_message_text("Group post cancelled. Nothing was published.")
        return
    # Consume once before API request: avoids duplicate publishing from two taps.
    drafts.pop(key, None)
    await query.answer("Publishing...")
    try:
        result = await _send_post(context.bot, group_id, draft, bot_username)
    except TelegramError as exc:
        await query.edit_message_text("Group post failed. Verify bot Admin/Post permissions. Create a new preview to retry.")
        return
    await query.edit_message_text(f"✅ Posted manually to Group {group_id}. Message ID: {result.message_id}")


def install_demo_group_post(app: Application) -> bool:
    """Install old-bot manual post handlers, or safely disable if ENV is absent."""
    try:
        _settings()
    except (ValueError, TypeError) as exc:
        logging.getLogger("indian_masala_demo_group_post").warning(
            "Manual demo-group posting disabled: %s", exc
        )
        return False
    app.add_handler(CommandHandler("demogrouppost", prepare_demo_group_post, filters=filters.ChatType.PRIVATE))
    app.add_handler(CallbackQueryHandler(confirm_demo_group_post, pattern=r"^imdp:(post|cancel):[A-Za-z0-9_-]{8,}$"))
    return True
