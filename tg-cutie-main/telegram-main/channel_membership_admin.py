"""Main/backup channel membership reporting, plus opt-in manual service notices.
No subscription writes, access changes, unsolicited DMs or extra backup files.
Telegram Bot API can check known IDs and observe new membership events only.
"""
from __future__ import annotations

import asyncio
import csv
import io
import logging
import os
import secrets
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

LOG = logging.getLogger(__name__)


def now_utc():
    return datetime.now(timezone.utc)


def stamp():
    return now_utc().isoformat()


def as_int(value, default=0):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def bounded_env(key, default, lo, hi):
    return max(lo, min(hi, as_int(os.getenv(key), default)))


def status_of(member):
    s = getattr(member, 'status', '')
    s = str(getattr(s, 'value', s)).lower()
    if s in ('member', 'administrator', 'creator', 'owner'):
        return 'member'
    if s == 'restricted':
        return 'member' if getattr(member, 'is_member', False) else 'absent'
    if s in ('left', 'kicked', 'banned'):
        return 'absent'
    return 'unknown'


class ChannelAudit:
    def __init__(self, connect, main_id, backup_id, admin_id):
        self.connect = connect
        self.admin_id = as_int(admin_id)
        self.targets = {}
        if as_int(main_id) < 0:
            self.targets['main'] = as_int(main_id)
        if as_int(backup_id) < 0 and as_int(backup_id) != as_int(main_id):
            self.targets['backup'] = as_int(backup_id)
        self.enabled = os.getenv('BACKUP_AUDIT_ENABLED', '1').strip().lower() not in ('0','no','off','false')
        self.batch = bounded_env('BACKUP_AUDIT_DAY_BATCH', 20, 1, 35)
        self.interval = bounded_env('BACKUP_AUDIT_INTERVAL_SECONDS', 180, 120, 3600)
        self.fresh_hours = bounded_env('BACKUP_AUDIT_DAY_RECHECK_HOURS', 6, 1, 48)
        self.notice_limit = bounded_env('CHANNEL_NOTICE_BATCH_LIMIT', 50, 1, 50)
        self.lock = asyncio.Lock()
        self.send_lock = asyncio.Lock()
        self.last_issue = ''
        self.pause_until = 0.0
        self.initialized = False
        self.init_issue = ''

    @contextmanager
    def db(self):
        c = self.connect()
        try:
            yield c
        finally:
            c.close()

    def initialize(self):
        # Use the existing report schema so the existing member-overview can
        # consume it; the production DB wrapper preserves the normal mirror.
        with self.db() as c:
            c.execute('''CREATE TABLE IF NOT EXISTS backup_member_audit (
                chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
                member_state TEXT NOT NULL DEFAULT 'unknown', checked_at TEXT NOT NULL,
                check_source TEXT NOT NULL DEFAULT 'poll', cloud_synced_at TEXT,
                PRIMARY KEY(chat_id,user_id))''')
            c.execute('''CREATE TABLE IF NOT EXISTS channel_notice_preferences (
                user_id INTEGER PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL, last_attempt_at TEXT)''')
            c.commit()
            # Verify required columns even when a legacy table already exists.
            c.execute('SELECT chat_id,user_id,member_state,checked_at,check_source,cloud_synced_at FROM backup_member_audit LIMIT 0')
            c.execute('SELECT user_id,enabled,updated_at,last_attempt_at FROM channel_notice_preferences LIMIT 0')
        self.initialized = True
        self.init_issue = ''

    def try_initialize(self):
        try:
            self.initialize()
            LOG.info('Channel membership audit READY: targets=%s enabled=%s', self.targets, self.enabled)
            return True
        except Exception as exc:
            self.initialized = False
            self.init_issue = type(exc).__name__
            LOG.exception('Channel membership audit unavailable; existing bot will continue')
            return False

    @staticmethod
    def _tables(c):
        return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}

    def _known_sql(self, c):
        tables = self._tables(c)
        parts = [f'SELECT user_id FROM {t} WHERE user_id>0' for t in
                 ('users','subscriptions','lifetime_entitlements','backup_gate_new','backup_gate_legacy') if t in tables]
        return ' UNION '.join(parts) or 'SELECT NULL AS user_id WHERE 0'

    def record(self, chat_id, user_id, state, source, checked_at=None):
        if chat_id not in self.targets.values() or user_id <= 0:
            return
        if state not in ('member','absent','unknown'):
            state = 'unknown'
        with self.db() as c:
            c.execute('''INSERT INTO backup_member_audit
                (chat_id,user_id,member_state,checked_at,check_source,cloud_synced_at)
                VALUES (?,?,?,?,?,NULL)
                ON CONFLICT(chat_id,user_id) DO UPDATE SET
                member_state=excluded.member_state, checked_at=excluded.checked_at,
                check_source=excluded.check_source, cloud_synced_at=NULL
                WHERE excluded.checked_at >= backup_member_audit.checked_at''',
                (chat_id,user_id,state,checked_at or stamp(),source))
            c.commit()

    def batch_ids(self, cid):
        cutoff = (now_utc()-timedelta(hours=self.fresh_hours)).isoformat()
        with self.db() as c:
            return [int(r[0]) for r in c.execute(f'''SELECT k.user_id
                FROM ({self._known_sql(c)}) k LEFT JOIN backup_member_audit a
                ON a.user_id=k.user_id AND a.chat_id=?
                WHERE a.checked_at IS NULL OR a.checked_at<=?
                ORDER BY CASE WHEN a.checked_at IS NULL THEN 0 ELSE 1 END,
                a.checked_at,k.user_id LIMIT ?''',(cid,cutoff,self.batch)).fetchall()]

    def report_rows(self):
        with self.db() as c:
            known = {int(r[0]) for r in c.execute(self._known_sql(c)).fetchall()}
            data = {}
            for key,cid in self.targets.items():
                for uid,s,t,src in c.execute('''SELECT user_id,member_state,checked_at,check_source
                    FROM backup_member_audit WHERE chat_id=?''',(cid,)).fetchall():
                    data.setdefault(int(uid),{})[key]=(s,t,src)
        return [(u, 'bot_database' if u in known else 'event_only', data.get(u,{}))
                for u in sorted(known | set(data))]

    def report(self):
        if not self.initialized:
            return ('MAIN & BACKUP MEMBERSHIP\nDatabase initialization unavailable: '+(self.init_issue or 'not initialized')+
                    '\nUse Retry initialization or inspect Railway startup logs.')
        rows=self.report_rows()
        lines=['MAIN & BACKUP MEMBERSHIP',f'Audit: {"ON" if self.enabled else "OFF"}',f'Known/observed user IDs: {len(rows)}']
        cutoff=(now_utc()-timedelta(hours=self.fresh_hours)).isoformat()
        for key in ('main','backup'):
            cid=self.targets.get(key)
            if not cid:
                lines += ['',f'{key.upper()}: not configured / duplicate ID']
                continue
            counts=dict(member=0,absent=0,unknown=0,unchecked=0)
            stale=0
            for _,_,entry in rows:
                s,t,_=entry.get(key,('unchecked','',''))
                counts[s if s in counts else 'unknown']+=1
                stale+=int(bool(t) and t<cutoff)
            lines += ['',f'{key.upper()}  {cid}',f'Joined: {counts["member"]}',
                      f'Not joined: {counts["absent"]}',f'Unknown: {counts["unknown"]}',
                      f'Unchecked: {counts["unchecked"]}',f'Stale observations: {stale}']
        lines += ['', 'Known IDs and observed events only; not the complete subscriber list.',
                  'Notices: opt-in only; live recheck before send.']
        if self.last_issue:
            lines.append('Last audit issue: '+self.last_issue)
        return '\n'.join(lines)

    def csv_bytes(self):
        out=io.StringIO(newline='')
        w=csv.writer(out)
        w.writerow(['user_id','data_source','main_status','main_checked_utc','main_source',
                    'backup_status','backup_checked_utc','backup_source'])
        for uid,src,entry in self.report_rows():
            default=lambda k: ('unchecked' if k in self.targets else 'not_configured','','')
            w.writerow([uid,src,*entry.get('main',default('main')),*entry.get('backup',default('backup'))])
        return ('\ufeff'+out.getvalue()).encode('utf-8')

    def set_preference(self, uid, enabled):
        with self.db() as c:
            c.execute('''INSERT INTO channel_notice_preferences(user_id,enabled,updated_at)
                VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET
                enabled=excluded.enabled,updated_at=excluded.updated_at''',(uid,int(enabled),stamp()))
            c.commit()

    def _consent_sql(self,c):
        # A user must already have interacted with the bot and opted in.
        if 'users' not in self._tables(c):
            return None
        sql='''SELECT u.user_id FROM users u JOIN channel_notice_preferences p ON p.user_id=u.user_id
                WHERE u.can_receive=1 AND p.enabled=1 AND u.user_id>0
                AND (p.last_attempt_at IS NULL OR p.last_attempt_at<=?)'''
        if 'blocked_users' in self._tables(c):
            sql += ' AND NOT EXISTS(SELECT 1 FROM blocked_users b WHERE b.user_id=u.user_id)'
        return sql

    def target_keys(self,target):
        keys=('main','backup') if target=='both' else (target,)
        return keys if all(k in self.targets for k in keys) else ()

    def candidates(self,target):
        keys=self.target_keys(target)
        if not keys:
            return []
        cutoff=(now_utc()-timedelta(hours=self.fresh_hours)).isoformat()
        cooldown=(now_utc()-timedelta(days=1)).isoformat()
        with self.db() as c:
            sql=self._consent_sql(c)
            if not sql:
                return []
            args=[cooldown]
            for k in keys:
                sql+=''' AND EXISTS(SELECT 1 FROM backup_member_audit a WHERE a.user_id=u.user_id
                         AND a.chat_id=? AND a.member_state='absent' AND a.checked_at>=?)'''
                args += [self.targets[k],cutoff]
            sql+=' ORDER BY u.user_id'
            return [int(r[0]) for r in c.execute(sql,tuple(args)).fetchall()]

    def still_consented(self,uid):
        cooldown=(now_utc()-timedelta(days=1)).isoformat()
        with self.db() as c:
            sql=self._consent_sql(c)
            return bool(sql and c.execute(sql+' AND u.user_id=?',(cooldown,uid)).fetchone())

    def reserve_notice(self,uid,target):
        # Reserve before the network send: avoid duplicates after restart or an
        # ambiguous timeout. Failed attempts also have a one-day cooldown.
        keys=self.target_keys(target)
        if not keys:
            return False
        cooldown=(now_utc()-timedelta(days=1)).isoformat()
        cutoff=(now_utc()-timedelta(hours=self.fresh_hours)).isoformat()
        with self.db() as c:
            sql=self._consent_sql(c)
            if not sql:
                return False
            args=[cooldown,uid]
            sql+=' AND u.user_id=?'
            for k in keys:
                sql+=" AND EXISTS(SELECT 1 FROM backup_member_audit a WHERE a.user_id=u.user_id AND a.chat_id=? AND a.member_state='absent' AND a.checked_at>=?)"
                args.extend([self.targets[k],cutoff])
            result=c.execute('UPDATE channel_notice_preferences SET last_attempt_at=? WHERE user_id IN ('+sql+')',(stamp(),*args))
            changed=result.rowcount==1
            c.commit()
            return changed

    def note_limit(self,exc):
        if type(exc).__name__=='RetryAfter':
            wait=getattr(exc,'retry_after',30)
            if hasattr(wait,'total_seconds'):
                wait=wait.total_seconds()
            self.pause_until=max(self.pause_until,time.monotonic()+max(1,as_int(wait,30)))
            self.last_issue='Telegram rate limit; next audit/notice delayed'
            return True
        return False

    async def ready(self,bot,cid):
        try:
            own=await bot.get_chat_member(chat_id=cid,user_id=bot.id)
            s=getattr(own,'status','')
            if str(getattr(s,'value',s)).lower() in ('administrator','creator','owner'):
                return True
            self.last_issue=f'{cid}: bot must be admin'
        except Exception as exc:
            self.note_limit(exc)
            self.last_issue=f'{cid}: admin check unavailable ({type(exc).__name__})'
        return False

    async def check(self,bot,cid,uid):
        if time.monotonic()<self.pause_until:
            return 'unknown'
        started=stamp()
        try:
            obj=await bot.get_chat_member(chat_id=cid,user_id=uid)
            s=status_of(obj)
            src='poll'
        except Exception as exc:
            if self.note_limit(exc):
                return 'unknown'
            s,src='unknown','error'
            self.last_issue=f'{cid}: {type(exc).__name__}'
        try:
            await asyncio.to_thread(self.record,cid,uid,s,src,started)
        except Exception as exc:
            self.last_issue='Audit DB write failed: '+type(exc).__name__
            return 'unknown'
        return s

    async def scan(self,bot):
        if not self.initialized or not self.enabled or self.lock.locked() or time.monotonic()<self.pause_until:
            return 0
        checked=0
        async with self.lock:
            for cid in self.targets.values():
                if not await self.ready(bot,cid):
                    continue
                for uid in await asyncio.to_thread(self.batch_ids,cid):
                    if time.monotonic()<self.pause_until:
                        return checked
                    await self.check(bot,cid,uid)
                    checked+=1
                    await asyncio.sleep(.3)
        return checked

    async def event(self,update,context):
        if not self.initialized or not self.enabled:
            return
        cm=update.chat_member
        if not cm or cm.chat.id not in self.targets.values():
            return
        member=cm.new_chat_member
        if member.user.is_bot:
            return
        try:
            event_time=getattr(cm,'date',None)
            checked_at=event_time.astimezone(timezone.utc).isoformat() if event_time and event_time.tzinfo else stamp()
            await asyncio.to_thread(self.record,int(cm.chat.id),int(member.user.id),status_of(member),'join_leave_event',checked_at)
        except Exception as exc:
            LOG.warning('Channel membership event write unavailable: %s',type(exc).__name__)

    @staticmethod
    def notice_text(target):
        name={'main':'Main Channel','backup':'Backup Channel','both':'Main and Backup Channels'}[target]
        return (f'Membership reminder: our latest check shows that you have not joined {name}. '
                'If you want help with your membership, please contact support. '
                'To stop these reminders, send /channelnotices_off.')

    async def send_notices(self,bot,target,ids):
        keys=self.target_keys(target)
        if not self.initialized or not self.enabled or not keys or self.send_lock.locked() or time.monotonic()<self.pause_until:
            return 0,0,len(ids)
        sent=failed=skipped=0
        async with self.send_lock:
            if not all([await self.ready(bot,self.targets[k]) for k in keys]):
                return 0,0,len(ids)
            for uid in ids[:self.notice_limit]:
                if time.monotonic()<self.pause_until:
                    break
                if not await asyncio.to_thread(self.still_consented,uid):
                    skipped+=1; continue
                states=[]
                for k in keys:
                    states.append(await self.check(bot,self.targets[k],uid))
                    await asyncio.sleep(.3)
                if not all(s=='absent' for s in states) or not await asyncio.to_thread(self.reserve_notice,uid,target):
                    skipped+=1; continue
                try:
                    await bot.send_message(chat_id=uid,text=self.notice_text(target))
                except Exception as exc:
                    failed+=1
                    if self.note_limit(exc):
                        break
                else:
                    sent+=1
                await asyncio.sleep(.5)
        return sent,failed,len(ids)-sent-failed

    @staticmethod
    def private(update):
        chat=getattr(update,'effective_chat',None)
        return bool(chat and str(getattr(chat.type,'value',chat.type))=='private')

    def admin(self,update):
        user=getattr(update,'effective_user',None)
        return bool(self.admin_id and self.private(update) and user and user.id==self.admin_id)

    def keyboard(self):
        from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M
        if not self.initialized:
            return M([[B('Retry initialization',callback_data='cma_retry')],[B('Admin Home',callback_data='ab_home')]])
        rows=[[B('Refresh status',callback_data='cma_center'),B('Scan next batch',callback_data='cma_scan')],
              [B('Download CSV',callback_data='cma_csv')]]
        for target,label in [('main','Main Not Joined'),('backup','Backup Not Joined'),('both','Both Not Joined')]:
            if self.target_keys(target):
                rows.append([B(label+' - Reminder',callback_data='cma_preview_'+target)])
        rows.append([B('Admin Home',callback_data='ab_home')])
        return M(rows)

    async def on_command(self,update,context):
        from telegram.ext import ApplicationHandlerStop
        if not self.admin(update):
            raise ApplicationHandlerStop
        await update.effective_message.reply_text(await asyncio.to_thread(self.report),reply_markup=self.keyboard())
        raise ApplicationHandlerStop

    async def preference(self,update,context):
        from telegram.ext import ApplicationHandlerStop
        if self.private(update) and update.effective_user and not update.effective_user.is_bot:
            cmd=update.effective_message.text.split()[0].split('@')[0].lower()
            enabled=cmd=='/channelnotices_on'
            if not self.initialized:
                await update.effective_message.reply_text('Membership notice preferences are unavailable. Please contact support.')
                raise ApplicationHandlerStop
            await asyncio.to_thread(self.set_preference,int(update.effective_user.id),enabled)
            await update.effective_message.reply_text('Membership reminders enabled. Use /channelnotices_off to stop.' if enabled else 'Membership reminders disabled.')
        raise ApplicationHandlerStop

    @staticmethod
    async def edit(q,text,reply_markup=None):
        try:
            await q.edit_message_text(text,reply_markup=reply_markup)
        except Exception as exc:
            if 'message is not modified' in str(exc).lower():
                return
            if getattr(q,'message',None):
                await q.message.reply_text(text,reply_markup=reply_markup)
            else:
                raise

    async def callback(self,update,context):
        from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M
        from telegram.ext import ApplicationHandlerStop
        q=update.callback_query
        if not self.admin(update):
            await q.answer('Admin only',show_alert=True)
            raise ApplicationHandlerStop
        await q.answer()
        action=q.data
        if action=='cma_retry':
            await asyncio.to_thread(self.try_initialize)
            await self.edit(q,await asyncio.to_thread(self.report),reply_markup=self.keyboard())
        elif not self.initialized or action=='cma_center':
            context.user_data.pop('cma_preview',None)
            await self.edit(q,await asyncio.to_thread(self.report),reply_markup=self.keyboard())
        elif action=='cma_scan':
            await self.edit(q,'Checking a small batch...',reply_markup=self.keyboard())
            n=await self.scan(context.bot)
            await self.edit(q,f'Checks attempted: {n}\n\n'+await asyncio.to_thread(self.report),reply_markup=self.keyboard())
        elif action=='cma_csv':
            payload=io.BytesIO(await asyncio.to_thread(self.csv_bytes)); payload.name='channel_membership.csv'
            await context.bot.send_document(chat_id=self.admin_id,document=payload)
        elif action.startswith('cma_preview_'):
            target=action.removeprefix('cma_preview_')
            ids=await asyncio.to_thread(self.candidates,target)
            if not ids or not self.enabled:
                await self.edit(q,'No eligible opted-in users with fresh Not Joined status.',reply_markup=self.keyboard())
            else:
                token=secrets.token_hex(8)
                context.user_data['cma_preview']=(token,target,ids[:self.notice_limit],time.monotonic()+600)
                await self.edit(q,f'Eligible: {len(ids)}\nThis batch: {min(len(ids),self.notice_limit)}\n\n'+self.notice_text(target),
                    reply_markup=M([[B('Confirm reminder',callback_data='cma_send_'+token)],[B('Cancel',callback_data='cma_center')]]))
        elif action.startswith('cma_send_'):
            data=context.user_data.pop('cma_preview',None)
            if not data or data[0]!=action.removeprefix('cma_send_') or time.monotonic()>data[3]:
                await self.edit(q,'Preview expired. Please create a new preview.',reply_markup=self.keyboard())
            else:
                await self.edit(q,'Verifying memberships before sending...')
                sent,failed,skipped=await self.send_notices(context.bot,data[1],data[2])
                await self.edit(q,f'Sent: {sent}\nFailed: {failed}\nSkipped / not attempted: {skipped}',reply_markup=self.keyboard())
        raise ApplicationHandlerStop

    async def tick(self,context):
        try:
            if not self.initialized:
                await asyncio.to_thread(self.try_initialize)
            if self.initialized:
                await self.scan(context.bot)
        except Exception as exc:
            self.last_issue='Audit job failed: '+type(exc).__name__
            LOG.warning('Channel membership audit unavailable: %s',type(exc).__name__)

    def install(self,app):
        from telegram.ext import CallbackQueryHandler, ChatMemberHandler, CommandHandler
        app.add_handler(CommandHandler('channelmembers',self.on_command),group=-30)
        app.add_handler(CommandHandler(['channelnotices_on','channelnotices_off'],self.preference),group=-30)
        app.add_handler(CallbackQueryHandler(self.callback,pattern=r'^cma_(center|retry|scan|csv|preview_(main|backup|both)|send_[a-f0-9]{16})$'),group=-30)
        app.add_handler(ChatMemberHandler(self.event,ChatMemberHandler.CHAT_MEMBER),group=-30)
        LOG.info('Channel membership handlers installed: /channelmembers, cma_*')
        if self.enabled and app.job_queue:
            app.job_queue.run_repeating(self.tick,interval=self.interval,first=30,name='main_backup_membership_audit',job_kwargs={'max_instances':1,'coalesce':True})
