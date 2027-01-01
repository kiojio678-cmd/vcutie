"""Indian Masala: 101+ full days group join gate + explicit manual group grants.

Additive module. Does not change subscriptions, payments, Turso routing,
Demo Bot media or the existing private support bridge.

Manual commands: /groupaccess USER_ID CHAT_ID 30d|permanent
                 /groupgrants USER_ID
                 /grouprevoke USER_ID CHAT_ID
                 /validity100 [USER_ID]

Only configured special groups use the 101-day automatic rule. Other paid
chat join requests keep the Main Bot's existing native behavior, unless
there is an ACTIVE, explicitly granted manual access for that exact chat.
"""
from __future__ import annotations

import logging
import math
import os
from datetime import datetime, timedelta, timezone
from typing import Callable

from telegram import Update
from telegram.error import TelegramError
from telegram.ext import (
    Application, ApplicationHandlerStop, ChatJoinRequestHandler, CommandHandler,
    ContextTypes, filters,
)

LOG = logging.getLogger(__name__)
_ADMIN_IDS_ENV = 'SPECIAL_GROUP_ACCESS_ADMIN_IDS'
_TABLE = 'special_group_manual_grants'


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse_date(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        result = datetime.fromisoformat(str(raw).replace('Z', '+00:00'))
        return result.replace(tzinfo=timezone.utc) if result.tzinfo is None else result.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def special_group_ids() -> set[int]:
    """0 is deliberately a disabled placeholder, never an eligible chat."""
    vals = set()
    for key in ('VALIDITY_100_GROUP_1_ID', 'VALIDITY_100_GROUP_2_ID'):
        raw = os.getenv(key, '0').strip() or '0'
        try:
            value = int(raw)
        except ValueError:
            LOG.error('Invalid %s; 100-day gate will not use this group', key)
            continue
        if value <= -1000000000000:
            vals.add(value)
        elif value:
            LOG.error('%s must be a negative -100... Telegram supergroup ID', key)
    return vals


def admin_ids(main_admin_id: int) -> set[int]:
    # Always include the Main Bot owner; additional admins must be configured.
    raw = os.getenv(_ADMIN_IDS_ENV, '').strip()
    ids = {int(main_admin_id)} if int(main_admin_id or 0) > 0 else set()
    for item in raw.split(','):
        item = item.strip()
        if item.isdecimal() and int(item) > 0:
            ids.add(int(item))
    return ids


def upgrade_schema(db_provider: Callable) -> None:
    """Call BEFORE DATABASE.rescan_mirror_tables() and before polling."""
    conn = db_provider()
    try:
        conn.execute(f'''CREATE TABLE IF NOT EXISTS {_TABLE} (
            user_id INTEGER NOT NULL,
            chat_id INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT,
            created_by INTEGER NOT NULL,
            active INTEGER NOT NULL DEFAULT 1,
            PRIMARY KEY(user_id, chat_id)
        )''')
        conn.execute(f'CREATE INDEX IF NOT EXISTS idx_special_grant_expire ON {_TABLE}(active,expires_at)')
        conn.commit()
    finally:
        conn.close()


def remaining_days(db_provider: Callable, user_id: int, now: datetime | None = None) -> int:
    """FULL paid days left. Exactly 100d 23h does NOT meet 101+ rule."""
    now = now or utcnow()
    conn = db_provider()
    try:
        rows = conn.execute(
            "SELECT end_at FROM subscriptions WHERE user_id=? AND status='active' ORDER BY end_at DESC LIMIT 10",
            (int(user_id),)
        ).fetchall()
    finally:
        conn.close()
    future = [_parse_date(row[0]) for row in rows]
    expiry = max((value for value in future if value and value > now), default=None)
    if expiry is None:
        return 0
    return max(0, math.floor((expiry - now).total_seconds() / 86400))


def active_manual_grant(db_provider: Callable, user_id: int, chat_id: int,
                        now: datetime | None = None) -> bool:
    now = now or utcnow()
    conn = db_provider()
    try:
        row = conn.execute(
            f'SELECT active,expires_at FROM {_TABLE} WHERE user_id=? AND chat_id=?',
            (int(user_id), int(chat_id)),
        ).fetchone()
    finally:
        conn.close()
    if not row or not int(row[0]):
        return False
    expires = _parse_date(row[1])
    return row[1] is None or bool(expires and expires > now)


def eligible(db_provider: Callable, user_id: int, chat_id: int,
             now: datetime | None = None) -> tuple[bool, str, int]:
    now = now or utcnow()
    if active_manual_grant(db_provider, user_id, chat_id, now):
        return True, 'manual', remaining_days(db_provider, user_id, now)
    days = remaining_days(db_provider, user_id, now)
    if int(chat_id) in special_group_ids():
        return days >= 101, ('validity_101+' if days >= 101 else 'under_101'), days
    return False, 'not_special_or_granted', days


def _write_grant(db_provider: Callable, user_id: int, chat_id: int,
                 admin_id: int, expires_at: datetime | None) -> None:
    conn = db_provider()
    try:
        conn.execute(f'''INSERT INTO {_TABLE}
             (user_id,chat_id,created_at,expires_at,created_by,active)
             VALUES(?,?,?,?,?,1)
             ON CONFLICT(user_id,chat_id) DO UPDATE SET
                created_at=excluded.created_at, expires_at=excluded.expires_at,
                created_by=excluded.created_by, active=1''',
            (user_id,chat_id,utcnow().isoformat(),
             expires_at.isoformat() if expires_at else None,admin_id))
        conn.commit()
    finally:
        conn.close()


def _revoke_grant(db_provider: Callable, user_id: int, chat_id: int) -> bool:
    conn = db_provider()
    try:
        cursor = conn.execute(
            f'UPDATE {_TABLE} SET active=0 WHERE user_id=? AND chat_id=? AND active=1',
            (user_id,chat_id),
        )
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def _get_grants(db_provider: Callable, user_id: int) -> list[tuple]:
    conn = db_provider()
    try:
        return conn.execute(
            f'SELECT chat_id,created_at,expires_at,active FROM {_TABLE} WHERE user_id=? ORDER BY chat_id',
            (user_id,)
        ).fetchall()
    finally:
        conn.close()


def _paid_chat_entitled(db_provider: Callable, user_id: int, chat_id: int) -> bool:
    """Never kick a user with a valid NATIVE paid entitlement."""
    conn = db_provider()
    try:
        row = conn.execute(
            'SELECT plan_scope FROM access_chats WHERE chat_id=? AND is_active=1',
            (chat_id,),
        ).fetchone()
        if not row:
            return False
        scope = int(row[0])
        now = utcnow().isoformat()
        rows = conn.execute(
            "SELECT plan_amount FROM subscriptions WHERE user_id=? AND status='active' AND end_at>?",
            (user_id, now),
        ).fetchall()
        plans = {int(r[0]) for r in rows}
        return (scope == 150 and bool(plans.intersection({150,300,649,659}))) or (
            scope == 300 and bool(plans.intersection({300,649,659})))
    finally:
        conn.close()


def install_special_group_access(application: Application, *, db_provider: Callable,
                                 main_admin_id: int) -> bool:
    """Register before polling, preserving v19 support and v16 video post.

    If an even newer access implementation already registers /groupaccess,
    avoid clobbering it: callers must merge that version explicitly.
    """
    if application.bot_data.get('special_100day_access_installed'):
        return True
    for handlers in application.handlers.values():
        for handler in handlers:
            if isinstance(handler, CommandHandler) and 'groupaccess' in getattr(handler, 'commands', frozenset()):
                LOG.warning('Existing newer /groupaccess detected; preserving it, not installing v20 duplicate')
                return False
    ids = admin_ids(main_admin_id)

    def _admin(update: Update) -> bool:
        return bool(update.effective_user and update.effective_user.id in ids
                    and update.effective_chat and update.effective_chat.type == 'private')

    async def _validity(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not _admin(update):
            return
        groups = sorted(special_group_ids())
        if not context.args:
            text = ('🛡️ 101+ DAYS SPECIAL GROUPS\n'
                    + '\n'.join(str(v) for v in groups)
                    + ('\n⚠️ Configure VALIDITY_100_GROUP_1_ID and _2_ID' if len(groups) != 2 else '\n✅ Both configured')
                    + '\n\n/groupaccess USER_ID CHAT_ID 30d|permanent'
                    + '\n/groupgrants USER_ID\n/grouprevoke USER_ID CHAT_ID')
        else:
            try:
                uid = int(context.args[0]); assert uid > 0
                days = remaining_days(db_provider, uid)
                text = f'👤 {uid}\n💎 पूर्ण शिल्लक दिवस: {days}\n101+ rule: {"✅ Eligible" if days >= 101 else "❌ Not eligible"}'
            except (ValueError, AssertionError):
                text = 'Use /validity100 USER_ID'
        await update.effective_message.reply_text(text)
        raise ApplicationHandlerStop

    async def _grants(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not _admin(update):
            return
        if len(context.args) != 1 or not context.args[0].isdecimal():
            await update.effective_message.reply_text('Use /groupgrants USER_ID')
            raise ApplicationHandlerStop
        uid = int(context.args[0])
        rows = _get_grants(db_provider, uid)
        now = utcnow()
        lines = [f'👤 {uid} — Manual Group Access']
        for chat_id, created_at, expires_at, active in rows:
            exp = _parse_date(expires_at)
            live = bool(active and (expires_at is None or (exp and exp > now)))
            lines.append(f'{chat_id} • {"ACTIVE" if live else "EXPIRED / REVOKED"} • {expires_at or "Permanent"}')
        await update.effective_message.reply_text('\n'.join(lines)[:4000] if rows else f'{uid}: No manual grants.')
        raise ApplicationHandlerStop

    async def _grant(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not _admin(update):
            return
        if len(context.args) != 3:
            await update.effective_message.reply_text(
                '🛡️ Manual Group Access\n/groupaccess USER_ID CHAT_ID 30d\n'
                '/groupaccess USER_ID CHAT_ID permanent\n'
                '101+ Auto Rule फक्त दोन configured special Groups साठी आहे.')
            raise ApplicationHandlerStop
        try:
            uid, cid = int(context.args[0]), int(context.args[1])
            mode = context.args[2].lower().strip()
            if uid <= 0 or cid >= -1000000000000 or mode not in {'30d','30','monthly','permanent','forever'}:
                raise ValueError
        except ValueError:
            await update.effective_message.reply_text('❌ Use /groupaccess USER_ID -100CHAT_ID 30d|permanent')
            raise ApplicationHandlerStop
        try:
            bot_member = await context.bot.get_chat_member(chat_id=cid,user_id=context.bot.id)
            if bot_member.status not in {'administrator','creator','owner'} or (
                    bot_member.status == 'administrator' and not getattr(bot_member,'can_invite_users',False)):
                await update.effective_message.reply_text('❌ Main Bot needs Admin + Invite Users permission in this group.')
                raise ApplicationHandlerStop
        except TelegramError as exc:
            await update.effective_message.reply_text(f'❌ Group permission check failed: {type(exc).__name__}')
            raise ApplicationHandlerStop
        exp = utcnow() + timedelta(days=30) if mode in {'30d','30','monthly'} else None
        _write_grant(db_provider, uid, cid, update.effective_user.id, exp)
        status = '⏳ Request pending'
        try:
            await context.bot.approve_chat_join_request(chat_id=cid,user_id=uid)
            status = '✅ Pending join request approved'
        except TelegramError:
            # No pending request is normal. Create a request-only invite link;
            # even if shared, only an eligible user can pass the join gate.
            try:
                invite = await context.bot.create_chat_invite_link(
                    chat_id=cid, creates_join_request=True,
                    expire_date=utcnow() + timedelta(days=1),
                    name='Manual group access')
                status = '🔗 Join request link: ' + invite.invite_link
                try:
                    await context.bot.send_message(uid, 'तुमच्या Group access साठी Join Request पाठवा:\n' + invite.invite_link)
                    status += '\n✅ Link sent privately to user'
                except TelegramError:
                    status += '\n⚠️ User has not started Main Bot; share link with user manually'
            except TelegramError as exc:
                status = '⚠️ Grant saved; user must send a Join Request. ' + type(exc).__name__
        await update.effective_message.reply_text(
            f'✅ Grant saved • User {uid} • Group {cid}\n'
            f'Validity: {"30 days" if exp else "Permanent"}\n{status}'
        )
        raise ApplicationHandlerStop

    async def _revoke(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not _admin(update):
            return
        try:
            if len(context.args)!=2:raise ValueError
            uid,cid=map(int,context.args)
            if uid<=0 or cid>=0:raise ValueError
        except ValueError:
            await update.effective_message.reply_text('Use /grouprevoke USER_ID CHAT_ID')
            raise ApplicationHandlerStop
        changed = _revoke_grant(db_provider,uid,cid)
        note = ''
        if changed and not (cid in special_group_ids() and remaining_days(db_provider,uid)>=101) and not _paid_chat_entitled(db_provider,uid,cid):
            try:
                await context.bot.ban_chat_member(chat_id=cid,user_id=uid)
                await context.bot.unban_chat_member(chat_id=cid,user_id=uid,only_if_banned=True)
                note = '\nMember removed if present; new join requires permission.'
            except TelegramError as exc:
                note = '\n⚠️ Could not remove member: '+type(exc).__name__
        await update.effective_message.reply_text(('✅ Revoked' if changed else 'No active grant') + note)
        raise ApplicationHandlerStop

    async def _join_gate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        req = update.chat_join_request
        if not req:
            return
        cid, uid = int(req.chat.id), int(req.from_user.id)
        special = cid in special_group_ids()
        # For other groups, leave current paid-group workflow unchanged if no manual grant.
        manual = active_manual_grant(db_provider,uid,cid)
        if not special and not manual:
            return
        allowed, reason, days = eligible(db_provider,uid,cid)
        if not allowed:
            LOG.info('Special group pending: chat=%s days=%s reason=%s',cid,days,reason)
            raise ApplicationHandlerStop  # do not fall through to ordinary paid auto-approve
        try:
            await context.bot.approve_chat_join_request(chat_id=cid,user_id=uid)
            LOG.info('Special access approved chat=%s uid=%s reason=%s',cid,uid,reason)
        except TelegramError as exc:
            LOG.warning('Special access approval failed chat=%s uid=%s error=%s',cid,uid,type(exc).__name__)
        raise ApplicationHandlerStop

    async def _expire_job(context: ContextTypes.DEFAULT_TYPE) -> None:
        now = utcnow()
        conn = db_provider()
        try:
            rows = conn.execute(
                f'SELECT user_id,chat_id FROM {_TABLE} WHERE active=1 AND expires_at IS NOT NULL AND expires_at<=? LIMIT 200',
                (now.isoformat(),)
            ).fetchall()
            if rows:
                conn.executemany(f'UPDATE {_TABLE} SET active=0 WHERE user_id=? AND chat_id=?', rows)
                conn.commit()
        finally:
            conn.close()
        # A monthly grant expires automatically. Never kick a member with an
        # independent paid subscription or 101+ eligibility in a special group.
        for uid,cid in rows[:200]:
            if (cid in special_group_ids() and remaining_days(db_provider,uid,now)>=101) or _paid_chat_entitled(db_provider,uid,cid):
                continue
            try:
                await context.bot.ban_chat_member(chat_id=cid,user_id=uid)
                await context.bot.unban_chat_member(chat_id=cid,user_id=uid,only_if_banned=True)
            except TelegramError as exc:
                LOG.warning('Expiry removal failed chat=%s uid=%s: %s',cid,uid,type(exc).__name__)

    group = -85  # before v19 support and before native paid join request handler
    application.add_handler(ChatJoinRequestHandler(_join_gate),group=group)
    application.add_handler(CommandHandler('validity100',_validity,filters=filters.ChatType.PRIVATE),group=group)
    application.add_handler(CommandHandler('groupaccess',_grant,filters=filters.ChatType.PRIVATE),group=group)
    application.add_handler(CommandHandler('groupgrants',_grants,filters=filters.ChatType.PRIVATE),group=group)
    application.add_handler(CommandHandler('grouprevoke',_revoke,filters=filters.ChatType.PRIVATE),group=group)
    if application.job_queue:
        application.job_queue.run_repeating(_expire_job,interval=3600,first=90,name='manual_special_access_expire',
                                           job_kwargs={'max_instances':1,'coalesce':True})
    application.bot_data['special_100day_access_installed']=True
    LOG.warning('Manual special access v20 registered. 101-day groups=%s; admins=%s',sorted(special_group_ids()),len(ids))
    return True
