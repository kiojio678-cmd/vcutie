"""Opt-in DigiSupport-style message relay for the Indian Masala Telegram bot.

The native Telegram chat UI cannot be changed through the Bot API. This module
recreates the behavior with ordinary messages: an idle-batched 'Sent N messages'
receipt and branded responses from the support administrator. Payment flow is
not modified and private user messages are never broadcast to other customers.
"""

import asyncio
from collections import OrderedDict
from contextlib import asynccontextmanager
import html
import logging
import os
import secrets
import threading
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError


SUPPORT_CHAT_ENABLED = os.getenv("SUPPORT_CHAT_ENABLED", "1").strip().lower() not in {"0", "false", "no", "off"}
try:
    SUPPORT_ACK_DELAY_SECONDS = min(10.0, max(0.5, float(os.getenv("SUPPORT_ACK_DELAY_SECONDS", "2.5"))))
except (ValueError, TypeError):
    SUPPORT_ACK_DELAY_SECONDS = 2.5

# An earlier acknowledgement is edited instead of sending another status
# message when the same customer's messages arrive a few minutes apart.
# Only the edited status-message ID and count are held in volatile RAM.
try:
    SUPPORT_ACK_MERGE_WINDOW_SECONDS = min(3600.0, max(0.0, float(os.getenv("SUPPORT_ACK_MERGE_WINDOW_SECONDS", "300"))))
except (ValueError, TypeError):
    SUPPORT_ACK_MERGE_WINDOW_SECONDS = 300.0
SUPPORT_ACK_CACHE_MAX_ITEMS = 5000
SUPPORT_LOCK_IDLE_SECONDS = 12 * 60 * 60

SUPPORT_READ_CONFIRMATIONS_ENABLED = os.getenv("SUPPORT_READ_CONFIRMATIONS_ENABLED", "1").strip().lower() not in {"0", "false", "no", "off"}
# Read/Seen confirmations are ephemeral: max 2 hours in this process's RAM.
# They are deliberately not written to SQLite, Turso, files, or logs.
try:
    SUPPORT_READ_LOCAL_TTL_SECONDS = min(7200, max(60, int(os.getenv("SUPPORT_READ_LOCAL_TTL_SECONDS", "7200"))))
except (ValueError, TypeError):
    SUPPORT_READ_LOCAL_TTL_SECONDS = 7200
SUPPORT_READ_CACHE_MAX_ITEMS = 50000  # memory-safety bound, oldest entries evicted first
try:
    SUPPORT_RECEIPT_TZ = ZoneInfo(os.getenv("SUPPORT_RECEIPT_TIMEZONE", "Asia/Kolkata"))
except (ValueError, ZoneInfoNotFoundError):
    SUPPORT_RECEIPT_TZ = ZoneInfo("Asia/Kolkata")


class SupportChatInterface:
    def __init__(self, db_factory, admin_chat_id, save_admin_mapping):
        self.db_factory = db_factory
        self.admin_chat_id = int(admin_chat_id or 0)
        self.save_admin_mapping = save_admin_mapping
        # Optional read-only membership summary, evaluated exclusively on the
        # first NEW SUPPORT CHAT Admin header in each session. No RAM cache.
        self.new_chat_status_provider = None
        self.locks = {}
        self._lock_clock = time.monotonic
        self._lock_users = {}  # holders and waiters on the bot event loop
        self._idle_locks = OrderedDict()  # oldest last release first
        # Only volatile UI status (ACK bubbles and Read/Seen) uses local RAM.
        # Existing support sessions, tickets and message routing are unchanged.
        self._receipt_lock = threading.RLock()
        self._ack_clock = time.monotonic
        self._ack_bubbles = {}  # user_id -> last bot ACK message, session, count, expiry
        self._receipt_clock = time.monotonic
        self._receipts = {}  # token -> metadata, including a monotonic expiry
        self._admin_read_index = {}  # (user_id, copied_message_id) -> token
        self._receipt_sequence = 0

    @asynccontextmanager
    async def lock(self, user_id):
        uid = int(user_id)
        # Register before the first await. No eviction is possible while a
        # waiter is about to acquire a recently released lock.
        if uid not in self.locks:
            self.locks[uid] = asyncio.Lock()
        self._lock_users[uid] = self._lock_users.get(uid, 0) + 1
        self._idle_locks.pop(uid, None)
        try:
            async with self.locks[uid]:
                yield
        finally:
            self._lock_users[uid] -= 1
            if not self._lock_users[uid]:
                del self._lock_users[uid]
                self._idle_locks[uid] = self._lock_clock()

    def cleanup_idle_locks(self):
        """Called on the bot event loop. The 12 hours start at last release."""
        cutoff = self._lock_clock() - SUPPORT_LOCK_IDLE_SECONDS
        removed = 0
        while self._idle_locks:
            uid, last = next(iter(self._idle_locks.items()))
            if last > cutoff:
                break
            self._idle_locks.popitem(last=False)
            lock = self.locks.get(uid)
            if lock is not None and uid not in self._lock_users and not lock.locked():
                del self.locks[uid]
                removed += 1
        if removed and not self.locks:
            # Release empty hash-table capacity after a large idle period.
            self.locks.clear()
            self._idle_locks.clear()
            self._lock_users.clear()
        return removed

    @staticmethod
    def now():
        return datetime.now(timezone.utc).isoformat()

    def upgrade_schema(self):
        conn = self.db_factory()
        try:
            conn.execute("""CREATE TABLE IF NOT EXISTS support_chat_sessions (
                user_id INTEGER PRIMARY KEY,
                active INTEGER NOT NULL DEFAULT 0,
                session_no INTEGER NOT NULL DEFAULT 0,
                admin_header_message_id INTEGER,
                pending_count INTEGER NOT NULL DEFAULT 0,
                ack_version INTEGER NOT NULL DEFAULT 0,
                total_sent INTEGER NOT NULL DEFAULT 0,
                opened_at TEXT,
                closed_at TEXT,
                last_message_at TEXT
            )""")
            conn.execute("""CREATE TABLE IF NOT EXISTS support_chat_relay_map (
                admin_message_id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL,
                session_no INTEGER NOT NULL,
                created_at TEXT NOT NULL
            )""")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_support_relay_user ON support_chat_relay_map(user_id,created_at)")
            # A previous release persisted Read/Seen data; remove those old
            # records. This release never creates or writes that table again.
            conn.execute("DROP TABLE IF EXISTS support_chat_read_receipts")
            conn.commit()
        finally:
            conn.close()

    def get_state(self, user_id):
        conn = self.db_factory()
        try:
            row = conn.execute(
                "SELECT active,session_no,admin_header_message_id,pending_count,ack_version,total_sent "
                "FROM support_chat_sessions WHERE user_id=?", (int(user_id),),
            ).fetchone()
            return tuple(row) if row else None
        finally:
            conn.close()

    def active(self, user_id):
        if not SUPPORT_CHAT_ENABLED:
            return False
        try:
            state = self.get_state(user_id)
            return bool(state and int(state[0]) == 1)
        except Exception:
            # Do not break Demo, Premium or Payment if a support table is missing.
            logging.exception("Support Chat state check failed")
            return False

    def begin(self, user_id):
        user_id = int(user_id)
        conn = self.db_factory()
        try:
            row = conn.execute(
                "SELECT active,session_no FROM support_chat_sessions WHERE user_id=?",
                (user_id,),
            ).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO support_chat_sessions(user_id,active,session_no,opened_at) VALUES(?,1,1,?)",
                    (user_id, self.now()),
                )
            elif not int(row[0]):
                conn.execute(
                    "UPDATE support_chat_sessions SET active=1,session_no=?,admin_header_message_id=NULL,"
                    "pending_count=0,ack_version=ack_version+1,total_sent=0,opened_at=?,closed_at=NULL "
                    "WHERE user_id=?",
                    (int(row[1])+1, self.now(), user_id),
                )
            conn.commit()
        finally:
            conn.close()

    def close(self, user_id):
        conn = self.db_factory()
        try:
            conn.execute(
                "UPDATE support_chat_sessions SET active=0,admin_header_message_id=NULL,"
                "pending_count=0,ack_version=ack_version+1,closed_at=? WHERE user_id=?",
                (self.now(), int(user_id)),
            )
            conn.commit()
        finally:
            conn.close()

    def admin_message_user(self, message_id):
        conn = self.db_factory()
        try:
            row = conn.execute(
                "SELECT user_id FROM support_chat_relay_map WHERE admin_message_id=?",
                (int(message_id),),
            ).fetchone()
            return int(row[0]) if row else None
        finally:
            conn.close()

    def _map_admin_message(self, message_id, user_id, session_no):
        if not message_id:
            return
        conn = self.db_factory()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO support_chat_relay_map "
                "(admin_message_id,user_id,session_no,created_at) VALUES(?,?,?,?)",
                (int(message_id),int(user_id),int(session_no),self.now()),
            )
            conn.commit()
        finally:
            conn.close()
        self.save_admin_mapping(message_id, user_id)

    def _set_header(self, user_id, session_no, message_id):
        conn = self.db_factory()
        try:
            conn.execute(
                "UPDATE support_chat_sessions SET admin_header_message_id=? "
                "WHERE user_id=? AND active=1 AND session_no=?",
                (int(message_id),int(user_id),int(session_no)),
            )
            conn.commit()
        finally:
            conn.close()

    def _mark_relayed(self, user_id, message):
        """Update the pending status count only AFTER Telegram confirms copy."""
        conn = self.db_factory()
        try:
            conn.execute(
                "UPDATE support_chat_sessions SET pending_count=pending_count+1,"
                "ack_version=ack_version+1,total_sent=total_sent+1,last_message_at=? "
                "WHERE user_id=? AND active=1",
                (self.now(),int(user_id)),
            )
            row = conn.execute(
                "SELECT pending_count,ack_version FROM support_chat_sessions WHERE user_id=?",
                (int(user_id),),
            ).fetchone()
            # Existing Admin ticket-list feature remains available.
            text = (getattr(message, "text", None) or getattr(message, "caption", None) or "").strip()[:2000]
            if not text:
                text = "[Support media/attachment]"
            conn.execute(
                "INSERT INTO support_tickets(user_id,category,message,status,created_at) VALUES(?,?,?,?,?)",
                (int(user_id),"support_chat",text,"open",self.now()),
            )
            conn.commit()
            return int(row[0]),int(row[1])
        finally:
            conn.close()

    @staticmethod
    def _read_keyboard(direction, token, read_at=None):
        """Read is an explicit confirmation, never a guessed Telegram read event."""
        if not SUPPORT_READ_CONFIRMATIONS_ENABLED:
            return None
        if read_at:
            title = "✅ Seen · " + SupportChatInterface._format_time(read_at, short=True)
            return InlineKeyboardMarkup([[InlineKeyboardButton(title, callback_data="support_read_" + direction + "_" + token)]])
        title = "👁 Seen (पाहिले)" if direction == "a" else "✅ वाचले (Mark Read)"
        return InlineKeyboardMarkup([[InlineKeyboardButton(title, callback_data="support_read_" + direction + "_" + token)]])

    @staticmethod
    def _format_time(iso, short=False):
        when = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        local = when.astimezone(SUPPORT_RECEIPT_TZ)
        return local.strftime("%I:%M %p") if short else local.strftime("%d %b %Y, %I:%M %p %Z")

    @staticmethod
    def _receipt_row(item):
        """Keep the original callback row layout without database persistence."""
        return (
            item["id"], item["token"], item["user_id"], item["session_no"],
            item["direction"], item["source_message_id"],
            item["relayed_message_id"], item["read_at"],
        )

    def _remove_receipt_locked(self, token):
        item = self._receipts.pop(str(token), None)
        if item and item["direction"] == "customer_to_admin" and item["relayed_message_id"] is not None:
            key = (item["user_id"], item["relayed_message_id"])
            if self._admin_read_index.get(key) == token:
                self._admin_read_index.pop(key, None)

    def _prune_receipts_locked(self):
        """Delete expired local receipts; caller must hold _receipt_lock."""
        now = self._receipt_clock()
        for token, item in list(self._receipts.items()):
            if item["expires_monotonic"] <= now:
                self._remove_receipt_locked(token)
        # Bound memory during unexpected message bursts.
        while len(self._receipts) > SUPPORT_READ_CACHE_MAX_ITEMS:
            self._remove_receipt_locked(next(iter(self._receipts)))

    def _prune_ack_bubbles_locked(self):
        """Bound expired ACK edit state in RAM; never write ACK IDs to disk."""
        now = self._ack_clock()
        for uid, bubble in list(self._ack_bubbles.items()):
            if bubble["expires_at"] <= now:
                self._ack_bubbles.pop(uid, None)
        while len(self._ack_bubbles) > SUPPORT_ACK_CACHE_MAX_ITEMS:
            self._ack_bubbles.pop(next(iter(self._ack_bubbles)))

    def cleanup_read_cache(self):
        """Periodic cleanup of Read/Seen and ACK RAM state (no DB writes)."""
        with self._receipt_lock:
            before = len(self._receipts)
            self._prune_receipts_locked()
            self._prune_ack_bubbles_locked()
            return before - len(self._receipts)

    def _register_read_receipt(self, token, user_id, session_no, direction, source_message_id, relayed_message_id):
        """Store explicit confirmations in RAM only, for up to two hours."""
        if str(direction) not in {"customer_to_admin", "admin_to_customer"}:
            raise ValueError("Unknown Read/Seen direction")
        with self._receipt_lock:
            self._prune_receipts_locked()
            token = str(token)
            if token in self._receipts:
                raise ValueError("Duplicate Read/Seen token")
            self._receipt_sequence += 1
            item = {
                "id": self._receipt_sequence,
                "token": token,
                "user_id": int(user_id),
                "session_no": int(session_no),
                "direction": str(direction),
                "source_message_id": int(source_message_id) if source_message_id is not None else None,
                "relayed_message_id": int(relayed_message_id) if relayed_message_id is not None else None,
                "read_at": None,
                "read_by": None,
                "expires_monotonic": self._receipt_clock() + SUPPORT_READ_LOCAL_TTL_SECONDS,
            }
            self._receipts[token] = item
            if item["direction"] == "customer_to_admin" and item["relayed_message_id"] is not None:
                self._admin_read_index[(item["user_id"], item["relayed_message_id"])] = token
            self._prune_receipts_locked()

    def _get_read_receipt(self, token):
        with self._receipt_lock:
            self._prune_receipts_locked()
            item = self._receipts.get(str(token))
            return self._receipt_row(item) if item else None

    def _read_token_for_admin_message(self, admin_message_id, user_id):
        with self._receipt_lock:
            self._prune_receipts_locked()
            return self._admin_read_index.get((int(user_id), int(admin_message_id)))

    def _confirm_read(self, token, reader_id):
        """Idempotent, in-memory read confirmation: no database I/O.

        An Admin Seen click marks the selected support message plus older
        unconfirmed messages in that customer's current original session.
        Customer Read marks only the exact Admin reply. Each token expires
        two hours after creation, whether clicked or not.
        """
        with self._receipt_lock:
            self._prune_receipts_locked()
            item = self._receipts.get(str(token))
            if item is None:
                return None, 0, None
            receipt = self._receipt_row(item)
            when = self.now()
            count = 0
            if item["direction"] == "customer_to_admin":
                for candidate in self._receipts.values():
                    if (candidate["user_id"] == item["user_id"]
                            and candidate["session_no"] == item["session_no"]
                            and candidate["direction"] == "customer_to_admin"
                            and candidate["id"] <= item["id"]
                            and candidate["read_at"] is None):
                        candidate["read_at"] = when
                        candidate["read_by"] = int(reader_id)
                        count += 1
            elif item["read_at"] is None:
                item["read_at"] = when
                item["read_by"] = int(reader_id)
                count = 1
            return receipt, count, item["read_at"]

    async def _notify_read(self, bot, receipt, count, when):
        if not receipt or not count:
            return
        uid = int(receipt[2])
        readable = self._format_time(when)
        if receipt[4] == 'customer_to_admin':
            target = uid
            message = (
                "👀 <b>Admin Seen (पाहिले)</b>\n"
                f"✅ Admin ने तुमचे {count} message" + ("s" if count != 1 else "") + " वाचल्याची पुष्टी केली.\n"
                f"🕒 <b>{readable}</b>"
            )
        else:
            target = self.admin_chat_id
            message = (
                f"👀 <b>Customer Read Confirmation</b>\n"
                f"👤 Customer ID: <code>{uid}</code>\n"
                "✅ ग्राहकाने Support Reply वाचल्याची पुष्टी केली.\n"
                f"🕒 <b>{readable}</b>"
            )
        try:
            await bot.send_message(chat_id=target, text=message, parse_mode="HTML", disable_notification=True)
        except TelegramError:
            logging.exception("Support read confirmation notice could not be sent to %s", target)

    async def _update_read_button(self, bot, chat_id, message_id, direction, token, when):
        if not when or not message_id or not SUPPORT_READ_CONFIRMATIONS_ENABLED:
            return
        try:
            await bot.edit_message_reply_markup(
                chat_id=int(chat_id), message_id=int(message_id),
                reply_markup=self._read_keyboard(direction, token, when),
            )
        except (TelegramError, AttributeError):
            # The RAM confirmation remains valid even if Telegram refuses this edit.
            logging.debug("Support read status button could not be updated", exc_info=True)

    async def mark_seen_on_admin_reply(self, bot, user_id, replied_to_admin_message_id, admin_id):
        """Replying to a specific customer message itself confirms that it was seen."""
        if not SUPPORT_READ_CONFIRMATIONS_ENABLED:
            return
        token = self._read_token_for_admin_message(replied_to_admin_message_id, user_id)
        if not token:
            return
        receipt, count, when = self._confirm_read(token, admin_id)
        if receipt and count:
            await self.flush_ack(bot, int(receipt[2]))
            await self._notify_read(bot, receipt, count, when)
            await self._update_read_button(bot, self.admin_chat_id, receipt[6], "a", token, when)

    async def confirm_read_callback(self, update, context, is_admin_user=False):
        query = getattr(update, "callback_query", None)
        user = getattr(update, "effective_user", None)
        chat = getattr(update, "effective_chat", None)
        if not SUPPORT_READ_CONFIRMATIONS_ENABLED or not query or not user or not chat:
            if query:
                await query.answer("Read confirmations are disabled.")
            return
        try:
            _, _, direction, token = str(query.data).split("_", 3)
        except ValueError:
            await query.answer("Invalid read action.", show_alert=True)
            return
        if direction not in {"a", "c"}:
            await query.answer("Invalid read action.", show_alert=True)
            return
        receipt = self._get_read_receipt(token)
        if not receipt:
            await query.answer("Read/Seen वेळ संपली (2 तास) किंवा Bot restart झाला.", show_alert=True)
            return
        correct_direction = (direction == "a" and receipt[4] == "customer_to_admin") or (direction == "c" and receipt[4] == "admin_to_customer")
        allowed = (
            is_admin_user and direction == "a" and int(user.id) == self.admin_chat_id and int(chat.id) == self.admin_chat_id
        ) or (
            not is_admin_user and direction == "c" and int(user.id) == int(receipt[2])
            and getattr(chat, "type", None) == "private" and int(chat.id) == int(receipt[2])
        )
        if not correct_direction or not allowed:
            await query.answer("This message belongs to another account.", show_alert=True)
            return
        # Reject callbacks pasted onto unrelated chats/message IDs.
        displayed_message_id = getattr(getattr(query, "message", None), "message_id", None)
        if displayed_message_id is not None and receipt[6] is not None and int(displayed_message_id) != int(receipt[6]):
            await query.answer("Invalid message.", show_alert=True)
            return
        receipt, count, when = self._confirm_read(token, int(user.id))
        await query.answer("Read confirmed" if count else "Already confirmed")
        await self._update_read_button(context.bot, chat.id, receipt[6], direction, token, when)
        if count:
            if direction == "a":
                await self.flush_ack(context.bot, int(receipt[2]))
            await self._notify_read(context.bot, receipt, count, when)

    @staticmethod
    def open_keyboard():
        # Give customers access to every core business feature directly from
        # Support Chat. Business callbacks terminate Support mode (not the bot).
        return InlineKeyboardMarkup([
            [InlineKeyboardButton("🎁 Free Demo", callback_data="menu_demo"),
             InlineKeyboardButton("💎 Premium Plans", callback_data="menu_payment")],
            [InlineKeyboardButton("📋 My Premium", callback_data="menu_validity"),
             InlineKeyboardButton("🏠 Main Menu", callback_data="support_chat_home")],
            [InlineKeyboardButton("❌ Close Support Chat", callback_data="support_chat_close")],
        ])

    @staticmethod
    def help_keyboard():
        return InlineKeyboardMarkup([
            [InlineKeyboardButton("\U0001f3a7 Chat with Support", callback_data="support_chat_open")],
        ])

    @staticmethod
    def intro_text():
        return (
            "\U0001f3a7 <b>INDIAN MASALA SUPPORT</b>\n"
            "\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\u2501\n\n"
            "\U0001f4ac Send your messages here. Text, photos, videos and voice notes are supported.\n"
            "\U0001f4e9 Your messages are sent privately to Admin.\n"
            "\u2714 You will see <b>Sent \u00b7 N messages</b> when they are delivered.\n"
            "\U0001f4e8 Admin replies will appear here as <b>Support</b>.\n\n"
            "\U0001f441 Seen/Read times are shown only after someone confirms with the button.\n"
            "A bot cannot detect when someone merely opens a Telegram message.\n\n"
            "Please do not send passwords, OTPs or private credentials."
        )

    async def open(self, update, context):
        if not SUPPORT_CHAT_ENABLED:
            await update.effective_message.reply_text("Support Chat is currently unavailable.")
            return
        uid = int(update.effective_user.id)
        if not self.admin_chat_id:
            await update.effective_message.reply_text("Support is not configured. Please contact the Admin directly.")
            return
        self.begin(uid)
        query = getattr(update, "callback_query", None)
        if query:
            await query.answer()
            try:
                await query.edit_message_text(
                    self.intro_text(),parse_mode="HTML",reply_markup=self.open_keyboard(),
                    disable_web_page_preview=True,
                )
                return
            except TelegramError:
                pass
        await context.bot.send_message(
            chat_id=uid,text=self.intro_text(),parse_mode="HTML",reply_markup=self.open_keyboard(),
            disable_web_page_preview=True,
        )

    @staticmethod
    def _ack_text(count):
        return "\u2714 <b>Sent</b> \u00b7 <i>" + str(count) + (" message" if count == 1 else " messages") + "</i>"

    async def _flush_locked(self, bot, user_id, expected_version=None):
        """Send one ACK for a burst, and edit it for follow-up messages.

        No acknowledgement IDs/counters are written to SQLite, Turso or files.
        The already-existing support pending_count is still cleared normally.
        """
        state = self.get_state(user_id)
        if not state or not int(state[3]):
            return False
        uid = int(user_id)
        session_no, count, version = int(state[1]), int(state[3]), int(state[4])
        if expected_version is not None and int(expected_version) != version:
            return False
        with self._receipt_lock:
            self._prune_ack_bubbles_locked()
            previous = self._ack_bubbles.get(uid)
            previous = dict(previous) if previous and previous["session_no"] == session_no else None
        # If ACK 1 was already sent, edit *that very same Telegram bubble*
        # into ACK 2 rather than sending a second ACK 1 to the customer.
        combined_count = previous["count"] + count if previous else count
        ack_message_id = None
        if previous:
            try:
                await bot.edit_message_text(
                    chat_id=uid,
                    message_id=previous["message_id"],
                    text=self._ack_text(combined_count),
                    parse_mode="HTML",
                )
                ack_message_id = previous["message_id"]
            except (TelegramError, AttributeError):
                # A user may have removed the previous message or the API may
                # disallow editing. Fallback to a *new* correctly-sized ACK.
                logging.debug("Support ACK edit unavailable; sending a new receipt", exc_info=True)
                combined_count = count
        if ack_message_id is None:
            try:
                sent = await bot.send_message(
                    chat_id=uid, text=self._ack_text(combined_count),
                    parse_mode="HTML", disable_notification=True,
                )
                ack_message_id = getattr(sent, "message_id", None)
            except TelegramError:
                logging.exception("Support Chat acknowledgement not delivered to user=%s", uid)
                return False
        conn = self.db_factory()
        try:
            conn.execute(
                "UPDATE support_chat_sessions SET pending_count=0 WHERE user_id=? "
                "AND pending_count=? AND ack_version=?",
                (uid, count, version),
            )
            conn.commit()
        finally:
            conn.close()
        with self._receipt_lock:
            self._prune_ack_bubbles_locked()
            if ack_message_id and SUPPORT_ACK_MERGE_WINDOW_SECONDS > 0:
                self._ack_bubbles[uid] = {
                    "session_no": session_no,
                    "message_id": int(ack_message_id),
                    "count": combined_count,
                    "expires_at": self._ack_clock() + SUPPORT_ACK_MERGE_WINDOW_SECONDS,
                }
            else:
                self._ack_bubbles.pop(uid, None)
            self._prune_ack_bubbles_locked()
        return True

    async def flush_ack(self, bot, user_id, expected_version=None):
        async with self.lock(user_id):
            return await self._flush_locked(bot,user_id,expected_version)

    def _cancel_ack_jobs(self, job_queue, user_id):
        if not job_queue:
            return
        try:
            for job in job_queue.get_jobs_by_name("support_ack_" + str(int(user_id))):
                job.schedule_removal()
        except Exception:
            logging.exception("Could not remove previous support ACK timer")

    async def end(self, update, context, show_home=False):
        uid = int(update.effective_user.id)
        self._cancel_ack_jobs(getattr(context, "job_queue", None),uid)
        await self.flush_ack(context.bot,uid)
        self.close(uid)
        query = getattr(update, "callback_query", None)
        if query and not show_home:
            await query.answer()
        if show_home:
            return
        text = "\u2705 <b>Support Chat closed</b>\n\nUse /support to talk to Admin again."
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("\U0001f3a7 Chat with Support",callback_data="support_chat_open")],
                                   [InlineKeyboardButton("\U0001f3e0 Main Menu",callback_data="menu_home")]])
        if query:
            try:
                await query.edit_message_text(text,parse_mode="HTML",reply_markup=kb)
                return
            except TelegramError:
                pass
        await context.bot.send_message(chat_id=uid,text=text,parse_mode="HTML",reply_markup=kb)

    async def relay(self, update, context):
        user = update.effective_user
        message = update.effective_message
        chat = update.effective_chat
        if not SUPPORT_CHAT_ENABLED or not user or not message or not chat or not self.active(user.id):
            return False
        if not self.admin_chat_id:
            await message.reply_text("Support is not configured. Please contact the Admin directly.")
            return True
        uid = int(user.id)
        async with self.lock(uid):
            state = self.get_state(uid)
            if not state or not state[0]:
                return False
            session_no = int(state[1])
            if not state[2]:
                display_name = html.escape(str(getattr(user, "full_name", "") or getattr(user,"first_name", "User")))
                username = getattr(user, "username", None)
                user_tag = ("@" + html.escape(username)) if username else "(none)"
                # Membership is read only when generating a NEW SUPPORT CHAT
                # header. Following customer messages only relay as messages.
                membership_section = ""
                provider = self.new_chat_status_provider
                if callable(provider):
                    try:
                        membership_section = str(provider(uid) or "").strip()
                    except Exception:
                        logging.exception("Could not check membership for new Support Chat user=%s", uid)
                        membership_section = "⚠️ <b>Membership status unavailable</b>"
                # Leave sufficient room under Telegram's 4096 character limit.
                if len(membership_section) > 2500:
                    membership_section = "⚠️ <b>Membership details too long to display</b>"
                header_text = (
                    "\U0001f3a7 <b>NEW SUPPORT CHAT</b>\n\n"
                    f"\U0001f464 User: {display_name}\n"
                    f"Username: {user_tag}\n"
                    f"\U0001f194 ID: <code>{uid}</code>"
                )
                if membership_section:
                    header_text += "\n\n━━━━━━━━━━━━━━━━━━\n" + membership_section
                header_text += "\n\nReply to this header or any message below to respond privately."
                try:
                    header = await context.bot.send_message(
                        chat_id=self.admin_chat_id,
                        text=header_text,
                        parse_mode="HTML",
                    )
                except TelegramError:
                    logging.exception("Support Chat header failed for user=%s",uid)
                    await message.reply_text("\u274c Message not delivered. Please try again later.")
                    return True
                header_id = getattr(header,"message_id",None)
                if header_id:
                    self._set_header(uid,session_no,header_id)
                    self._map_admin_message(header_id,uid,session_no)
            token = secrets.token_urlsafe(9) if SUPPORT_READ_CONFIRMATIONS_ENABLED else None
            read_markup = self._read_keyboard("a", token) if token else None
            try:
                copied = await context.bot.copy_message(
                    chat_id=self.admin_chat_id,from_chat_id=chat.id,message_id=message.message_id,
                    reply_markup=read_markup,
                )
            except TelegramError:
                logging.exception("Support Chat message relay failed for user=%s",uid)
                await message.reply_text("\u274c Message not delivered. Please try again later.")
                return True
            copied_id = getattr(copied,"message_id",None)
            if copied_id:
                self._map_admin_message(copied_id,uid,session_no)
                if token:
                    self._register_read_receipt(token,uid,session_no,"customer_to_admin",message.message_id,copied_id)
            _,version = self._mark_relayed(uid,message)
        job_queue = getattr(context,"job_queue",None)
        if job_queue:
            self._cancel_ack_jobs(job_queue,uid)
            try:
                job_queue.run_once(
                    support_chat_ack_job,
                    when=SUPPORT_ACK_DELAY_SECONDS,
                    data={"uid":uid,"version":version,"feature":self},
                    name="support_ack_"+str(uid),
                )
            except Exception:
                logging.exception("Support ACK scheduling failed; sending immediately")
                await self.flush_ack(context.bot,uid)
        else:
            await self.flush_ack(context.bot,uid)
        return True

    async def admin_reply(self, update, context, user_id):
        message = update.effective_message
        uid = int(user_id)
        text = getattr(message,"text",None) or ""
        state = self.get_state(uid)
        session_no = int(state[1]) if state else 0
        token = secrets.token_urlsafe(9) if SUPPORT_READ_CONFIRMATIONS_ENABLED else None
        read_markup = self._read_keyboard("c",token) if token else None
        reply_delivered_id = None
        try:
            if text and len(text) <= 3750:
                sent = await context.bot.send_message(
                    chat_id=uid,
                    text="\U0001f4e9 <b>Support</b>\n\n"+html.escape(text),
                    parse_mode="HTML",disable_web_page_preview=True,reply_markup=read_markup,
                )
                reply_delivered_id = getattr(sent,"message_id",None)
            else:
                sent = await context.bot.send_message(chat_id=uid,text="\U0001f4e9 <b>Support</b>",parse_mode="HTML",reply_markup=read_markup)
                await context.bot.copy_message(
                    chat_id=uid,from_chat_id=update.effective_chat.id,message_id=message.message_id,
                )
                reply_delivered_id = getattr(sent,"message_id",None)
        except TelegramError as exc:
            await message.reply_text("\u274c Could not send reply: " + str(exc)[:200])
            return
        if token and reply_delivered_id:
            self._register_read_receipt(token,uid,session_no,"admin_to_customer",message.message_id,reply_delivered_id)
        # The administrator explicitly replying to a copied support message
        # confirms that message was seen. Mere opening of Telegram is NOT tracked.
        reply_to = getattr(message,"reply_to_message",None)
        if reply_to:
            await self.mark_seen_on_admin_reply(
                context.bot, uid, reply_to.message_id,
                int(getattr(getattr(update,"effective_user",None),"id",None) or self.admin_chat_id),
            )
        # Existing support inbox shows answered rather than accumulating open tickets.
        conn = self.db_factory()
        try:
            conn.execute(
                "UPDATE support_tickets SET status='answered' "
                "WHERE user_id=? AND category='support_chat' AND status='open'",
                (uid,),
            )
            conn.commit()
        finally:
            conn.close()
        await message.reply_text("\u2714 Reply sent to user")


async def support_chat_ack_job(context):
    data = getattr(getattr(context,"job",None),"data",None) or {}
    feature = data.get("feature")
    if feature:
        await feature.flush_ack(context.bot,data.get("uid"),data.get("version"))
