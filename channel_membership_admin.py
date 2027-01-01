"""Main/backup membership lists and custom, opt-in manual service notices.
No subscription writes, access changes, unsolicited DMs or extra backup files.
V34: additive audit migration, same scan/report population, bounded error retry.
Telegram Bot API can check known IDs and observe new membership events only.
"""
from __future__ import annotations

import asyncio
import csv
import io
import logging
import os
import re
import secrets
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from left_group_notification import LeftGroupNotification

LOG = logging.getLogger(__name__)
NOTICE_COMMAND_PATTERN = r"(?i)^\s*/channelnotices(?:_on|_off)?\s*$"
TRANSIENT_MEMBERSHIP_ERRORS = frozenset(('NetworkError','TimedOut','ReadError','ConnectError','ReadTimeout','ConnectTimeout','TimeoutError'))


def safe_error(exc):
    # Avoid exposing credentials, links or unbounded exception payloads in the admin panel.
    detail = re.sub(r'https?://[^\s]+', '[link]', str(exc))
    detail = re.sub(r'\b\d{5,}:[A-Za-z0-9_-]{15,}\b', '[redacted]', detail)
    detail = ' '.join(detail.split())[:180]
    return type(exc).__name__ + (': ' + detail if detail else '')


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


def add_missing_broadcast_targets(keyboard):
    """Expose existing verified notice targets in the native Broadcast menus.

    Route directly to the dedicated composer, never to generic segment/all.
    The old paid/expired targets, callback IDs and row order are retained.
    """
    from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M
    rows=[list(row) for row in keyboard.inline_keyboard]
    existing={getattr(b,'callback_data',None) for row in rows for b in row}
    choices=[('Main Not Joined','main'),('Backup Not Joined','backup'),('Both Not Joined','both')]
    new=[B(label,callback_data='cma_compose_'+target) for label,target in choices
         if 'cma_compose_'+target not in existing]
    if new:
        # Insert before the navigation row, preserving all native options.
        index=next((i for i,row in enumerate(rows) if any(
            getattr(b,'callback_data',None)=='ab_home' for b in row)),len(rows))
        rows[index:index]=[new[:2]]+([[new[2]]] if len(new)>2 else [])
    return M(rows)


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
        # Fixed clock schedule supersedes the old BACKUP_AUDIT_INTERVAL_SECONDS setting.
        self.scan_minute = 15
        self.fresh_hours = bounded_env('BACKUP_AUDIT_DAY_RECHECK_HOURS', 6, 1, 48)
        self.notice_limit = bounded_env('CHANNEL_NOTICE_BATCH_LIMIT', 50, 1, 50)
        self.lock = asyncio.Lock()
        self.send_lock = asyncio.Lock()
        self.last_issue = ''
        self.pause_until = 0.0
        self.initialized = False
        self.init_issue = ''
        self.clear_admin_editor = None
        self.left_group_notice = LeftGroupNotification(connect, self.admin_id)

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
                last_error TEXT, failure_count INTEGER NOT NULL DEFAULT 0,
                next_retry_at TEXT,
                PRIMARY KEY(chat_id,user_id))''')
            # Additive and idempotent migration: never touch payment/user tables.
            # The existing local-first mirror refreshes its schema hash after
            # startup migrations and includes the new fields in row_json.
            for name,ddl in (
                ('last_error', 'TEXT'),
                ('failure_count', 'INTEGER NOT NULL DEFAULT 0'),
                ('next_retry_at', 'TEXT'),
            ):
                if name not in {r[1] for r in c.execute('PRAGMA table_info(backup_member_audit)').fetchall()}:
                    try:
                        c.execute('ALTER TABLE backup_member_audit ADD COLUMN '+name+' '+ddl)
                    except Exception:
                        # A simultaneous safe migration by another process may
                        # have installed the column; otherwise propagate.
                        if name not in {r[1] for r in c.execute('PRAGMA table_info(backup_member_audit)').fetchall()}:
                            raise
            c.execute('''CREATE TABLE IF NOT EXISTS channel_notice_preferences (
                user_id INTEGER PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL, last_attempt_at TEXT)''')
            c.commit()
            # Verify required columns even when a legacy table already exists.
            c.execute('SELECT chat_id,user_id,member_state,checked_at,check_source,cloud_synced_at,last_error,failure_count,next_retry_at FROM backup_member_audit LIMIT 0')
            c.execute('SELECT user_id,enabled,updated_at,last_attempt_at FROM channel_notice_preferences LIMIT 0')
        self.initialized = True
        self.init_issue = ''

    def try_initialize(self):
        # Independent V35 schema; its failure never disables V34 membership audit.
        self.left_group_notice.try_initialize()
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

    def record(self, chat_id, user_id, state, source, checked_at=None, error_kind=None):
        if chat_id not in self.targets.values() or user_id <= 0:
            return
        if state not in ('member','absent','unknown'):
            state = 'unknown'
        checked_at=checked_at or stamp()
        # Store a bounded category, not raw API payloads, links, or tokens.
        if state=='unknown':
            error_kind=re.sub(r'[^A-Za-z0-9_]', '', str(error_kind or 'UnknownMembershipStatus'))[:64] or 'UnknownMembershipStatus'
        else:
            error_kind=None
        with self.db() as c:
            # Use the prior consecutive failure count for progressive retry
            # delays. Existing observations are retained when migrating; a
            # successful poll/event clears previous failures.
            old=c.execute('SELECT failure_count FROM backup_member_audit WHERE chat_id=? AND user_id=?',(chat_id,user_id)).fetchone()
            failures=min(1000,int(old[0] or 0)+1) if old and state=='unknown' else int(state=='unknown')
            retry_at=None
            if state=='unknown':
                base=60 if error_kind in ('BadRequest','Participant_id_invalid','Forbidden') else 10
                delay=min(360,base*(2**min(failures-1,5)))
                retry_at=(now_utc()+timedelta(minutes=delay)).isoformat()
            c.execute('''INSERT INTO backup_member_audit
                (chat_id,user_id,member_state,checked_at,check_source,cloud_synced_at,last_error,failure_count,next_retry_at)
                VALUES (?,?,?,?,?,NULL,?,?,?)
                ON CONFLICT(chat_id,user_id) DO UPDATE SET
                member_state=excluded.member_state, checked_at=excluded.checked_at,
                check_source=excluded.check_source, cloud_synced_at=NULL,
                last_error=excluded.last_error,failure_count=excluded.failure_count,next_retry_at=excluded.next_retry_at
                WHERE excluded.checked_at >= backup_member_audit.checked_at''',
                (chat_id,user_id,state,checked_at,source,error_kind,failures,retry_at))
            c.commit()

    def batch_ids(self, cid):
        # Every user shown in the report (including event-only IDs from the
        # OTHER current channel) must be eligible for a corresponding scan.
        # A missing row remains unchecked until Telegram supplies a result.
        if cid not in self.targets.values():
            return []
        current=now_utc()
        cutoff=(current-timedelta(hours=self.fresh_hours)).isoformat()
        channels=tuple(self.targets.values())
        marks=','.join('?' for _ in channels)
        with self.db() as c:
            population=self._known_sql(c)+f' UNION SELECT user_id FROM backup_member_audit WHERE chat_id IN ({marks}) AND user_id>0'
            return [int(r[0]) for r in c.execute(f'''SELECT k.user_id
                FROM ({population}) k LEFT JOIN backup_member_audit a
                ON a.user_id=k.user_id AND a.chat_id=?
                WHERE a.checked_at IS NULL
                   OR (a.member_state='unknown' AND (a.next_retry_at IS NULL OR a.next_retry_at<=?))
                   OR (a.member_state<>'unknown' AND a.checked_at<=?)
                ORDER BY CASE WHEN a.checked_at IS NULL THEN 0 WHEN a.member_state='unknown' THEN 1 ELSE 2 END,
                a.checked_at,k.user_id LIMIT ?''',(*channels,cid,current.isoformat(),cutoff,self.batch)).fetchall()]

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
        if self.enabled:
            lines.append(f'Automatic batch every hour at HH:{self.scan_minute:02d} IST')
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
                    'backup_status','backup_checked_utc','backup_source',
                    'main_last_error','main_failure_count','main_next_retry_utc',
                    'backup_last_error','backup_failure_count','backup_next_retry_utc'])
        metadata={}
        with self.db() as c:
            for key,cid in self.targets.items():
                for uid,err,fail,retry in c.execute('''SELECT user_id,last_error,failure_count,next_retry_at
                    FROM backup_member_audit WHERE chat_id=?''',(cid,)).fetchall():
                    metadata[(int(uid),key)]=(err or '',int(fail or 0),retry or '')
        for uid,src,entry in self.report_rows():
            default=lambda k: ('unchecked' if k in self.targets else 'not_configured','','')
            w.writerow([uid,src,*entry.get('main',default('main')),*entry.get('backup',default('backup')),
                        *metadata.get((uid,'main'),('',0,'')),*metadata.get((uid,'backup'),('',0,''))])
        return ('\ufeff'+out.getvalue()).encode('utf-8')

    @staticmethod
    def target_label(target):
        return {'main': 'Main Channel', 'backup': 'Backup Channel',
                'both': 'Both Channels'}[target]

    def missing_rows(self, target):
        """Only fresh, confirmed absences. Unknown/stale users are excluded."""
        keys = self.target_keys(target)
        if not keys:
            return []
        cutoff = (now_utc()-timedelta(hours=self.fresh_hours)).isoformat()
        rows = []
        for uid, source, entry in self.report_rows():
            if all(entry.get(k, ('unchecked','',''))[0] == 'absent' and
                   entry[k][1] >= cutoff for k in keys):
                rows.append((uid, source, entry))
        return rows

    def missing_csv(self, target):
        rows = self.missing_rows(target)
        names = {}
        with self.db() as c:
            if 'users' in self._tables(c):
                columns = {r[1] for r in c.execute('PRAGMA table_info(users)').fetchall()}
                if {'user_id','first_name','last_name','username'} <= columns:
                    names = {int(u): (f or '', l or '', n or '') for u,f,l,n in
                             c.execute('SELECT user_id,first_name,last_name,username FROM users').fetchall()}
        # Neutralize CSV formula injection from user-controlled display names.
        def safe(v):
            v = str(v)
            return "'" + v if v.lstrip().startswith(('=', '+', '-', '@')) or v.startswith(('\t','\r','\n')) else v
        eligible = set(self.candidates(target))
        out = io.StringIO(newline='')
        w = csv.writer(out)
        w.writerow(['user_id','first_name','last_name','username','data_source',
                    'main_status','main_checked_utc','backup_status','backup_checked_utc',
                    'eligible_for_reminder_now'])
        for uid,source,entry in rows:
            main = entry.get('main', ('unchecked','',''))
            backup = entry.get('backup', ('unchecked','',''))
            w.writerow([uid, *map(safe, names.get(uid, ('','',''))), source,
                        main[0], main[1], backup[0], backup[1], int(uid in eligible)])
        return ('\ufeff'+out.getvalue()).encode('utf-8')

    def eligibility_breakdown(self, target):
        """Explain the exact gates; never enroll a customer on their behalf."""
        counts = dict(fresh=0, eligible=0, unreachable=0, blocked=0,
                      not_opted_in=0, opted_out=0, cooldown=0)
        rows = self.missing_rows(target)
        counts['fresh'] = len(rows)
        with self.db() as c:
            tables = self._tables(c)
            users = {int(u): r for u,r in c.execute('SELECT user_id,can_receive FROM users')} if 'users' in tables else {}
            prefs = {int(u):(enabled,attempt) for u,enabled,attempt in c.execute('SELECT user_id,enabled,last_attempt_at FROM channel_notice_preferences')}
            blocked = {int(r[0]) for r in c.execute('SELECT user_id FROM blocked_users')} if 'blocked_users' in tables else set()
        cooldown=(now_utc()-timedelta(days=1)).isoformat()
        for uid, _, _ in rows:
            if users.get(uid) != 1:
                counts['unreachable'] += 1
            elif uid in blocked:
                counts['blocked'] += 1
            elif uid not in prefs:
                counts['not_opted_in'] += 1
            elif prefs[uid][0] != 1:
                counts['opted_out'] += 1
            elif prefs[uid][1] is not None and prefs[uid][1] > cooldown:
                counts['cooldown'] += 1
            else:
                counts['eligible'] += 1
        return counts

    def eligibility_text(self,target):
        d = self.eligibility_breakdown(target)
        return (f"Confirmed absent (fresh): {d['fresh']}\n"
                f"Eligible for opted-in broadcast: {d['eligible']}\n"
                f"No consent recorded: {d['not_opted_in']}\n"
                f"Not reachable / no bot user record: {d['unreachable']}\n"
                f"Blocked: {d['blocked']}\n"
                f"Reminders disabled: {d['opted_out']}\n"
                f"24-hour cooldown: {d['cooldown']}\n"
                "Each customer can enable their own reminders using /channelnotices. "
                "An admin cannot enable notices for everyone by running the command.")

    def missing_report(self, target):
        rows = self.missing_rows(target)
        eligible = self.candidates(target)
        lines = [self.target_label(target).upper()+' — NOT JOINED',
                 self.eligibility_text(target),
                 f'Next broadcast batch: {min(len(eligible), self.notice_limit)}',
                 '', 'User IDs (first 25):']
        lines += [str(uid) for uid,_,_ in rows[:25]] or ['None confirmed yet.']
        if len(rows)>25:
            lines.append('Download the selected CSV for the complete confirmed list.')
        lines += ['', 'Unknown/stale/unchecked are excluded. Membership is checked live before sending.',
                  'Broadcasts: reachable users who opted in with /channelnotices_on; /channelnotices_off stops them.']
        return '\n'.join(lines)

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

    async def _get_member(self,bot,cid,uid):
        # Retry one transient network failure only; never bypass RetryAfter
        # or retry an invalid participant/permission error immediately.
        try:
            return await bot.get_chat_member(chat_id=cid,user_id=uid)
        except Exception as exc:
            if type(exc).__name__ not in TRANSIENT_MEMBERSHIP_ERRORS:
                raise
            await asyncio.sleep(1)
            return await bot.get_chat_member(chat_id=cid,user_id=uid)

    async def ready(self,bot,cid):
        try:
            own=await self._get_member(bot,cid,bot.id)
            s=getattr(own,'status','')
            if str(getattr(s,'value',s)).lower() in ('administrator','creator','owner'):
                return True
            self.last_issue=f'{cid}: bot must be admin'
        except Exception as exc:
            self.note_limit(exc)
            self.last_issue=f'{cid}: admin check unavailable ({safe_error(exc)})'
        return False

    async def check(self,bot,cid,uid):
        if time.monotonic()<self.pause_until:
            return 'unknown'
        started=stamp()
        err=None
        try:
            obj=await self._get_member(bot,cid,uid)
            s=status_of(obj)
            src='poll'
        except Exception as exc:
            if self.note_limit(exc):
                return 'unknown'
            s,src='unknown','error'
            err=type(exc).__name__
            if err=='BadRequest' and 'participant_id_invalid' in str(exc).lower():
                err='Participant_id_invalid'
            self.last_issue=f'{cid}: {safe_error(exc)}'
        try:
            await asyncio.to_thread(self.record,cid,uid,s,src,started,err)
        except Exception as exc:
            self.last_issue='Audit DB write failed: '+type(exc).__name__
            return 'unknown'
        return s

    async def scan_result(self,bot):
        if not self.initialized:
            return 0,'Database initialization unavailable.'
        if not self.enabled:
            return 0,'Audit is OFF.'
        if self.lock.locked():
            return 0,'Another audit batch is already running.'
        if time.monotonic()<self.pause_until:
            return 0,f'Telegram rate limit: paused for {max(1,int(self.pause_until-time.monotonic())+1)} more seconds.'
        if not self.targets:
            return 0,'No channel IDs configured.'
        checked=0
        lines=[]
        async with self.lock:
            self.last_issue=''
            for key,cid in self.targets.items():
                if time.monotonic()<self.pause_until:
                    lines.append(f'{key.upper()}: Telegram rate limit; not attempted')
                    break
                if not await self.ready(bot,cid):
                    lines.append(f'{key.upper()}: {self.last_issue or "admin check failed"}')
                    continue
                try:
                    ids=await asyncio.to_thread(self.batch_ids,cid)
                except Exception as exc:
                    self.last_issue='Audit DB read failed: '+type(exc).__name__
                    lines.append(f'{key.upper()}: {self.last_issue}')
                    continue
                if not ids:
                    lines.append(f'{key.upper()}: no users due for check/retry')
                    continue
                counts={'member':0,'absent':0,'unknown':0}
                for uid in ids:
                    if time.monotonic()<self.pause_until:
                        break
                    state=await self.check(bot,cid,uid)
                    checked+=1
                    counts[state]+=1
                    if self.last_issue.startswith('Audit DB write failed'):
                        break
                    await asyncio.sleep(.3)
                lines.append(f'{key.upper()}: joined {counts["member"]}, not joined {counts["absent"]}, unknown {counts["unknown"]}')
                if self.last_issue.startswith('Audit DB write failed'):
                    lines.append(self.last_issue)
                    break
                if time.monotonic()<self.pause_until:
                    lines.append('Telegram rate limit: remaining checks deferred.')
                    break
        detail='\n'.join(lines)
        LOG.info('Membership V34 scan: checked=%s; %s',checked,'; '.join(lines))
        return checked,detail

    async def scan(self,bot):
        n,_=await self.scan_result(bot)
        return n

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
    def custom_text(text):
        text = (text or '').strip()
        if not text or len(text)>3000 or len(text.encode('utf-16-le'))//2>3000:
            raise ValueError('Enter a nonempty text message of at most 3000 characters.')
        return text+'\n\nTo stop membership reminders, send /channelnotices_off.'

    @staticmethod
    def notice_text(target):
        name={'main':'Main Channel','backup':'Backup Channel','both':'Main and Backup Channels'}[target]
        return (f'Membership reminder: our latest check shows that you have not joined {name}. '
                'If you want help with your membership, please contact support. '
                'To stop these reminders, send /channelnotices_off.')

    async def send_notices(self,bot,target,ids,text=None):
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
                    await bot.send_message(chat_id=uid,text=text or self.notice_text(target),parse_mode=None)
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
                rows.append([B(label,callback_data='cma_list_'+target)])
        rows.append([B('My reminder settings',callback_data='cma_notice_settings')])
        rows.append([B('Broadcast Center',callback_data='admnav_broadcast'),B('Admin Home',callback_data='ab_home')])
        return M(rows)

    def missing_keyboard(self, target):
        from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M
        return M([[B('Send Custom Broadcast', callback_data='cma_compose_'+target)],
                  [B('Send Standard Reminder', callback_data='cma_preview_'+target)],
                  [B('Download Not Joined CSV', callback_data='cma_missingcsv_'+target)],
                  [B('Refresh', callback_data='cma_list_'+target), B('Back', callback_data='cma_center')],
                  [B('Broadcast Center',callback_data='admnav_broadcast')]])

    async def start_compose(self, message, context, target):
        from telegram import ForceReply
        # Switch away from the native paid/expired/other editor without touching its implementation.
        if callable(self.clear_admin_editor):
            self.clear_admin_editor(context)
        context.user_data.pop('cma_preview',None)
        context.user_data.pop('cma_compose',None)
        if not self.initialized or not self.enabled or not self.target_keys(target):
            await message.reply_text('Membership broadcast is not ready. Open /channelmembers.')
            return
        ids = await asyncio.to_thread(self.candidates,target)
        if not ids:
            await message.reply_text(self.target_label(target)+' — no eligible recipients right now.\n\n'+await asyncio.to_thread(self.eligibility_text,target), reply_markup=self.missing_keyboard(target))
            return
        prompt = await message.reply_text(
            f'{self.target_label(target)} — Custom broadcast\nEligible now: {len(ids)}\n'
            f'Maximum in this batch: {min(len(ids),self.notice_limit)}\n\n'
            'आता पाठवायचा स्वतःचा text message या prompt ला Reply करून पाठवा. '
            'Preview आणि Confirm Broadcast नंतरच पाठवला जाईल. '
            'Cancel: /cancelchannelbroadcast.',
            reply_markup=ForceReply())
        context.user_data['cma_compose']=(target,prompt.message_id,time.monotonic()+600)

    async def compose_reply(self,update,context):
        from telegram.ext import ApplicationHandlerStop
        from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M
        if not self.admin(update):
            return
        draft = context.user_data.get('cma_compose')
        m = update.effective_message
        if not draft or not m or not m.reply_to_message or m.reply_to_message.message_id != draft[1]:
            return  # never intercept replies to customers or another admin workflow
        target,_,deadline = draft
        if time.monotonic()>deadline:
            context.user_data.pop('cma_compose',None)
            await m.reply_text('Draft expired. Open /channelmembers again.')
            raise ApplicationHandlerStop
        try:
            text = self.custom_text(m.text)
        except ValueError as exc:
            await m.reply_text(str(exc)+' Reply again to the original prompt.')
            raise ApplicationHandlerStop
        context.user_data.pop('cma_compose',None)
        ids = await asyncio.to_thread(self.candidates,target)
        if not ids or not self.enabled:
            await m.reply_text('No eligible opted-in recipients remain.',reply_markup=self.missing_keyboard(target))
            raise ApplicationHandlerStop
        token=secrets.token_hex(8)
        context.user_data['cma_preview']=(token,target,ids[:self.notice_limit],time.monotonic()+600,text)
        await m.reply_text(f'PREVIEW — {self.target_label(target)}\nEligible: {len(ids)}\n'
                           f'This batch: {min(len(ids),self.notice_limit)}\n\n'+text,
                           reply_markup=M([[B('Confirm Broadcast',callback_data='cma_send_'+token)],
                                           [B('Cancel',callback_data='cma_center')]]),parse_mode=None)
        raise ApplicationHandlerStop

    async def cancel_compose(self,update,context):
        from telegram.ext import ApplicationHandlerStop
        if self.admin(update):
            context.user_data.pop('cma_preview',None)
            context.user_data.pop('cma_compose',None)
            await update.effective_message.reply_text('Channel broadcast draft cancelled.')
        raise ApplicationHandlerStop

    async def on_command(self,update,context):
        from telegram.ext import ApplicationHandlerStop
        if not self.admin(update):
            raise ApplicationHandlerStop
        context.user_data.pop('cma_preview',None)
        context.user_data.pop('cma_compose',None)
        await update.effective_message.reply_text(await asyncio.to_thread(self.report),reply_markup=self.keyboard())
        raise ApplicationHandlerStop

    def preference_status(self, uid):
        with self.db() as c:
            row=c.execute('SELECT enabled FROM channel_notice_preferences WHERE user_id=?',(uid,)).fetchone()
        return 'Not selected (OFF)' if row is None else ('ON' if row[0]==1 else 'OFF')

    def preference_keyboard(self):
        from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M
        return M([[B('Enable membership reminders',callback_data='cma_notice_on')],
                  [B('Disable membership reminders',callback_data='cma_notice_off')]])

    async def preference(self,update,context):
        from telegram.ext import ApplicationHandlerStop
        if self.private(update) and update.effective_user and not update.effective_user.is_bot:
            msg=update.effective_message
            cmd=(msg.text or '').strip().split()[0].split('@')[0].lower() if (msg.text or '').strip() else ''
            if cmd not in ('/channelnotices','/channelnotices_on','/channelnotices_off'):
                return
            if not self.initialized:
                await msg.reply_text('Membership notice preferences are unavailable. Please contact support.')
                raise ApplicationHandlerStop
            uid=int(update.effective_user.id)
            try:
                if cmd!='/channelnotices':
                    await asyncio.to_thread(self.set_preference,uid,cmd=='/channelnotices_on')
                status=await asyncio.to_thread(self.preference_status,uid)
                await msg.reply_text('Your membership reminders: '+status+'\nThis changes only your own account. You can disable reminders at any time.',reply_markup=self.preference_keyboard())
            except Exception as exc:
                LOG.warning('Notice preference operation failed: %s',safe_error(exc))
                await msg.reply_text('Could not update/read your reminder settings. Please try again later.')
        raise ApplicationHandlerStop

    async def preference_callback(self,update,context):
        from telegram.ext import ApplicationHandlerStop
        q=update.callback_query
        u=update.effective_user
        if not self.private(update) or not u or u.is_bot:
            await q.answer('Open the bot in a private chat.',show_alert=True)
            raise ApplicationHandlerStop
        if not self.initialized:
            await q.answer('Reminder settings are unavailable.',show_alert=True)
            raise ApplicationHandlerStop
        await q.answer()
        try:
            if q.data in ('cma_notice_on','cma_notice_off'):
                await asyncio.to_thread(self.set_preference,int(u.id),q.data=='cma_notice_on')
            status=await asyncio.to_thread(self.preference_status,int(u.id))
            await q.message.reply_text('Your membership reminders: '+status+'\nThis applies to your account only.',reply_markup=self.preference_keyboard())
        except Exception as exc:
            LOG.warning('Notice preference callback failed: %s',safe_error(exc))
            await q.message.reply_text('Could not update/read your reminder settings. Please try again later.')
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
            context.user_data.pop('cma_compose',None)
            await self.edit(q,await asyncio.to_thread(self.report),reply_markup=self.keyboard())
        elif action=='cma_scan':
            await self.edit(q,'Checking a small batch...',reply_markup=self.keyboard())
            n,detail=await self.scan_result(context.bot)
            await self.edit(q,f'Checks attempted: {n}\n{detail}\n\n'+await asyncio.to_thread(self.report),reply_markup=self.keyboard())
        elif action=='cma_csv':
            payload=io.BytesIO(await asyncio.to_thread(self.csv_bytes)); payload.name='channel_membership.csv'
            await context.bot.send_document(chat_id=self.admin_id,document=payload)
        elif action.startswith('cma_list_'):
            target=action.removeprefix('cma_list_')
            context.user_data.pop('cma_compose',None)
            context.user_data.pop('cma_preview',None)
            if not self.target_keys(target):
                await self.edit(q,'Channel not configured.',reply_markup=self.keyboard())
            else:
                await self.edit(q,await asyncio.to_thread(self.missing_report,target),
                                reply_markup=self.missing_keyboard(target))
        elif action.startswith('cma_missingcsv_'):
            target=action.removeprefix('cma_missingcsv_')
            if self.target_keys(target):
                payload=io.BytesIO(await asyncio.to_thread(self.missing_csv,target))
                payload.name=f'{target}_not_joined.csv'
                await context.bot.send_document(chat_id=self.admin_id,document=payload)
        elif action.startswith('cma_compose_'):
            await self.start_compose(q.message,context,action.removeprefix('cma_compose_'))
        elif action.startswith('cma_preview_'):
            target=action.removeprefix('cma_preview_')
            ids=await asyncio.to_thread(self.candidates,target)
            if not ids or not self.enabled:
                await self.edit(q,await asyncio.to_thread(self.eligibility_text,target),reply_markup=self.missing_keyboard(target))
            else:
                token=secrets.token_hex(8)
                context.user_data['cma_preview']=(token,target,ids[:self.notice_limit],time.monotonic()+600,self.notice_text(target))
                await self.edit(q,f'Eligible: {len(ids)}\nThis batch: {min(len(ids),self.notice_limit)}\n\n'+self.notice_text(target),
                    reply_markup=M([[B('Confirm reminder',callback_data='cma_send_'+token)],[B('Cancel',callback_data='cma_center')]]))
        elif action.startswith('cma_send_'):
            data=context.user_data.get('cma_preview')
            if not data or data[0]!=action.removeprefix('cma_send_') or time.monotonic()>data[3]:
                await self.edit(q,'Preview expired. Please create a new preview.',reply_markup=self.keyboard())
            else:
                context.user_data.pop('cma_preview',None)
                if self.send_lock.locked():
                    await self.edit(q,'A membership broadcast is already running. Try again after it completes.',reply_markup=self.keyboard())
                else:
                    await self.edit(q,'Confirmed. Verifying memberships before sending...')
                    # PTB owns the task and waits on it at shutdown; polling
                    # remains responsive during a bounded notice batch.
                    async def finish():
                        try:
                            sent,failed,skipped=await self.send_notices(context.bot,data[1],data[2],data[4] if len(data)>4 else None)
                            await self.edit(q,f'Sent: {sent}\nFailed: {failed}\nSkipped / not attempted: {skipped}',reply_markup=self.keyboard())
                        except Exception:
                            LOG.exception('Manual membership broadcast failed')
                            await q.message.reply_text('Broadcast interrupted. Some messages may have been sent. Check the logs; cooldown prevents immediate duplicate attempts.')
                    context.application.create_task(finish(),update=update)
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

    async def leave_compose_on_navigation(self, update, context):
        """Release this editor when admin switches to a different menu or command."""
        if not self.admin(update):
            return
        q=getattr(update,'callback_query',None)
        if q and str(q.data or '').startswith('cma_'):
            return  # dedicated callback validates and consumes its own state
        context.user_data.pop('cma_compose',None)
        context.user_data.pop('cma_preview',None)

    def install(self,app,*,clear_admin_editor=None):
        from telegram.ext import CallbackQueryHandler, ChatMemberHandler, CommandHandler, MessageHandler, filters
        self.clear_admin_editor=clear_admin_editor
        # Observe navigation before dedicated membership handlers; do not stop it.
        app.add_handler(CallbackQueryHandler(self.leave_compose_on_navigation),group=-31)
        app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.COMMAND,self.leave_compose_on_navigation),group=-31)
        app.add_handler(CommandHandler('channelmembers',self.on_command),group=-30)
        app.add_handler(CommandHandler(['channelnotices','channelnotices_on','channelnotices_off'],self.preference),group=-30)
        # Telegram code-formatted / pasted text may have no BOT_COMMAND entity.
        # Match exact private-chat text as a fallback, never arbitrary content.
        app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.TEXT & filters.Regex(NOTICE_COMMAND_PATTERN),self.preference),group=-30)
        app.add_handler(CallbackQueryHandler(self.preference_callback,pattern=r'^cma_notice_(settings|on|off)$'),group=-30)
        app.add_handler(CommandHandler('cancelchannelbroadcast',self.cancel_compose),group=-30)
        app.add_handler(MessageHandler(filters.ChatType.PRIVATE & filters.REPLY & filters.TEXT & ~filters.COMMAND,self.compose_reply),group=-30)
        app.add_handler(CallbackQueryHandler(self.callback,pattern=r'^cma_(center|retry|scan|csv|(preview|list|compose|missingcsv)_(main|backup|both)|send_[a-f0-9]{16})$'),group=-30)
        app.add_handler(ChatMemberHandler(self.event,ChatMemberHandler.CHAT_MEMBER),group=-30)
        LOG.info('Channel membership handlers installed: /channelmembers, cma_*')
        try:
            self.left_group_notice.install(app)
        except Exception as exc:
            LOG.warning('V35 group notice handlers unavailable: %s',type(exc).__name__)
        if self.enabled and app.job_queue:
            app.job_queue.run_custom(
                self.tick, name='main_backup_membership_audit',
                job_kwargs={'trigger':'cron','hour':'*','minute':self.scan_minute,'second':0,
                            'timezone':'Asia/Kolkata','max_instances':1,'coalesce':True,
                            'misfire_grace_time':300,'id':'main_backup_membership_audit','replace_existing':True},
            )
            LOG.info('Main/Backup membership scan scheduled hourly at HH:%02d IST',self.scan_minute)
