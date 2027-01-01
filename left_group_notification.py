"""V35: one-time, explicitly opted-in group migration notice on voluntary leave.
No historical scans, no unsolicited personal-account messages, no automatic resend after an
ambiguous delivery, no changes to access, payments or existing manual DMs.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import sqlite3
import time
from contextlib import closing
from collections import Counter
from left_personal_sender import PersonalSender, PersonalNoticeSkipped
from datetime import datetime, timedelta, timezone

LOG = logging.getLogger(__name__)
COMMANDS = ('groupupdates', 'groupupdates_on', 'groupupdates_off', 'leftgroupstatus', 'leftgroupcheck')
TEXT = ('हमारे नए ग्रुप से जुड़ने के लिए नीचे दिए गए बटन पर क्लिक करें।\n\n'
        'आपने ग्रुप अपडेट स्वीकार किए हैं। आगे की सूचनाएँ बंद करने के लिए /groupupdates_off भेजें।')
ID_PATTERN = re.compile(r'-100[0-9]{5,16}\Z')
LINK_PATTERN = re.compile(r'https://t\.me/(?:\+[A-Za-z0-9_-]+|joinchat/[A-Za-z0-9_-]+|[A-Za-z][A-Za-z0-9_]{3,31})\Z')


def error_code(exc):
    """Allowlisted diagnostics: never display SQL, credentials or user data."""
    kind = type(exc).__name__
    if kind == 'ValidityPending':
        return 'DB_VALIDITY_PENDING'
    if isinstance(exc, sqlite3.Error):
        message = str(exc).lower()
        if 'no such table' in message:
            return 'DB_TABLE_MISSING'
        if 'no such column' in message or 'has no column named' in message:
            return 'DB_COLUMN_MISSING'
        if 'locked' in message or 'busy' in message:
            return 'DB_BUSY'
        if 'not authorized' in message or 'authorization denied' in message:
            return 'DB_AUTHORIZATION'
        if 'readonly' in message or 'read-only' in message:
            return 'DB_READ_ONLY'
        if isinstance(exc, sqlite3.IntegrityError):
            return 'DB_CONSTRAINT'
        return 'DB_SQLITE_ERROR'
    if kind in ('NetworkError', 'TimedOut', 'RetryAfter', 'Forbidden', 'BadRequest'):
        return 'TELEGRAM_' + kind.upper()
    return 'INTERNAL_ERROR'


def stamp():
    return datetime.now(timezone.utc).isoformat()


def status(member):
    s = getattr(member, 'status', '')
    return str(getattr(s, 'value', s)).lower()


def joined(member):
    s = status(member)
    return s in ('member', 'administrator', 'creator', 'owner') or (
        s == 'restricted' and bool(getattr(member, 'is_member', False)))


class LeftGroupNotification:
    def __init__(self, connect, admin_id, environ=None):
        env = os.environ if environ is None else environ
        self.connect = connect
        self.sender = env.get('LEFT_MEMBER_DM_SENDER', 'bot').strip().lower()
        self.personal = PersonalSender(env)
        self.admin_id = int(admin_id or 0)
        self.requested = env.get('LEFT_MEMBER_AUTO_DM_ENABLED', '0').strip().lower() in ('1','true','yes','on')
        raw = env.get('LEFT_MEMBER_OLD_GROUP_IDS', '').strip()
        parts = [x for x in re.split(r'[,\s]+', raw) if x]
        self.groups = frozenset(int(x) for x in parts if ID_PATTERN.fullmatch(x))
        main_id = env.get('LEFT_MEMBER_NEW_MAIN_GROUP_ID', '').strip()
        sub_id = env.get('LEFT_MEMBER_NEW_SUB_GROUP_ID', '').strip()
        self.main_link = env.get('LEFT_MEMBER_NEW_MAIN_GROUP_LINK', '').strip()
        self.sub_link = env.get('LEFT_MEMBER_NEW_SUB_GROUP_LINK', '').strip()
        self.config_ok = bool(parts and all(ID_PATTERN.fullmatch(x) for x in parts)
                              and ID_PATTERN.fullmatch(main_id) and ID_PATTERN.fullmatch(sub_id)
                              and main_id != sub_id and int(main_id) not in self.groups
                              and int(sub_id) not in self.groups
                              and LINK_PATTERN.fullmatch(self.main_link)
                              and LINK_PATTERN.fullmatch(self.sub_link)
                              and self.main_link != self.sub_link)
        self.config_ok = self.config_ok and (self.sender=='bot' or (self.sender=='personal' and self.personal.ready))
        self.initialized = False
        self.last_issue = ''
        self.pause_until = 0.0
        self._installed = set()
        self._send_lock = asyncio.Lock()
        self.event_counts = Counter()
        self.chat_counts = Counter()
        self.service_counts = Counter()
        self.raw_counts = Counter()
        self.last_event_issue = ''

    @property
    def enabled(self):
        return self.requested and self.config_ok and self.initialized

    def initialize(self):
        with closing(self.connect()) as c:
            try:
                c.execute('''CREATE TABLE IF NOT EXISTS left_group_notice_preferences (
                    user_id INTEGER PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL)''')
                c.execute('''CREATE TABLE IF NOT EXISTS left_group_notice_events (
                    chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
                    left_at TEXT NOT NULL, PRIMARY KEY(chat_id,user_id))''')
                c.execute('''CREATE TABLE IF NOT EXISTS left_group_notice_delivery (
                    user_id INTEGER PRIMARY KEY, source_chat_id INTEGER NOT NULL,
                    claimed_at TEXT NOT NULL, outcome TEXT NOT NULL,
                    finished_at TEXT, error_kind TEXT)''')
                c.commit()
                c.execute('SELECT user_id,enabled,updated_at FROM left_group_notice_preferences LIMIT 0')
                c.execute('SELECT chat_id,user_id,left_at FROM left_group_notice_events LIMIT 0')
                c.execute('SELECT user_id,source_chat_id,claimed_at,outcome,finished_at,error_kind FROM left_group_notice_delivery LIMIT 0')
            except Exception:
                c.rollback()
                raise
        self.initialized = True

    def try_initialize(self):
        try:
            self.initialize()
            LOG.info('V35 group update notices: %s; source groups=%d',
                     'ON' if self.enabled else 'OFF', len(self.groups))
        except Exception as exc:
            self.initialized = False
            self.last_issue = 'initialize: ' + error_code(exc)
            LOG.warning('V35.1 group notice DB unavailable: %s (%s)', self.last_issue, type(exc).__name__)
        if self.requested and not self.config_ok:
            LOG.warning('V35 group update config invalid; automated notices disabled')
        return self.initialized

    @staticmethod
    def _reachable(c, uid):
        # A source group event is NOT permission to send a private message.
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'users' not in tables:
            return False
        sql = 'SELECT 1 FROM users u WHERE u.user_id=? AND u.can_receive=1'
        if 'blocked_users' in tables:
            sql += ' AND NOT EXISTS(SELECT 1 FROM blocked_users b WHERE b.user_id=u.user_id)'
        return bool(c.execute(sql, (uid,)).fetchone())

    def _eligible(self, c, uid, left_at):
        return self._reachable(c, uid) and bool(c.execute('''SELECT 1 FROM left_group_notice_preferences
            WHERE user_id=? AND enabled=1 AND updated_at<=?''', (uid,left_at)).fetchone())

    def preference(self, uid, enabled=None):
        with closing(self.connect()) as c:
            try:
                if enabled is not None:
                    c.execute('BEGIN IMMEDIATE')
                    # Off is allowed even if the account is no longer reachable.
                    if enabled and not self._reachable(c, uid):
                        c.rollback()
                        return 'Start the bot with /start before enabling group updates.'
                    c.execute('''INSERT INTO left_group_notice_preferences(user_id,enabled,updated_at)
                        VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET
                        enabled=excluded.enabled,updated_at=excluded.updated_at''',
                        (uid,int(enabled),stamp()))
                    c.commit()
                row = c.execute('SELECT enabled FROM left_group_notice_preferences WHERE user_id=?',(uid,)).fetchone()
                return ('ON' if row and row[0] else 'OFF')
            except Exception:
                c.rollback()
                raise

    def observe(self, cid, uid, left_at):
        """Record a new voluntary leave once; never backfill or queue DMs."""
        with closing(self.connect()) as c:
            try:
                cur = c.execute('''INSERT INTO left_group_notice_events(chat_id,user_id,left_at)
                    VALUES(?,?,?) ON CONFLICT(chat_id,user_id) DO UPDATE SET left_at=excluded.left_at
                    WHERE excluded.left_at>left_group_notice_events.left_at''',(cid,uid,left_at))
                changed = cur.rowcount == 1
                c.commit()
                return changed
            except Exception:
                c.rollback()
                raise

    def claim(self, cid, uid, left_at):
        """Atomically reserve one lifetime attempt across all source groups."""
        with closing(self.connect()) as c:
            try:
                c.execute('BEGIN IMMEDIATE')
                if not self._eligible(c,uid,left_at):
                    c.rollback()
                    return False
                cur = c.execute('''INSERT INTO left_group_notice_delivery(user_id,source_chat_id,claimed_at,outcome)
                    VALUES(?,?,?,'claimed') ON CONFLICT(user_id) DO NOTHING''',(uid,cid,stamp()))
                claimed = cur.rowcount == 1
                c.commit()
                return claimed
            except Exception:
                c.rollback()
                raise

    def still_eligible(self, uid, left_at):
        with closing(self.connect()) as c:
            return self._eligible(c,uid,left_at)

    def finish(self, uid, outcome, error_kind=None):
        with closing(self.connect()) as c:
            try:
                c.execute('''UPDATE left_group_notice_delivery SET outcome=?,finished_at=?,error_kind=?
                    WHERE user_id=? AND outcome='claimed' ''',(outcome,stamp(),error_kind,uid))
                c.commit()
            except Exception:
                c.rollback()
                raise

    def report(self):
        with closing(self.connect()) as c:
            consent = c.execute('SELECT COUNT(*) FROM left_group_notice_preferences WHERE enabled=1').fetchone()[0]
            outcomes = dict(c.execute('SELECT outcome,COUNT(*) FROM left_group_notice_delivery GROUP BY outcome').fetchall())
            sources = dict(c.execute('SELECT chat_id,COUNT(*) FROM left_group_notice_events GROUP BY chat_id').fetchall())
        lines = ['V36 - GROUP UPDATE NOTICES', 'Auto DM: '+('ON' if self.enabled else 'OFF'),
                 'Config: '+('valid' if self.config_ok else 'missing/invalid ENV'),
                 'Sender: '+self.sender, 'Personal sender configured: '+('YES' if self.personal.ready else 'NO'),
                 'Personal sender paused: '+('YES' if self.personal.paused else 'NO'),
                 f'Opted-in users: {consent}', 'Observed unique leavers by configured group:']
        lines.extend(f'{cid}: {sources.get(cid,0)}' for cid in sorted(self.groups))
        lines.extend([f'Sent: {outcomes.get("sent",0)}', f'Failed: {outcomes.get("failed",0)}',
                      f'Uncertain / interrupted: {outcomes.get("uncertain",0)+outcomes.get("claimed",0)}',
                      f'Skipped after claim: {outcomes.get("skipped",0)}',
                      'Rate-limit pause: '+('personal sending stopped; review account' if self.personal.paused else str(max(0,int(self.pause_until-time.monotonic())))+' sec'),
                      'No historical backfill or automatic resend.'])
        if self.last_issue:
            lines.append('Last settings issue: ' + self.last_issue)
        lines.extend(['', *self.event_summary()])
        return '\n'.join(lines)

    def event_summary(self):
        lines = ['Event diagnostics (since restart):',
                 f'Raw chat_member updates: {self.raw_counts["chat_member"]}',
                 f'Raw left service messages: {self.raw_counts["left_service"]}',
                 f'Chat member updates received: {self.event_counts["received"]}',
                 f'Left service messages handled: {self.event_counts["service_received"]}',
                 f'Configured group updates: {self.event_counts["configured"]}',
                 f'Other group updates: {self.event_counts["other_group"]}',
                 f'Voluntary leaves matched: {self.event_counts["matched"]}',
                 f'Event rows recorded/updated: {self.event_counts["recorded"]}']
        for key in ('disabled', 'bot_or_invalid_user', 'actor_mismatch', 'not_voluntary_leave',
                    'invalid_event_time', 'stale_event', 'db_or_processing_error',
                    'service_unverified', 'service_other_group', 'personal_skipped', 'not_eligible_or_already_claimed'):
            if self.event_counts[key]:
                lines.append(f'{key}: {self.event_counts[key]}')
        if self.last_event_issue:
            lines.append('Last event issue: '+self.last_event_issue)
        return lines

    async def check_groups(self, bot):
        """Read-only live check of the bot itself; never messages any group or user."""
        lines=['V36 - SOURCE GROUP CHECK', 'Read-only Telegram API check.']
        try:
            own = await asyncio.wait_for(bot.get_me(), timeout=8)
            lines.append(f'Bot: @{own.username or "(no username)"}')
        except Exception as exc:
            lines.append('Bot identity unavailable: '+error_code(exc))
            return '\n'.join(lines)
        for cid in sorted(self.groups):
            try:
                cm=await asyncio.wait_for(bot.get_chat_member(chat_id=cid,user_id=own.id),timeout=8)
                st=status(cm)
                role='ADMIN OK' if st in ('administrator','creator','owner') else 'NOT ADMIN ('+st+')'
            except Exception as exc:
                role='CHECK FAILED ('+error_code(exc)+')'
                # Extra read-only lookup separates an inaccessible chat from a member check failure.
                try:
                    chat=await asyncio.wait_for(bot.get_chat(cid),timeout=5)
                    kind=str(getattr(getattr(chat,'type','unknown'),'value',getattr(chat,'type','unknown')))
                    role+='; chat accessible ('+kind+')'
                except Exception as lookup:
                    role+='; chat lookup '+error_code(lookup)
            lines.append(f'{cid}: {role}; received={self.chat_counts[cid]}; service={self.service_counts[cid]}')
        lines.extend(['', *self.event_summary()])
        return '\n'.join(lines)

    def keyboard(self):
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup
        return InlineKeyboardMarkup([
            [InlineKeyboardButton('JOIN NEW SUB GROUP', url=self.sub_link)],
            [InlineKeyboardButton('JOIN MAIN GROUP', url=self.main_link)],
        ])

    async def raw_observer(self, update, context):
        # Read-only observer before normal routing. No database, content logs or sends.
        if getattr(update,'chat_member',None):
            self.raw_counts['chat_member'] += 1
        msg=getattr(update,'message',None)
        if msg and getattr(msg,'left_chat_member',None):
            self.raw_counts['left_service'] += 1

    async def route_event(self, update, context):
        # Independent group after database scope middleware; other handlers continue.
        if getattr(update,'chat_member',None):
            await self.event(update,context)
        elif getattr(getattr(update,'message',None),'left_chat_member',None):
            await self.service_event(update,context)

    async def service_event(self, update, context):
        msg=getattr(update,'message',None)
        user=getattr(msg,'left_chat_member',None)
        if not user:
            return
        self.event_counts['service_received'] += 1
        chat=getattr(msg,'chat',None)
        cid=getattr(chat,'id',None)
        if cid not in self.groups:
            self.event_counts['service_other_group'] += 1
            return
        self.service_counts[cid] += 1
        if not self.enabled:
            self.event_counts['disabled'] += 1
            return
        actor=getattr(msg,'from_user',None)
        chat_type=str(getattr(getattr(chat,'type',''),'value',getattr(chat,'type','')))
        # Only a self-attributed, non-anonymous, voluntary departure in a group.
        if (chat_type not in ('group','supergroup') or not actor or
                getattr(msg,'sender_chat',None) or getattr(user,'is_bot',True) or
                getattr(user,'id',0)<=0 or actor.id!=user.id):
            self.event_counts['actor_mismatch'] += 1
            return
        event_at=self.valid_event_time(getattr(msg,'date',None))
        if event_at is None:
            return
        # Confirm that Telegram currently reports LEFT (not kicked or rejoined).
        try:
            cm=await asyncio.wait_for(context.bot.get_chat_member(chat_id=cid,user_id=user.id),timeout=8)
            if status(cm)!='left':
                self.event_counts['service_unverified'] += 1
                return
        except Exception as exc:
            self.event_counts['service_unverified'] += 1
            self.last_event_issue=error_code(exc)
            return
        await self.process_leave(int(cid),int(user.id),event_at,context)

    async def event(self, update, context):
        cm = getattr(update,'chat_member',None)
        if not cm:
            return
        self.event_counts['received'] += 1
        if cm.chat.id not in self.groups:
            self.event_counts['other_group'] += 1
            return
        self.event_counts['configured'] += 1
        self.chat_counts[int(cm.chat.id)] += 1
        if not self.enabled:
            self.event_counts['disabled'] += 1
            return
        old,new = cm.old_chat_member,cm.new_chat_member
        user = getattr(new,'user',None)
        actor = getattr(cm,'from_user',None)
        if not user or user.is_bot or int(user.id)<=0:
            self.event_counts['bot_or_invalid_user'] += 1
            return
        if not joined(old) or status(new)!='left':
            self.event_counts['not_voluntary_leave'] += 1
            return
        if not actor or actor.id!=user.id:
            self.event_counts['actor_mismatch'] += 1
            return
        event_at = self.valid_event_time(getattr(cm,'date',None))
        if event_at is not None:
            await self.process_leave(int(cm.chat.id),int(user.id),event_at,context)

    def valid_event_time(self,event_at):
        if not isinstance(event_at,datetime) or event_at.tzinfo is None:
            self.event_counts['invalid_event_time'] += 1
            return None
        event_at = event_at.astimezone(timezone.utc)
        now = datetime.now(timezone.utc)
        if event_at < now-timedelta(minutes=15) or event_at > now+timedelta(minutes=1):
            self.event_counts['stale_event'] += 1
            return None
        return event_at

    async def process_leave(self,cid,uid,event_at,context):
        self.event_counts['matched'] += 1
        left_at = event_at.isoformat()
        try:
            if not await asyncio.to_thread(self.observe,cid,uid,left_at):
                return
            self.event_counts['recorded'] += 1
            async with self._send_lock:
                if time.monotonic()<self.pause_until:
                    return
                if not await asyncio.to_thread(self.claim,cid,uid,left_at):
                    self.event_counts['not_eligible_or_already_claimed'] += 1
                    return
                if not await asyncio.to_thread(self.still_eligible,uid,left_at):
                    await asyncio.to_thread(self.finish,uid,'skipped')
                    return
                try:
                    if self.sender=='personal':
                        async def still_allowed():
                            return await asyncio.to_thread(self.still_eligible,uid,left_at)
                        personal_text = ('Requested group update (automated message).\n\n'
                                         'New Sub Group: '+self.sub_link+'\n'
                                         'Main Group: '+self.main_link+'\n\n'
                                         'To opt out, reply GROUP UPDATES OFF or use /groupupdates_off in the bot.')
                        await self.personal.send_requested(uid,left_at,personal_text,still_allowed)
                    else:
                        await context.bot.send_message(chat_id=uid,text=TEXT,reply_markup=self.keyboard())
                except PersonalNoticeSkipped as exc:
                    self.event_counts['personal_skipped'] += 1
                    self.last_event_issue = str(exc)
                    await asyncio.to_thread(self.finish,uid,'skipped',str(exc))
                except Exception as exc:
                    kind = type(exc).__name__
                    if kind=='RetryAfter':
                        wait = getattr(exc,'retry_after',30)
                        if hasattr(wait,'total_seconds'):
                            wait = wait.total_seconds()
                        self.pause_until = max(self.pause_until,time.monotonic()+max(1,float(wait)))
                    if self.sender=='personal' and self.personal.paused:
                        self.pause_until = float('inf')
                    result = 'failed' if kind in ('Forbidden','BadRequest','RetryAfter','FloodWaitError','PeerFloodError','UserPrivacyRestrictedError','UserIsBlockedError') else 'uncertain'
                    await asyncio.to_thread(self.finish,uid,result,kind)
                else:
                    await asyncio.to_thread(self.finish,uid,'sent')
        except Exception as exc:
            # A durable claim is never removed or retried even on interruption.
            self.event_counts['db_or_processing_error'] += 1
            self.last_event_issue = error_code(exc)
            LOG.warning('V36 group notice processing stopped: %s',self.last_event_issue)
        # Do not raise ApplicationHandlerStop: existing membership/access handlers run.

    async def command(self, update, context):
        from telegram.ext import ApplicationHandlerStop
        msg,user,chat = update.effective_message,update.effective_user,update.effective_chat
        if not msg or not user or user.is_bot or not chat or str(getattr(chat.type,'value',chat.type))!='private':
            return
        cmd = (msg.text or '').split()[0].split('@')[0].lower().lstrip('/') if (msg.text or '').strip() else ''
        if cmd not in COMMANDS:
            return
        if cmd in ('leftgroupstatus','leftgroupcheck') and user.id!=self.admin_id:
            raise ApplicationHandlerStop
        if not self.initialized and cmd!='leftgroupcheck':
            diagnostic = (' (' + self.last_issue + ')') if cmd=='leftgroupstatus' and self.last_issue else ''
            await msg.reply_text('Group update settings unavailable. Contact support.' + diagnostic)
            raise ApplicationHandlerStop
        stage = 'group_check' if cmd=='leftgroupcheck' else 'report' if cmd=='leftgroupstatus' else 'read_preference' if cmd=='groupupdates' else 'write_preference'
        try:
            if cmd=='leftgroupcheck':
                response = await self.check_groups(context.bot)
            elif cmd=='leftgroupstatus':
                response = await asyncio.to_thread(self.report)
            else:
                choice = True if cmd=='groupupdates_on' else False if cmd=='groupupdates_off' else None
                state = await asyncio.to_thread(self.preference,int(user.id),choice)
                if state not in ('ON','OFF'):
                    response = state
                else:
                    response = ('Group update notices: '+state+'\n'
                        'This permits one private notice with new group links if you voluntarily leave a configured old group.\n'
                        '/groupupdates_on to opt in; /groupupdates_off to stop.')
                    if self.sender=='personal':
                        response += ('\nPersonal account delivery requires you to first send GROUP UPDATES ON directly to that account. Reply GROUP UPDATES OFF there to stop.')
        except Exception as exc:
            code = error_code(exc)
            self.last_issue = stage + ': ' + code
            LOG.warning('V35.1 group notice command failed: %s (%s)', self.last_issue, type(exc).__name__)
            response = 'Unable to update group notice settings. Error: ' + code
            if cmd=='leftgroupstatus':
                response = 'Group notice report unavailable. ' + self.last_issue
        try:
            await msg.reply_text(response)
        except Exception as exc:
            # Do not claim that a database write failed when its acknowledgement failed.
            self.last_issue = 'reply: ' + error_code(exc)
            LOG.warning('V35.1 group notice reply failed: %s (%s)', self.last_issue, type(exc).__name__)
        raise ApplicationHandlerStop

    def install(self, app):
        from telegram import Update
        from telegram.ext import TypeHandler, CommandHandler
        if id(app) in self._installed:
            return
        app.add_handler(CommandHandler(list(COMMANDS),self.command),group=-29)
        app.add_handler(TypeHandler(Update,self.raw_observer),group=-1001)
        app.add_handler(TypeHandler(Update,self.route_event),group=-32)
        self._installed.add(id(app))
        LOG.info('V36 group update handlers installed: raw=-1001 route=-32')
