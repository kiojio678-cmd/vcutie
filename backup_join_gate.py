"""Backup-channel gate with legacy-user exemption and manual Demo verification.

Optionally supports auto-verify for non-Demo-only deployments. In demo-only
mode, the user presses "I HAVE JOINED BACKUP" and membership is checked at
that moment before issuing the requested trial; no auto-DM or background
membership polling is performed in that mode.

The first enabled startup snapshots existing local DB user IDs. ONLY people
absent from that snapshot are gated. Their pending /start intent survives a
restart and channel-member updates (including single-use invite joins) can
finish verification without pressing a Verify button. A throttled membership
poll is a fallback if Telegram's chat_member update is delayed or missed.

The code does not import old users into Telegram, mass-message anybody, or
modify subscriptions. Channel verification requires the bot to be a member
administrator and the chat_member update to be delivered by Telegram.

Optional short-lived, per-user backup invite links use ``member_limit=1`` AND
are revoked after a confirmed join. Telegram defines member_limit as a limit
on simultaneous members, not an irreversible one-time redemption; revocation
is necessary to approximate true one-use behavior. Missed updates are handled
by the membership poll and an expiration timeout. Only links minted by this
bot are ever revoked; the owner's public backup URL is left untouched.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from urllib.parse import urlsplit

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError
from telegram.ext import ApplicationHandlerStop

LOG = logging.getLogger(__name__)
_PENDING_START_KEY = "backup_channel_pending_start_args"
_VERIFY_ACTION = "backup_channel_join_verify"
_ALLOWED_PAYLOADS = {"demo", "premium", "websitebuy", "language", "indianmasala_demo",
                     "demo_command", "demo_pick_marathi", "life_demo_bbc", "life_demo_album"}


def _valid_telegram_invite(url: str) -> bool:
    try:
        p = urlsplit(url)
        return p.scheme == "https" and p.netloc.lower() in {
            "t.me", "www.t.me", "telegram.me", "www.telegram.me"
        } and bool(p.path.strip("/"))
    except (TypeError, ValueError):
        return False


def _is_member_status(member) -> bool | None:
    raw = getattr(member, "status", "")
    status = str(getattr(raw, "value", raw)).lower()
    if status in {"member", "administrator", "creator", "owner"}:
        return True
    if status == "restricted":
        return bool(getattr(member, "is_member", False))
    if status in {"left", "kicked", "banned"}:
        return False
    return None


def _command_start_args(message, allowed_payloads=None):
    txt = str(getattr(message, "text", "") or "").strip()
    parts = txt.split(maxsplit=1)
    if not parts or parts[0].split("@", 1)[0].lower() != "/start":
        return None
    if len(parts) < 2:
        return []
    payload = parts[1].split()[0].strip().lower()
    return [payload] if payload in (allowed_payloads or _ALLOWED_PAYLOADS) else []


class BackupJoinStore:
    """SQLite-local state. Never mirror these workflow tables to Turso."""

    def __init__(self, connect):
        self.connect = connect

    def initialize(self):
        """One-time atomic freeze of legacy bot users, before polling starts.

        A successful marker prevents later joins or restarts from being granted
        old-user exemptions. Preserve the Railway volume / backup bundle.
        """
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("""CREATE TABLE IF NOT EXISTS backup_gate_legacy (
                user_id INTEGER PRIMARY KEY)""")
            conn.execute("""CREATE TABLE IF NOT EXISTS backup_gate_rollout (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), started_at TEXT NOT NULL)""")
            conn.execute("""CREATE TABLE IF NOT EXISTS backup_gate_new (
                user_id INTEGER PRIMARY KEY,
                first_name TEXT NOT NULL DEFAULT '',
                last_name TEXT NOT NULL DEFAULT '',
                username TEXT NOT NULL DEFAULT '',
                payload TEXT NOT NULL DEFAULT '',
                state TEXT NOT NULL DEFAULT 'waiting',
                created_at TEXT NOT NULL,
                verified_at TEXT,
                claimed_at REAL NOT NULL DEFAULT 0,
                next_check_at REAL NOT NULL DEFAULT 0,
                checks INTEGER NOT NULL DEFAULT 0
            )""")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_backup_gate_waiting ON backup_gate_new(state,next_check_at)")
            conn.execute("""CREATE TABLE IF NOT EXISTS backup_gate_channel_members (
                user_id INTEGER PRIMARY KEY,
                last_update_at TEXT NOT NULL,
                present INTEGER NOT NULL DEFAULT 0,
                joins INTEGER NOT NULL DEFAULT 0,
                last_invite_name TEXT NOT NULL DEFAULT ''
            )""")
            # Dedicated personal join URLs; stored only in local Railway SQLite.
            # Keep used links so late member events can identify and revoke them.
            conn.execute("""CREATE TABLE IF NOT EXISTS backup_gate_one_use_invites (
                invite_url TEXT PRIMARY KEY,
                target_user_id INTEGER NOT NULL,
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL,
                used_at REAL,
                used_by_user_id INTEGER,
                revoked_at REAL
            )""")
            conn.execute("""CREATE INDEX IF NOT EXISTS idx_backup_gate_invites_user
                ON backup_gate_one_use_invites(target_user_id,expires_at)""")
            conn.execute("""CREATE INDEX IF NOT EXISTS idx_backup_gate_invites_revoke
                ON backup_gate_one_use_invites(used_at,revoked_at)""")
            current = conn.execute("SELECT started_at FROM backup_gate_rollout WHERE singleton=1").fetchone()
            if not current:
                conn.execute("INSERT OR IGNORE INTO backup_gate_legacy(user_id) SELECT user_id FROM users WHERE user_id>0")
                # Some prior subscriptions may not have a users row. Include them.
                cols = {r[1] for r in conn.execute("PRAGMA table_info(subscriptions)").fetchall()}
                if "user_id" in cols:
                    conn.execute("INSERT OR IGNORE INTO backup_gate_legacy(user_id) SELECT user_id FROM subscriptions WHERE user_id>0")
                conn.execute("INSERT INTO backup_gate_rollout VALUES(1,?)", (datetime.now(timezone.utc).isoformat(),))
            count = conn.execute("SELECT COUNT(*) FROM backup_gate_legacy").fetchone()[0]
            conn.commit()
            LOG.info("Backup Join new-only rollout: %s grandfathered legacy users; snapshot=%s", count, "existing" if current else "created")
            return count
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def legacy(self, uid: int) -> bool:
        conn = self.connect()
        try:
            return conn.execute("SELECT 1 FROM backup_gate_legacy WHERE user_id=?", (int(uid),)).fetchone() is not None
        finally:
            conn.close()

    def waiting(self, uid):
        conn = self.connect()
        try:
            return conn.execute("SELECT state,payload,first_name,last_name,username FROM backup_gate_new WHERE user_id=?", (int(uid),)).fetchone()
        finally:
            conn.close()

    def set_waiting(self, uid, *, payload=None, user=None):
        uid = int(uid)
        if uid <= 0:
            return
        now = datetime.now(timezone.utc).isoformat()
        first = str(getattr(user, "first_name", "") or "")[:120]
        last = str(getattr(user, "last_name", "") or "")[:120]
        name = str(getattr(user, "username", "") or "")[:120]
        raw_payload = (str(payload or "").lower() if payload is not None else None)
        if raw_payload is not None and raw_payload not in _ALLOWED_PAYLOADS:
            raw_payload = ""
        conn = self.connect()
        try:
            conn.execute("""INSERT INTO backup_gate_new (
                user_id,first_name,last_name,username,payload,state,created_at,next_check_at)
                VALUES (?,?,?,?,?,'waiting',?,?)
                ON CONFLICT(user_id) DO UPDATE SET
                    first_name=CASE WHEN excluded.first_name!='' THEN excluded.first_name ELSE backup_gate_new.first_name END,
                    last_name=CASE WHEN excluded.last_name!='' THEN excluded.last_name ELSE backup_gate_new.last_name END,
                    username=CASE WHEN excluded.username!='' THEN excluded.username ELSE backup_gate_new.username END,
                    payload=COALESCE(?,backup_gate_new.payload),
                    state='waiting', claimed_at=0, next_check_at=MIN(backup_gate_new.next_check_at,excluded.next_check_at)
            """, (uid, first, last, name, raw_payload or "", now, time.time() + 10, raw_payload))
            conn.commit()
        finally:
            conn.close()

    def mark_verified(self, uid):
        conn = self.connect()
        try:
            conn.execute("""UPDATE backup_gate_new
                SET state='verified', verified_at=?, claimed_at=0, next_check_at=0,
                    payload='' WHERE user_id=?""", (datetime.now(timezone.utc).isoformat(), int(uid)))
            conn.commit()
        finally:
            conn.close()

    def claim_waiting(self, uid):
        """Atomic claim for join-event/poll/button; abandoned claims expire."""
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("""SELECT payload,first_name,last_name,username FROM backup_gate_new
                WHERE user_id=? AND (state='waiting' OR (state='processing' AND claimed_at<?))""",
                (int(uid), time.time() - 90)).fetchone()
            if row:
                conn.execute("UPDATE backup_gate_new SET state='processing', claimed_at=? WHERE user_id=?", (time.time(), int(uid)))
            conn.commit()
            return row
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def release(self, uid, *, error=False):
        conn = self.connect()
        try:
            conn.execute("""UPDATE backup_gate_new
                SET state='waiting',claimed_at=0,checks=checks+1,
                    next_check_at=? WHERE user_id=? AND state='processing'""",
                (time.time() + (60 if error else 15), int(uid)))
            conn.commit()
        finally:
            conn.close()

    def postpone(self, uid, *, error=False):
        conn = self.connect()
        try:
            conn.execute("""UPDATE backup_gate_new
                SET checks=checks+1,
                    next_check_at=? WHERE user_id=? AND state='waiting'""",
                (time.time() + (120 if error else 45), int(uid)))
            conn.commit()
        finally:
            conn.close()

    def record_channel_member(self, uid, *, joined: bool, invite_name=""):
        """Channel join/leave signal, even from a one-use invite. No invite secret."""
        conn = self.connect()
        try:
            conn.execute("""INSERT INTO backup_gate_channel_members
                (user_id,last_update_at,present,joins,last_invite_name)
                VALUES(?,?,?,?,?)
                ON CONFLICT(user_id) DO UPDATE SET
                    last_update_at=excluded.last_update_at,
                    present=excluded.present,
                    joins=backup_gate_channel_members.joins+excluded.joins,
                    last_invite_name=CASE WHEN excluded.last_invite_name!='' THEN excluded.last_invite_name ELSE backup_gate_channel_members.last_invite_name END
            """, (int(uid), datetime.now(timezone.utc).isoformat(), 1 if joined else 0,
                  1 if joined else 0, str(invite_name or "")[:100]))
            conn.commit()
        finally:
            conn.close()

    def stats(self):
        conn = self.connect()
        try:
            legacy = conn.execute("SELECT COUNT(*) FROM backup_gate_legacy").fetchone()[0]
            waiting = conn.execute("SELECT COUNT(*) FROM backup_gate_new WHERE state!='verified'").fetchone()[0]
            verified = conn.execute("SELECT COUNT(*) FROM backup_gate_new WHERE state='verified'").fetchone()[0]
            joined = conn.execute("SELECT COUNT(*) FROM backup_gate_channel_members WHERE present=1").fetchone()[0]
            recent = conn.execute("""SELECT user_id,joins,last_update_at FROM backup_gate_channel_members
                WHERE present=1 ORDER BY last_update_at DESC LIMIT 12""").fetchall()
            personal_links = conn.execute("""SELECT COUNT(*),
                COALESCE(SUM(CASE WHEN used_at IS NOT NULL THEN 1 ELSE 0 END),0),
                COALESCE(SUM(CASE WHEN revoked_at IS NOT NULL THEN 1 ELSE 0 END),0)
                FROM backup_gate_one_use_invites""").fetchone()
            return {"legacy": legacy, "waiting": waiting, "verified": verified,
                    "observed_channel_members": joined, "recent": recent,
                    "personal_invites_created": int(personal_links[0]),
                    "personal_invites_consumed": int(personal_links[1]),
                    "personal_invites_revoked": int(personal_links[2])}
        finally:
            conn.close()

    def candidates(self, *, limit=20):
        conn = self.connect()
        try:
            return [int(row[0]) for row in conn.execute("""SELECT user_id FROM backup_gate_new
                WHERE state='waiting' AND next_check_at<=?
                ORDER BY next_check_at ASC LIMIT ?""", (time.time(), max(1, min(30, int(limit))))).fetchall()]
        finally:
            conn.close()

    def current_personal_invite(self, uid, *, minimum_remaining=30):
        """Return this user's existing unconsumed link while it is still usable."""
        conn = self.connect()
        try:
            row = conn.execute("""SELECT invite_url FROM backup_gate_one_use_invites
                WHERE target_user_id=? AND used_at IS NULL AND revoked_at IS NULL
                  AND expires_at>? ORDER BY created_at DESC LIMIT 1""",
                (int(uid), time.time() + float(minimum_remaining))).fetchone()
            return str(row[0]) if row else None
        finally:
            conn.close()

    def remember_personal_invite(self, uid, invite_url, *, expires_at):
        conn = self.connect()
        try:
            conn.execute("""INSERT INTO backup_gate_one_use_invites
                (invite_url,target_user_id,created_at,expires_at) VALUES(?,?,?,?)""",
                (str(invite_url), int(uid), time.time(), float(expires_at)))
            conn.commit()
        finally:
            conn.close()

    def consume_invite_used_to_join(self, invite_url, joined_uid):
        """Mark only a bot-issued personal link. Never touch a public/admin link."""
        conn = self.connect()
        try:
            row = conn.execute("""SELECT target_user_id,revoked_at FROM backup_gate_one_use_invites
                WHERE invite_url=?""", (str(invite_url),)).fetchone()
            if row and row[1] is None:
                conn.execute("""UPDATE backup_gate_one_use_invites
                    SET used_at=COALESCE(used_at,?), used_by_user_id=COALESCE(used_by_user_id,?)
                    WHERE invite_url=?""", (time.time(), int(joined_uid), str(invite_url)))
                conn.commit()
            return bool(row and row[1] is None)
        finally:
            conn.close()

    def consume_user_invites(self, uid):
        """User now has confirmed membership; invalidate their outstanding URLs."""
        conn = self.connect()
        try:
            conn.execute("""UPDATE backup_gate_one_use_invites
                SET used_at=COALESCE(used_at,?)
                WHERE target_user_id=? AND revoked_at IS NULL AND expires_at>?""",
                (time.time(), int(uid), time.time()))
            result = [str(row[0]) for row in conn.execute("""SELECT invite_url
                FROM backup_gate_one_use_invites
                WHERE target_user_id=? AND used_at IS NOT NULL
                  AND revoked_at IS NULL AND expires_at>?""",
                (int(uid), time.time())).fetchall()]
            conn.commit()
            return result
        finally:
            conn.close()

    def revoke_complete(self, invite_url):
        conn = self.connect()
        try:
            conn.execute("UPDATE backup_gate_one_use_invites SET revoked_at=? WHERE invite_url=?",
                         (time.time(), str(invite_url)))
            conn.commit()
        finally:
            conn.close()

    def revoke_retry_candidates(self, limit=10):
        conn = self.connect()
        try:
            return [str(row[0]) for row in conn.execute("""SELECT invite_url
                FROM backup_gate_one_use_invites WHERE used_at IS NOT NULL
                  AND revoked_at IS NULL AND expires_at>?
                ORDER BY used_at LIMIT ?""", (time.time(), max(1, min(20, int(limit))))).fetchall()]
        finally:
            conn.close()


class BackupChannelJoinGate:
    def __init__(self, *, required, chat_id, invite_url, admin_id,
                 bot_username, resume_start, is_blocked, is_maintenance,
                 store=None, new_users_only=False, auto_verify=False,
                 resume_from_event=None, poll_batch=20,
                 indian_masala_payload="indianmasala_demo",
                 personal_one_time_links=False, invite_ttl_seconds=900,
                 gate_scope="all", resume_action=None, demo_text_match=None, control=None):
        self.required = bool(required)
        self.control = control
        self.chat_id = int(chat_id or 0)
        self.invite_url = str(invite_url or "").strip()
        self.admin_id = int(admin_id or 0)
        self.bot_username = str(bot_username or "").strip().lstrip("@")
        self.resume_start = resume_start
        self.is_blocked = is_blocked
        self.is_maintenance = is_maintenance
        self.store = store
        self.new_users_only = bool(new_users_only)
        self.gate_scope = "demo" if str(gate_scope).strip().lower() == "demo" else "all"
        # Demo mode always requires an explicit I HAVE JOINED tap, regardless
        # of a stale BACKUP_CHANNEL_AUTO_VERIFY=1 Railway variable.
        self.auto_verify = bool(auto_verify) and self.gate_scope != "demo"
        self.resume_action = resume_action
        self.demo_text_match = demo_text_match
        self.resume_from_event = resume_from_event
        self.poll_batch = max(1, min(30, int(poll_batch)))
        self.indian_masala_payload = str(indian_masala_payload or "indianmasala_demo").strip().lower()
        self.allowed_payloads = _ALLOWED_PAYLOADS | {self.indian_masala_payload}
        self.personal_one_time_links = bool(personal_one_time_links)
        self.invite_ttl_seconds = max(120, min(86400, int(invite_ttl_seconds)))

    def enforced(self):
        # Read the shared runtime state on every decision; no restart needed.
        return self.required and (self.control is None or self.control.enabled)

    async def _paused_old_verify(self, update, context):
        """Keep an old Verify button useful while join requirements are OFF.

        Never mark the user as channel-verified without Telegram membership.
        The gate will enforce again when the administrator resumes it.
        """
        query = getattr(update, 'callback_query', None)
        if not query or str(getattr(query, 'data', '')) != _VERIFY_ACTION:
            return False
        await query.answer('Backup Join ची अट सध्या बंद आहे.')
        uid = int(update.effective_user.id)
        row = self.store.waiting(uid) if self.store else None
        payload = (row[1] if row else '') or next(iter(context.user_data.get(_PENDING_START_KEY, [])), '')
        if payload and payload in self.allowed_payloads:
            await self._resume(update, context, payload=payload)
        else:
            text = ('⏸️ Backup Channel Join ची अट सध्या बंद आहे.\n\n'
                    '🎁 तुमच्या आवडीच्या Marathi / BBC / Album Demo वर पुन्हा क्लिक करा.')
            try:
                await query.edit_message_text(text)
            except TelegramError:
                await context.bot.send_message(chat_id=uid, text=text)
        return True

    def _markup(self, join_url=None):
        rows = []
        url = join_url if self.personal_one_time_links else self.invite_url
        if _valid_telegram_invite(url):
            label = ("🔔 JOIN BACKUP CHANNEL" if self.gate_scope == "demo" else
                     ("🔐 ONE-TIME BACKUP JOIN LINK" if self.personal_one_time_links
                      else "🔔 JOIN BACKUP CHANNEL"))
            rows.append([InlineKeyboardButton(label, url=url)])
        # Manual verification is essential in Demo mode. Joining the channel
        # does not itself issue a demo or automatically reply to the user.
        verify_label = "✅ I HAVE JOINED BACKUP" if self.gate_scope == "demo" else "✅ VERIFY / तपासा"
        rows.append([InlineKeyboardButton(verify_label, callback_data=_VERIFY_ACTION)])
        return InlineKeyboardMarkup(rows)

    async def _personal_link(self, bot, uid):
        """Reuse a valid per-user short-lived link, or create one with the Bot API."""
        if not self.personal_one_time_links:
            return self.invite_url
        if self.chat_id >= 0 or not self.store:
            return None
        cached = self.store.current_personal_invite(uid)
        if cached:
            return cached
        expiry = int(time.time() + self.invite_ttl_seconds)
        try:
            invite = await bot.create_chat_invite_link(
                chat_id=self.chat_id,
                name=f"backup-new-{int(uid)}"[:32],
                expire_date=expiry,
                member_limit=1,
                creates_join_request=False,
            )
        except TelegramError as exc:
            LOG.warning("Backup personal invite creation failed: %s", type(exc).__name__)
            return None
        url = str(getattr(invite, "invite_link", "") or "")
        if not _valid_telegram_invite(url):
            LOG.warning("Backup personal invite API returned invalid link")
            return None
        try:
            self.store.remember_personal_invite(uid, url, expires_at=expiry)
        except Exception:
            # Never give out a newly created URL we failed to track.
            try:
                await bot.revoke_chat_invite_link(chat_id=self.chat_id, invite_link=url)
            except TelegramError:
                LOG.warning("Untracked backup invite revocation failed")
            raise
        return url

    async def _revoke_link(self, bot, url):
        if not (self.personal_one_time_links and self.store and url):
            return
        try:
            await bot.revoke_chat_invite_link(chat_id=self.chat_id, invite_link=url)
        except TelegramError as exc:
            # Retry during the next pending-user poll, until the link expires.
            LOG.warning("Backup personal invite revocation pending: %s", type(exc).__name__)
            return
        self.store.revoke_complete(url)

    async def _revoke_user_links(self, bot, uid):
        if not (self.personal_one_time_links and self.store):
            return
        for url in self.store.consume_user_invites(uid):
            await self._revoke_link(bot, url)

    def _prompt(self, *, error=False, config_error=False, indian_masala=False,
                invite_error=False):
        prefix = "🍛 <b>INDIAN MASALA</b>\n\n" if indian_masala else ""
        if config_error:
            msg = ("⚠️ <b>Backup Channel Verification उपलब्ध नाही.</b>\n\n"
                   "Admin ने Channel ID आणि Botची Admin permission तपासावी. "
                   "तुमची Premium validity कायम आहे; थोड्या वेळाने पुन्हा प्रयत्न करा.")
        elif invite_error:
            msg = ("⚠️ <b>वैयक्तिक Backup Join Link तयार झाली नाही.</b>\n\n"
                   "Botला Backup Channelमध्ये Admin आणि Invite Users permission द्यावी. "
                   "थोड्या वेळाने /start करून पुन्हा प्रयत्न करा.\n"
                   "आधीच Join केले असेल तर VERIFY दाबा.")
        elif error:
            msg = ("⚠️ <b>Membership तपासता आली नाही.</b>\n\n"
                   "थोड्या वेळाने पुन्हा प्रयत्न करा. Channelमध्ये Bot Admin असणे आवश्यक आहे.")
        elif self.gate_scope == "demo":
            msg = ("🎁 <b>DEMO मिळवण्यासाठी Backup Channel Join करा!</b>\n\n"
                   "🔔 <b>JOIN BACKUP CHANNEL</b> बटण दाबून Channelमध्ये Join व्हा.\n"
                   "✅ Channel Join झाल्यावर इथे परत या आणि \n"
                   "<b>I HAVE JOINED BACKUP</b> बटण दाबा.\n\n"
                   "🔐 Bot तुमची Membership <b>बटण दाबल्यावरच</b> तपासेल.\n"
                   "🎬 Verification यशस्वी झाल्यावर पात्रतेनुसार \n"
                   "<b>Marathi / BBC / Album Demo</b> लगेच मिळेल.\n"
                   "⏱ Demoचा वेळ संबंधित Demo Group Join झाल्यावर सुरू होतो.\n\n"
                   "❗Automatic Verification बंद आहे — स्वतः बटण दाबणे आवश्यक आहे.")
        else:
            msg = ("🔐 <b>नवीन सदस्यांसाठी Backup Channel Join आवश्यक</b>\n\n"
                   "🔔 खालील JOIN BACKUP CHANNEL बटण दाबा.\n"
                   "✅ Join केल्यानंतर बॉट शक्यतो <b>आपोआप Verify</b> करून सुरू होईल.\n"
                   "⏳ थोड्या वेळात सुरू न झाल्यास VERIFY दाबा.\n\n"
                   "🎁 Indian Masala / Free Demo / Premium या सर्वांसाठी नियम लागू आहे.")
            if self.personal_one_time_links:
                msg += (f"\n\n🔑 <b>वैयक्तिक Join Link:</b> प्रत्येकी एक वेगळी "
                        f"(एकावेळी 1 सदस्य), {self.invite_ttl_seconds // 60} मिनिटे वैध. "
                        "Join झाल्यावर लिंक रद्द केली जाईल.")
        return prefix + msg

    async def _membership(self, bot, uid):
        if self.chat_id >= 0:
            LOG.warning("Backup Join requires a negative numeric BACKUP_CHANNEL_ID")
            return None
        try:
            return _is_member_status(await bot.get_chat_member(chat_id=self.chat_id, user_id=int(uid)))
        except TelegramError as exc:
            LOG.warning("Backup membership check failed: %s", type(exc).__name__)
            return None

    async def _display(self, update, context, *, error=False, config_error=False, indian_masala=False):
        invite_url = None
        if not config_error:
            invite_url = await self._personal_link(context.bot, update.effective_user.id)
        txt = self._prompt(error=error, config_error=config_error, indian_masala=indian_masala,
                           invite_error=self.personal_one_time_links and not bool(invite_url))
        markup = self._markup(invite_url)
        query = getattr(update, "callback_query", None)
        if query:
            try:
                await query.edit_message_text(txt, parse_mode="HTML", reply_markup=markup,
                                              disable_web_page_preview=True)
                return
            except TelegramError:
                pass
        await context.bot.send_message(chat_id=update.effective_chat.id, text=txt, parse_mode="HTML",
                                       reply_markup=markup, disable_web_page_preview=True)

    async def _resume(self, update, context, *, payload=None):
        if payload is None:
            args = context.user_data.pop(_PENDING_START_KEY, [])
        else:
            args = [payload] if payload in self.allowed_payloads else []
            context.user_data.pop(_PENDING_START_KEY, None)
        # Explicitly finish the requested demo, rather than reopening /start
        # and accidentally displaying Home instead of BBC / Album / Marathi.
        if self.gate_scope == "demo" and args and self.resume_action:
            await self.resume_action(update, context, args[0])
            return
        old_args = getattr(context, "args", None)
        context.args = args
        try:
            await self.resume_start(update, context)
        finally:
            context.args = old_args

    def _demo_intent(self, update):
        query = getattr(update, "callback_query", None)
        if query:
            action = str(getattr(query, "data", "") or "")
            if action in {"demo_pick_marathi", "life_demo_bbc", "life_demo_album"}:
                return action
            return None
        message = getattr(update, "effective_message", None)
        text = str(getattr(message, "text", "") or "").strip()
        args = _command_start_args(message, self.allowed_payloads)
        if args is not None:
            return args[0] if args and args[0] in {"demo", self.indian_masala_payload} else None
        if text and text.split(maxsplit=1)[0].split("@", 1)[0].lower() == "/demo":
            return "demo_command"
        # Match exactly the existing free-text Demo router, if supplied.
        # Otherwise use a small standalone subset for offline/test contexts.
        if self.demo_text_match and self.demo_text_match(text):
            return "demo_command"
        if text.casefold() in {"demo", "free demo", "🎁 free demo", "डेमो", "🎁 डेमो"}:
            return "demo_command"
        return None

    async def handle(self, update, context):
        chat = getattr(update, "effective_chat", None)
        user = getattr(update, "effective_user", None)
        if not chat or str(getattr(chat, "type", "")) != "private" or not user:
            return
        uid = int(user.id)
        if not self.enforced():
            if (self.required and uid != self.admin_id and
                    not self.is_blocked(uid) and not self.is_maintenance() and
                    await self._paused_old_verify(update, context)):
                raise ApplicationHandlerStop
            return
        if uid == self.admin_id and self.admin_id:
            return
        if self.is_blocked(uid) or self.is_maintenance():
            return
        if self.new_users_only and self.store and self.store.legacy(uid):
            # Existing customers, including historical Indian Masala users,
            # bypass the backup gate forever. Their premium access is untouched.
            return

        query = getattr(update, "callback_query", None)
        verifying = bool(query and str(getattr(query, "data", "")) == _VERIFY_ACTION)
        args = None
        if self.gate_scope == "demo":
            if not verifying:
                intent = self._demo_intent(update)
                if intent is None:
                    # Home, language, purchases, other commands and admin actions
                    # must remain available before the user requests a Demo.
                    return
                args = [intent]
                context.user_data[_PENDING_START_KEY] = args
        elif not verifying:
            args = _command_start_args(getattr(update, "effective_message", None), self.allowed_payloads)
            if args is not None:
                context.user_data[_PENDING_START_KEY] = args
        if verifying:
            await query.answer()

        member = await self._membership(context.bot, uid)
        if member is True:
            # Joining via an already issued personal link does not itself make
            # it permanently one-use: revoke after a positive membership check.
            await self._revoke_user_links(context.bot, uid)
            # Demo scope requires an explicit button click even when the user
            # is already a member. Once manually verified, subsequent demos
            # can proceed while membership stays valid.
            if self.gate_scope == "demo" and not verifying:
                old = self.store.waiting(uid) if self.store else None
                if old and old[0] == "verified":
                    return
                if self.store:
                    self.store.set_waiting(uid, payload=args[0], user=user)
                await self._display(update, context,
                                    indian_masala=self.indian_masala_payload in (args or []))
                raise ApplicationHandlerStop
            # Full-join scope preserves the existing fast path for channel
            # members who open the bot before a personal invite is issued.
            if self.store and not self.store.waiting(uid):
                self.store.set_waiting(uid, payload=(args[0] if args else "") if args is not None else "", user=user)
            if verifying:
                payload = None
                if self.store:
                    row = self.store.waiting(uid)
                    if row and row[0] == "verified":
                        await query.answer("आधीच Verified आहे.")
                        return
                    if row and row[0] == "processing":
                        await query.answer("Verification सुरू आहे.")
                        return
                    if row:
                        claimed = self.store.claim_waiting(uid)
                        if claimed:
                            payload = claimed[0]
                try:
                    await query.edit_message_text("✅ Backup Channel Verified! बॉट सुरू होत आहे…")
                except TelegramError:
                    pass
                try:
                    await self._resume(update, context, payload=payload)
                except Exception:
                    if self.store and payload is not None:
                        self.store.release(uid, error=True)
                    raise
                if self.store:
                    self.store.mark_verified(uid)
                raise ApplicationHandlerStop
            if self.store:
                self.store.mark_verified(uid)
            if args is not None:
                context.user_data.pop(_PENDING_START_KEY, None)
            return

        payload = (args[0] if args else "") if args is not None else None
        if self.store:
            self.store.set_waiting(uid, payload=payload, user=user)
        pending = context.user_data.get(_PENDING_START_KEY, [])
        if self.store:
            row = self.store.waiting(uid)
            if row:
                pending = [row[1]] if row[1] else []
        await self._display(update, context, error=member is None and self.chat_id < 0,
                            config_error=self.chat_id >= 0,
                            indian_masala=self.indian_masala_payload in pending)
        raise ApplicationHandlerStop

    async def _auto_resolve(self, uid, context, *, join_user=None, already_member=False):
        """Finish only WAITING new-user conversations. Never DM all channel members."""
        if not (self.enforced() and self.auto_verify and self.store and self.resume_from_event):
            return False
        if self.new_users_only and self.store.legacy(uid):
            return False
        if self.is_blocked(uid) or self.is_maintenance():
            return False
        row = self.store.claim_waiting(uid)
        if not row:
            return False
        payload, first, last, name = row
        try:
            # A join-request itself is NOT confirmed membership; check again
            # even when the event claims the member was added.
            membership = await self._membership(context.bot, uid)
            if membership is not True:
                self.store.release(uid, error=membership is None)
                return False
            await self._revoke_user_links(context.bot, uid)
            user = join_user or SimpleNamespace(id=int(uid), first_name=first or "", last_name=last or "",
                                                 username=name or "", is_bot=False)
            await self.resume_from_event(user, payload, context)
            self.store.mark_verified(uid)
            LOG.info("New user %s automatically verified by backup channel membership", uid)
            return True
        except TelegramError as exc:
            LOG.warning("Auto verification message not delivered to %s: %s", uid, type(exc).__name__)
            self.store.release(uid, error=True)
            return False
        except Exception:
            self.store.release(uid, error=True)
            LOG.exception("Auto verification resume failed for user %s", uid)
            return False

    async def on_member_update(self, update, context):
        if not self.required:
            return
        # Manual mode still consumes/revokes bot-issued one-use invite links and
        # tracks joins, but NEVER finishes the demo or sends a private DM.
        cm = getattr(update, "chat_member", None)
        if not cm or getattr(getattr(cm, "chat", None), "id", 0) != self.chat_id:
            return
        new_member = getattr(cm, "new_chat_member", None)
        old_member = getattr(cm, "old_chat_member", None)
        old_present = _is_member_status(old_member)
        new_present = _is_member_status(new_member)
        if old_present is new_present or new_present is None:
            return
        user = getattr(new_member, "user", None)
        if not user or getattr(user, "is_bot", False):
            return
        # Telegram tells us which user joined, even if a one-time invite was
        # used. Record ID/time without saving any secret invite-link token.
        if self.store:
            invite = getattr(cm, "invite_link", None)
            invite_name = getattr(invite, "name", "") if invite else ""
            self.store.record_channel_member(int(user.id), joined=new_present, invite_name=invite_name)
        if new_present:
            if self.personal_one_time_links and self.store:
                # Do not revoke the public backup link or links of other admins.
                link = str(getattr(getattr(cm, "invite_link", None), "invite_link", "") or "")
                if link and self.store.consume_invite_used_to_join(link, int(user.id)):
                    await self._revoke_link(context.bot, link)
            await self._auto_resolve(int(user.id), context, join_user=user, already_member=True)

    async def poll_pending(self, context):
        """Bounded fallback for missed chat_member events (also 1-use invites)."""
        if not (self.enforced() and self.auto_verify and self.store and self.chat_id < 0):
            return
        for uid in self.store.candidates(limit=self.poll_batch):
            if self.new_users_only and self.store.legacy(uid):
                self.store.mark_verified(uid)
                continue
            member = await self._membership(context.bot, uid)
            if member is True:
                await self._auto_resolve(uid, context, already_member=True)
            else:
                self.store.postpone(uid, error=member is None)
        if self.personal_one_time_links:
            # A join event can be lost or a transient Telegram error can prevent
            # immediate revocation. Keep retrying only links we created/consumed.
            for url in self.store.revoke_retry_candidates(limit=10):
                await self._revoke_link(context.bot, url)
