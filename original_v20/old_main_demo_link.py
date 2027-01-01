"""Indian Masala: one-paste private storage video link + existing Broadcast.

Admin's simplest flow:
1. In OLD Main Bot private chat, paste the COPY MESSAGE LINK of the video
   from the private storage group (example: https://t.me/c/4430701682/1234).
2. Send a promotional PHOTO + short caption, or text-only caption.
3. Preview -> Confirm. (No /panel or /demoselect required.) Existing Main Channel buttons stay unchanged;
   a Watch Full Demo button links to the NEW bot's registered video g1234.

The storage post link is a PRIVATE REFERENCE for the admin. The private link
itself is not published; only the new bot deep link is published. The NEW bot verifies the signed deep link and copies directly from the
private group. Older videos need no manual registration for this flow.

Backwards compatible: /demoselect g123 still works. No Main Bot purchase,
Turso, or membership modifications. No automatic group broadcasts.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from typing import Any, Callable
from urllib.parse import urlsplit

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    ApplicationHandlerStop,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

_LOG = logging.getLogger(__name__)
_DEMO_ID = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_BOT_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{4,31}$")
_SELECTED = "demo_selected_for_subgroup"
_PHOTO_PROOF = "demo_subgroup_photo_proof"
_FACTORY = "subgroup_keyboard_for_demo"
_LOCKS = "demo_subgroup_publish_locks"
_SELECT_LIFETIME = 60 * 60  # one hour to prepare the Sub Group post
_PREVIEW_LIFETIME = 15 * 60


def _config() -> tuple[int, str, set[int]]:
    # Accept the established name and the previous patch name; never silently
    # send to the wrong group if both are set to different IDs.
    raw_primary = os.getenv("SUB_GROUP_ID", "").strip()
    raw_other = os.getenv("DEMO_GROUP_POST_CHAT_ID", "").strip()
    if raw_primary and raw_other and int(raw_primary) != int(raw_other):
        raise ValueError("SUB_GROUP_ID conflicts with DEMO_GROUP_POST_CHAT_ID")
    group_id = int(raw_primary or raw_other or "0")

    username = os.getenv("DEMO_ASSISTANT_USERNAME", "Newdemovideobot").strip().lstrip("@")
    raw_admins = (os.getenv("DEMO_GROUP_POST_ADMIN_IDS") or os.getenv("DEMO_ASSISTANT_ADMIN_IDS") or "")
    admins = {int(item.strip()) for item in raw_admins.split(",") if item.strip()}
    if group_id >= 0 or not admins or not _BOT_NAME.fullmatch(username):
        raise ValueError("Set negative SUB_GROUP_ID, DEMO_GROUP_POST_ADMIN_IDS and DEMO_ASSISTANT_USERNAME")
    return group_id, username, admins


def _storage_group_id() -> int:
    """Only accept posts from the configured private VIDEO storage group."""
    raw = os.getenv("DEMO_STORAGE_GROUP_ID", "").strip()
    try:
        group_id = int(raw)
    except (TypeError, ValueError):
        raise ValueError("Set DEMO_STORAGE_GROUP_ID on the OLD Main Bot too") from None
    if group_id >= -1000000000000:
        raise ValueError("DEMO_STORAGE_GROUP_ID must be a -100... private supergroup ID")
    return group_id


def storage_message_id(raw: str) -> int:
    """Parse Telegram's private group Copy Link (also supports topic URLs).

    Raises ValueError for links from ANY other group or invalid links.
    A private group copy link looks like https://t.me/c/4430701682/1234
    and a forum/topic link can include /<topic>/<message>.
    """
    raw = (raw or "").strip()
    if not raw or len(raw) > 300 or any(c.isspace() for c in raw):
        raise ValueError("Paste a single Telegram VIDEO post link")
    parsed = urlsplit(raw if "://" in raw else "https://" + raw)
    if parsed.scheme not in ("http", "https") or parsed.hostname not in ("t.me", "telegram.me"):
        raise ValueError("Link must be a Telegram message link")
    if parsed.username or parsed.password or parsed.port:
        raise ValueError("Invalid Telegram message link")
    parts = [item for item in parsed.path.split("/") if item]
    if len(parts) not in (3, 4) or parts[0] != "c" or not all(p.isdecimal() for p in parts[1:]):
        raise ValueError("Use Copy Link on a VIDEO message in the private Storage Group")
    actual_group = int(parts[1])
    required_group = abs(_storage_group_id()) - 1000000000000
    if actual_group != required_group:
        raise ValueError("This link belongs to a different group; use the VIDEO Storage Group")
    msg_id = int(parts[-1])
    if msg_id <= 0:
        raise ValueError("Invalid Telegram video message number")
    return msg_id


def _looks_like_telegram_message_link(value: str) -> bool:
    value = (value or "").strip()
    return bool(re.match(r"^(?:https?://)?(?:t\.me|telegram\.me)/c/", value, re.I))


async def select_video_by_link(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Consume an admin's storage video URL so native Broadcast won't post it.

    This works INSIDE native Sub Group post input, or via simple pasting into
    the OLD Bot private chat before opening Broadcast. Other bot workflows,
    payment/help/support replies, and normal posts are untouched.
    """
    msg, user, chat = update.effective_message, update.effective_user, update.effective_chat
    if not msg or not user or not chat or chat.type != "private" or not msg.text:
        return
    value = msg.text.strip()
    if not _looks_like_telegram_message_link(value):
        return
    native_input = context.user_data.get("ab_input") or {}
    action = native_input.get("action")
    # A specific private STORAGE VIDEO link is an intentional /videopost
    # shortcut even if an older Admin Panel input mode was left open.
    # Never steal a reply to a customer/support ticket.
    if msg.reply_to_message:
        return
    try:
        _, _, admins = _config()
    except (TypeError, ValueError) as exc:
        if action == "subgroup_post":
            await msg.reply_text(f"❌ Main Bot setting problem: {exc}")
            raise ApplicationHandlerStop
        return
    if user.id not in admins:
        # Never send an admin-specific error to non-admin customers.
        return
    main_admin_checker = context.application.bot_data.get("demo_native_admin_checker")
    if callable(main_admin_checker) and not main_admin_checker(update):
        await msg.reply_text("❌ हा Broadcast फक्त जुन्या Main Bot च्या मुख्य Admin Account मधून करता येतो.")
        raise ApplicationHandlerStop
    try:
        msg_id = storage_message_id(value)
        slug = f"g{msg_id}"
        factory = context.application.bot_data.get(_FACTORY)
        if not callable(factory):
            raise ValueError("Main Channel keyboard missing. Check /demopatchstatus")
        # Fail while collecting the link, not after submitting the preview.
        add_demo_button(factory(), slug, msg_id)
    except Exception as exc:
        await msg.reply_text(f"❌ {exc}\nStorage Video वर Copy Link करून तीच लिंक पाठवा.")
        raise ApplicationHandlerStop

    _clear_selection(context.user_data)
    context.user_data[_SELECTED] = {"slug": slug, "at": time.time(), "source_message_id": msg_id}
    # Always enter the native group editor, including when another old
    # Admin input screen was open. Avoid a silent no-reply to Copy Link.
    context.user_data["ab_input"] = {"action": "subgroup_post"}
    next_step = "आता फक्त Photo + छोटा Caption (किंवा फक्त Caption Text) पाठवा."
    await msg.reply_text(
        f"✅ Video Link निवडली (Post #{msg_id}).\n"
        "तुमची Storage Group link ग्राहकांना दाखवली जाणार नाही.\n\n"
        + next_step + "\nनंतर Preview → Confirm दाबा."
    )
    raise ApplicationHandlerStop


def deep_link(demo_id: str, storage_message_id: int | None = None) -> str:
    _, username, _ = _config()
    if not _DEMO_ID.fullmatch(demo_id):
        raise ValueError("Invalid Demo ID")
    if storage_message_id is not None:
        # HMAC binds the admin-selected message to one exact private group.
        # New Bot can copy even an older video without DB re-registration.
        from signed_video_links import make_payload
        secret = os.getenv("DEMO_BRIDGE_SECRET", "").strip()
        payload = make_payload(demo_id, int(storage_message_id), _storage_group_id(), secret)
        return f"https://t.me/{username}?start={payload}"
    # Existing manually selected Demo IDs retain the old catalog path.
    return f"https://t.me/{username}?start=demo_{demo_id}"


def add_demo_button(markup: InlineKeyboardMarkup, demo_id: str,
                    storage_message_id: int | None = None) -> InlineKeyboardMarkup:
    """Preserve the EXACT current Main/Sub Group buttons and add one Demo URL."""
    if not isinstance(markup, InlineKeyboardMarkup):
        raise TypeError("Sub Group keyboard factory must return InlineKeyboardMarkup")
    rows = [list(row) for row in markup.inline_keyboard]
    # Avoid duplicate Watch Demo buttons when the factory already contains one.
    existing = [
        [button for button in row if not (
            (button.text or "").strip().upper() == "🎬 WATCH FULL DEMO"
        )]
        for row in rows
    ]
    rows = [row for row in existing if row]
    rows.insert(0, [InlineKeyboardButton("🎬 WATCH FULL DEMO", url=deep_link(demo_id, storage_message_id))])
    # Do not hard-code prices or QR links; even callback buttons are retained.
    return InlineKeyboardMarkup(rows)


def _clear_selection(data: dict) -> None:
    data.pop(_SELECTED, None)
    data.pop(_PHOTO_PROOF, None)


def _selection_valid(data: dict) -> bool:
    state = data.get(_SELECTED) or {}
    return bool(state.get("slug") and time.time() - state.get("at", 0) <= _SELECT_LIFETIME)


async def choose_demo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg, user, chat = update.effective_message, update.effective_user, update.effective_chat
    if not msg or not user or not chat or chat.type != "private":
        return
    try:
        _, _, admins = _config()
    except (ValueError, TypeError) as exc:
        await msg.reply_text(f"❌ Demo configuration problem: {exc}\nCheck OLD Main Bot Railway Variables.")
        raise ApplicationHandlerStop
    if user.id not in admins:
        await msg.reply_text("Admin only: your Telegram user ID is not in DEMO_GROUP_POST_ADMIN_IDS")
        raise ApplicationHandlerStop
    factory = context.application.bot_data.get(_FACTORY)
    if not callable(factory):
        await msg.reply_text(
            "❌ Demo command is installed, but the Main Bot's native Sub Group "
            "keyboard factory was not found. Run /demopatchstatus. "
            "Provide the exact factory function from the currently deployed Main Bot."
        )
        raise ApplicationHandlerStop
    demo_id = context.args[0] if context.args else ""
    if not _DEMO_ID.fullmatch(demo_id):
        await msg.reply_text("Storage VIDEO post link Paste करा. जुना पर्याय: /demoselect g123")
        raise ApplicationHandlerStop
    try:
        # Check the live native keyboard NOW, rather than failing only after
        # the Admin has finished uploading their preview photo.
        add_demo_button(factory(), demo_id)
    except Exception as exc:
        _LOG.warning("Demo link keyboard unavailable: %s: %s", type(exc).__name__, exc)
        await msg.reply_text(
            "❌ Current Main Bot Broadcast keyboard could not be loaded: "
            f"{type(exc).__name__}: {exc}\nRun /demopatchstatus."
        )
        raise ApplicationHandlerStop
    _clear_selection(context.user_data)
    context.user_data[_SELECTED] = {"slug": demo_id, "at": time.time()}
    await msg.reply_text(
        f"✅ Demo selected: {demo_id}\n"
        f"Watch link: {deep_link(demo_id)}\n\n"
        "Now use the EXISTING /panel > Broadcast > Sub Group Posts > Post to Sub Group.\n"
        "Send only the PREVIEW PHOTO + its SHORT GROUP caption, then Confirm.\n"
        "The full original video/caption stays in the new Bot's private storage group.\n"
        "To cancel selection: /democlear"
    )
    raise ApplicationHandlerStop


async def demo_patch_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Explain broken configuration in-chat rather than silently hiding commands.

    This diagnostic intentionally does NOT display any tokens or bridge secrets.
    """
    msg, user, chat = update.effective_message, update.effective_user, update.effective_chat
    if not msg or not user or not chat or chat.type != "private":
        return
    raw = (os.getenv("DEMO_GROUP_POST_ADMIN_IDS") or os.getenv("DEMO_ASSISTANT_ADMIN_IDS") or "")
    try:
        admin_ids = {int(x.strip()) for x in raw.split(",") if x.strip()}
    except ValueError:
        admin_ids = set()
    if user.id not in admin_ids:
        await msg.reply_text("Admin only: check DEMO_GROUP_POST_ADMIN_IDS in the OLD Bot Railway service")
        raise ApplicationHandlerStop
    try:
        _config()
        config_status = "✅ Railway group/admin/username ENV: OK"
    except (ValueError, TypeError) as exc:
        config_status = f"❌ Railway ENV problem: {exc}"
    factory = context.application.bot_data.get(_FACTORY)
    if not callable(factory):
        factory_status = "❌ Native subgroup keyboard factory: MISSING"
    else:
        try:
            add_demo_button(factory(), "g1")
            factory_status = "✅ Native subgroup keyboard factory: OK"
        except Exception as exc:
            factory_status = f"❌ Native subgroup keyboard factory: {type(exc).__name__}: {exc}"
    try:
        storage_group = _storage_group_id()
        storage_status = f"✅ Private Storage Group: {storage_group}"
    except ValueError as exc:
        storage_status = f"❌ {exc}"
    # Presence of the native callback depends on the currently deployed Main Bot;
    # do not infer it from an old file or an assistant-generated example.
    native_confirm = False
    for handlers in context.application.handlers.values():
        for h in handlers:
            if h is context.application.bot_data.get("demo_link_own_confirm_handler"):
                continue
            if isinstance(h, CallbackQueryHandler):
                pattern = getattr(h, "pattern", None)
                # Main Bot uses a broad native pattern: ^ab_[a-z0-9_]+$.
                # Check whether the installed pattern can MATCH the Confirm
                # callback, not whether its source contains the literal name.
                try:
                    if pattern is not None and re.match(
                        getattr(pattern, "pattern", pattern), "ab_subgroup_send"
                    ):
                        native_confirm = True
                        break
                except (re.error, TypeError):
                    continue
        if native_confirm:
            break
    confirm_status = (
        "✅ Native Confirm callback route detected"
        if native_confirm else
        "⚠️ Native 'ab_subgroup_send' route not found; check deployed Main Bot"
    )
    await msg.reply_text(
        "🔧 Demo Post Link v20 is INSTALLED\n"
        + config_status + "\n" + factory_status + "\n" + storage_status + "\n" + confirm_status + "\n\n"
        "आता VIDEO Copy Link Paste करा; मग Photo + Caption पाठवा. "
        "New Demo Bot हा वेगळा सेवा आहे."
    )
    raise ApplicationHandlerStop


async def clear_demo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg, user, chat = update.effective_message, update.effective_user, update.effective_chat
    if not msg or not user or not chat or chat.type != "private":
        return
    try:
        _, _, admins = _config()
    except (ValueError, TypeError) as exc:
        await msg.reply_text(f"❌ Demo configuration problem: {exc}")
        raise ApplicationHandlerStop
    if user.id not in admins:
        raise ApplicationHandlerStop
    _clear_selection(context.user_data)
    await msg.reply_text("✅ Demo selection cleared. Normal Sub Group posting is unchanged.")
    raise ApplicationHandlerStop


async def require_preview_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Only validate uploads during the current native Sub Group editor step.

    Other chats, Main Bot purchases, Support and ordinary broadcasts fall through.
    """
    msg, user, chat = update.effective_message, update.effective_user, update.effective_chat
    if not msg or not user or not chat or chat.type != "private":
        return
    if not _selection_valid(context.user_data):
        return
    _, _, admins = _config()
    if user.id not in admins:
        return
    native_input = context.user_data.get("ab_input") or {}
    if native_input.get("action") != "subgroup_post":
        return
    if msg.text and msg.text.startswith("/"):
        return
    # The link is consumed by select_video_by_link before arriving here.
    # Original full videos never go to the public Sub Group.
    if not msg.photo and not (msg.text or "").strip():
        await msg.reply_text("⚠️ Photo + छोटा Caption किंवा फक्त Caption Text पाठवा. Full Video नको.")
        raise ApplicationHandlerStop
    if msg.photo and not (msg.caption or "").strip():
        await msg.reply_text("Photo च्याच खाली छोटा Caption लिहून पुन्हा पाठवा.")
        raise ApplicationHandlerStop
    context.user_data[_PHOTO_PROOF] = {
        "chat_id": chat.id,
        "message_id": msg.message_id,
        "at": time.time(),
    }
    # The native Broadcast handler must also receive this valid photo.


def _source_message(pending: dict) -> tuple[int, int]:
    source_chat = pending.get("chat_id", pending.get("source_chat_id", 0))
    source_message = pending.get("message_id", pending.get("source_message_id", 0))
    return int(source_chat), int(source_message)


async def send_subgroup_demo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Intercept ONLY the native Sub Group Confirm while a demo is selected."""
    query = update.callback_query
    if not query or not query.from_user or not query.message:
        return
    state = context.user_data.get(_SELECTED)
    if not state:
        return  # normal Sub Group Confirm goes to the Main Bot unchanged
    group_id, _, admins = _config()
    if query.from_user.id not in admins or query.message.chat.type != "private":
        await query.answer("Admin only", show_alert=True)
        raise ApplicationHandlerStop
    if not _selection_valid(context.user_data):
        _clear_selection(context.user_data)
        await query.answer("Demo selection expired; use /demoselect again", show_alert=True)
        raise ApplicationHandlerStop

    pending = context.user_data.get("sg_post_pending")
    proof = context.user_data.get(_PHOTO_PROOF)
    if not isinstance(pending, dict) or not proof:
        await query.answer("Preview photo missing; create a new Sub Group post", show_alert=True)
        raise ApplicationHandlerStop
    try:
        source_chat, source_msg = _source_message(pending)
        created_at = float(pending.get("created_at", 0))
    except (TypeError, ValueError, OverflowError):
        await query.answer("Invalid Sub Group preview; recreate the post", show_alert=True)
        raise ApplicationHandlerStop
    if (
        not created_at or time.time() - created_at > _PREVIEW_LIFETIME
        or time.time() - float(proof["at"]) > _PREVIEW_LIFETIME
        or source_chat != int(proof["chat_id"])
        or source_msg != int(proof["message_id"])
        or source_chat != query.from_user.id
    ):
        await query.answer("Preview is expired or not the selected photo; recreate it", show_alert=True)
        raise ApplicationHandlerStop

    factory = context.application.bot_data.get(_FACTORY)
    if not callable(factory):
        await query.answer("Native Sub Group keyboard is unavailable", show_alert=True)
        raise ApplicationHandlerStop
    try:
        markup = add_demo_button(factory(), state["slug"], state.get("source_message_id"))
    except Exception as exc:
        _LOG.warning("Could not build Main Bot buttons: %s", type(exc).__name__)
        await query.answer("Could not load the existing Broadcast buttons", show_alert=True)
        raise ApplicationHandlerStop

    # A per-user lock prevents two quick Confirm taps from creating two posts.
    locks = context.application.bot_data.setdefault(_LOCKS, {})
    lock = locks.setdefault(query.from_user.id, asyncio.Lock())
    if lock.locked():
        await query.answer("Post is already processing", show_alert=True)
        raise ApplicationHandlerStop
    async with lock:
        # Another click may have already used/cleared this post.
        if context.user_data.get("sg_post_pending") is not pending or not context.user_data.get(_SELECTED):
            await query.answer("Already published or cancelled", show_alert=True)
            raise ApplicationHandlerStop
        await query.answer("Publishing preview photo to Sub Group...")
        try:
            # This is the admin teaser PHOTO; NEVER the original stored video.
            result = await context.bot.copy_message(
                chat_id=group_id,
                from_chat_id=source_chat,
                message_id=source_msg,
                reply_markup=markup,
            )
        except TelegramError as exc:
            _LOG.warning("Sub Group post failed: %s", type(exc).__name__)
            await query.message.reply_text(
                "❌ Could not confirm publishing. Check Group permissions and recent Group messages "
                "before retrying, to avoid duplicate posts."
            )
            raise ApplicationHandlerStop
        # First consume state; even if the admin acknowledgement fails, the
        # actual Group post will never be sent again by the same callback.
        context.user_data.pop("sg_post_pending", None)
        _clear_selection(context.user_data)
        try:
            await query.message.reply_text(
                f"✅ Posted to Sub Group {group_id}.\n"
                f"Post message ID: {result.message_id}\n"
                f"Video: {deep_link(state['slug'], state.get('source_message_id'))}\n"
                "All existing Broadcast buttons retained.\n"
                "Original video/caption stays in the private storage group."
            )
        except TelegramError:
            _LOG.warning("Group post succeeded but admin confirmation message failed")
        raise ApplicationHandlerStop


async def clear_selection_on_native_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Allow native Cancel/command to work normally, but clear stale link."""
    if update.effective_chat and update.effective_chat.type == "private":
        if context.user_data.get(_SELECTED):
            _clear_selection(context.user_data)
    # DO NOT raise ApplicationHandlerStop: native Main Bot must still cancel.


async def video_post_health(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """One command to diagnose the video Link -> Caption -> Confirm flow."""
    msg = update.effective_message
    user = update.effective_user
    if not msg or not user or not update.effective_chat or update.effective_chat.type != "private":
        return
    raw_admins = (os.getenv("DEMO_GROUP_POST_ADMIN_IDS") or os.getenv("DEMO_ASSISTANT_ADMIN_IDS") or "")
    admin_ids = {int(v.strip()) for v in raw_admins.split(",") if v.strip().isdecimal()}
    if user.id not in admin_ids:
        return
    lines = ["🎬 INDIAN MASALA VIDEO POST CHECK (v20)"]
    try:
        destination, botname, _ = _config()
        lines.append(f"✅ Sub Group: {destination}")
        lines.append(f"✅ Watch Bot: @{botname}")
        me = await context.bot.get_chat_member(destination, context.bot.id)
        lines.append("✅ Main Bot is Group Admin" if str(me.status).lower() in {"administrator","creator","owner"} else "❌ Main Bot is NOT Group Admin")
    except Exception as exc:
        lines.append(f"❌ Group settings / permission: {type(exc).__name__}: {str(exc)[:95]}")
    try:
        lines.append(f"✅ Storage Group: {_storage_group_id()}")
    except ValueError as exc:
        lines.append("❌ " + str(exc))
    fac = context.application.bot_data.get(_FACTORY)
    try:
        add_demo_button(fac(), "g1")
        lines.append("✅ All existing Main Channel buttons available")
    except Exception as exc:
        lines.append(f"❌ Broadcast Keyboard: {type(exc).__name__}")
    is_main = context.application.bot_data.get("demo_native_admin_checker")
    if callable(is_main) and not is_main(update):
        lines.append("⚠️ Photo Publish requires the Main Bot OWNER account; this Admin is not the owner")
    st = context.user_data.get(_SELECTED) or {}
    inp = (context.user_data.get("ab_input") or {}).get("action")
    lines.append("✅ Video selected: " + str(st.get("slug")) if _selection_valid(context.user_data) else "⚠️ Video NOT selected — first paste Storage Group Copy Link")
    lines.append(f"Editor: {inp or 'not open'}")
    if len(os.getenv("DEMO_BRIDGE_SECRET", "").strip()) < 32:
        lines.append("❌ DEMO_BRIDGE_SECRET missing or shorter than 32 characters (signed Watch Link unavailable)")
    else:
        lines.append("✅ Signed Watch Link secret configured")
    pending = context.user_data.get("sg_post_pending")
    lines.append("Preview: READY" if pending else "Preview: not yet created")
    lines.append("\nUse: Storage video Copy Link → Photo + Caption → Confirm")
    lines.append("Storage Copy Link makes a signed direct-video link; registration is not needed.")
    await msg.reply_text("\n".join(lines))
    raise ApplicationHandlerStop


def install_simple_demo_link(
    app: Application,
    *,
    subgroup_keyboard_factory: Callable[[], InlineKeyboardMarkup] | None = None,
    main_admin_checker: Callable[[Update], bool] | None = None,
) -> bool:
    """Register commands even if native keyboard/ENV are misconfigured.

    Unlike v12, never disable /demoselect silently due to a bad factory.
    /demopatchstatus explains what is missing. Existing Main Bot is untouched.
    """
    if app.bot_data.get("demo_simple_link_installed"):
        return True
    app.bot_data[_FACTORY] = subgroup_keyboard_factory
    app.bot_data["demo_native_admin_checker"] = main_admin_checker
    group = -40  # ahead of existing Main Bot's -2, -1 and 0 handlers
    app.add_handler(CommandHandler("demopatchstatus", demo_patch_status, filters=filters.ChatType.PRIVATE), group=group)
    app.add_handler(CommandHandler("videopoststatus", video_post_health, filters=filters.ChatType.PRIVATE), group=group)
    app.add_handler(CommandHandler("demoselect", choose_demo, filters=filters.ChatType.PRIVATE), group=group)
    app.add_handler(CommandHandler("democlear", clear_demo, filters=filters.ChatType.PRIVATE), group=group)
    # Clean up a selected demo on a standard Cancel without stealing native Cancel.
    app.add_handler(CallbackQueryHandler(clear_selection_on_native_cancel, pattern=r"^ab_cancel$"), group=group - 1)
    app.add_handler(CommandHandler("cancel", clear_selection_on_native_cancel, filters=filters.ChatType.PRIVATE), group=group - 1)
    app.add_handler(
        MessageHandler(filters.ChatType.PRIVATE & filters.TEXT & ~filters.COMMAND,
                       select_video_by_link), group=group - 1
    )
    app.add_handler(
        MessageHandler(filters.ChatType.PRIVATE & ~filters.COMMAND, require_preview_photo), group=group
    )
    confirm_handler = CallbackQueryHandler(send_subgroup_demo, pattern=r"^ab_subgroup_send$")
    app.add_handler(confirm_handler, group=group)
    app.bot_data["demo_link_own_confirm_handler"] = confirm_handler
    app.bot_data["demo_simple_link_installed"] = True
    try:
        _config()
        config_status = "OK"
    except Exception as exc:
        config_status = f"ERROR ({type(exc).__name__}: {exc})"
    if callable(subgroup_keyboard_factory):
        try:
            add_demo_button(subgroup_keyboard_factory(), "g1")
            keyboard_status = "OK"
        except Exception as exc:
            keyboard_status = f"ERROR ({type(exc).__name__}: {exc})"
    else:
        keyboard_status = "MISSING (_sg_post_keyboard not supplied)"
    _LOG.warning(
        "Demo Post Link v20 handlers REGISTERED. Config=%s; Main Bot keyboard=%s. "
        "Admin diagnostic: /demopatchstatus",
        config_status, keyboard_status,
    )
    return True
