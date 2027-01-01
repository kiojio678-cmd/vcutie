"""Install into the EXISTING Main Bot to reply to signed Demo Assistant alerts.

The existing Main Bot keeps its own Turso URL and token. The Demo Bot does NOT
need either credential. The only new Turso table is a tiny reply dedupe ledger,
created in the Main Bot service on first valid reply.

All membership/payment logic remains exclusively in the Main Bot.
"""
from __future__ import annotations

import logging
import os

import httpx
from telegram import Update
from telegram.ext import Application, ApplicationHandlerStop, ContextTypes, MessageHandler, filters
from route_auth import parse_header

LOG = logging.getLogger("indian_masala_demo_bridge")


def _main_turso_endpoint() -> str:
    raw = os.environ["TURSO_DATABASE_URL"].strip().rstrip("/")
    if raw.startswith("libsql://"):
        raw = "https://" + raw[len("libsql://"):]
    if not raw.startswith("https://"):
        raise ValueError("Main Bot TURSO_DATABASE_URL must use https:// or libsql://")
    return raw + "/v2/pipeline"


def _sql_args(*args):
    return [{"type": "integer", "value": str(a)} if isinstance(a, int)
            else {"type": "text", "value": str(a)} for a in args]


async def _query(sql: str, *params) -> dict:
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(
            _main_turso_endpoint(),
            headers={"Authorization": "Bearer " + os.environ["TURSO_AUTH_TOKEN"]},
            json={"requests": [
                {"type": "execute", "stmt": {"sql": sql, "args": _sql_args(*params)}},
                {"type": "close"},
            ]},
        )
        response.raise_for_status()
        entry = response.json()["results"][0]
        if entry.get("type") != "ok":
            raise RuntimeError("Main Bot Turso query failed")
        return entry["response"]["result"]


async def _reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    actor = update.effective_user
    if not msg or not actor or not msg.reply_to_message:
        return
    if actor.id not in {
        int(x.strip()) for x in os.environ["DEMO_ASSISTANT_ADMIN_IDS"].split(",") if x.strip().isdigit()
    }:
        return
    original = msg.reply_to_message
    # Only replies to alerts authored by THIS bot are eligible; never process
    # customer-injected text merely containing a fabricated route line.
    if not original.from_user or original.from_user.id != context.bot.id:
        return
    route = parse_header(os.environ["DEMO_BRIDGE_SECRET"], original.text or original.caption or "")
    if not route:
        return
    ticket_id, user_id = route
    try:
        if not msg.text or not msg.text.strip():
            await msg.reply_text("Reply with TEXT to the signed Demo Assistant alert.")
            raise ApplicationHandlerStop
        # This is a NEW isolated table, not a paid-membership table. An atomic
        # unique primary key stops two admins replying to one ticket at once.
        await _query("""CREATE TABLE IF NOT EXISTS da_main_ticket_responses (
            ticket_id TEXT PRIMARY KEY, customer_id INTEGER NOT NULL,
            admin_id INTEGER NOT NULL, status TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            sent_at TEXT
        )""")
        claimed = await _query(
            """INSERT OR IGNORE INTO da_main_ticket_responses
               (ticket_id,customer_id,admin_id,status) VALUES(?,?,?,'claimed')""",
            ticket_id, user_id, actor.id,
        )
        if claimed.get("affected_row_count", 0) != 1:
            await msg.reply_text("Another admin already replied to this Demo ticket.")
            raise ApplicationHandlerStop
        try:
            async with httpx.AsyncClient(timeout=35) as client:
                response = await client.post(
                    "https://api.telegram.org/bot" + os.environ["DEMO_BOT_TOKEN"] + "/sendMessage",
                    json={"chat_id": user_id,
                          "text": "Indian Masala Support:\n" + msg.text.strip()[:3800]},
                )
                response.raise_for_status()
                if not response.json().get("ok"):
                    raise RuntimeError("Demo Bot delivery failed")
        except Exception:
            await _query(
                "DELETE FROM da_main_ticket_responses WHERE ticket_id=? AND admin_id=? AND status='claimed'",
                ticket_id, actor.id,
            )
            raise
        await _query(
            """UPDATE da_main_ticket_responses SET status='sent',sent_at=CURRENT_TIMESTAMP
               WHERE ticket_id=? AND admin_id=? AND status='claimed'""",
            ticket_id, actor.id,
        )
        await msg.reply_text(f"Reply sent via @Newdemovideobot to user {user_id}.")
    except ApplicationHandlerStop:
        raise
    except Exception:
        LOG.exception("Demo Assistant support reply failed, without changing payment state")
        await msg.reply_text("Demo reply failed. Check Main Bot Turso/Telegram logs and retry.")
    raise ApplicationHandlerStop


def install_main_bot_bridge(application: Application) -> None:
    required = ("DEMO_BOT_TOKEN", "DEMO_ASSISTANT_ADMIN_IDS", "DEMO_BRIDGE_SECRET",
                "TURSO_DATABASE_URL", "TURSO_AUTH_TOKEN")
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        raise ValueError("Main Bot bridge vars missing: " + ", ".join(missing))
    if len(os.environ["DEMO_BRIDGE_SECRET"]) < 32:
        raise ValueError("DEMO_BRIDGE_SECRET must be at least 32 characters")
    application.add_handler(
        MessageHandler(filters.ChatType.PRIVATE & filters.REPLY & ~filters.COMMAND, _reply),
        group=-20,
    )
