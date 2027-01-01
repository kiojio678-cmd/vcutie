"""Prospective access enforcement for configured lifetime and excluded paid chats.
No membership observation creates an entitlement. Historical unknowns are review-only.
Uses existing local database, entitlements, grant and demo tables; never changes payments.
"""
from __future__ import annotations
import asyncio
import logging
import re
from datetime import datetime, time, timedelta, timezone
from collections import Counter
from zoneinfo import ZoneInfo

LOG = logging.getLogger(__name__)
UTC = timezone.utc
IST = ZoneInfo('Asia/Kolkata')
DAILY_TIME = time(3, 0, tzinfo=IST)
DAILY_KEY = 'lifetime_audit_last_start_ist'


def now_ist():
    return datetime.now(IST)


LOOKUP_RETRY = timedelta(hours=1)
# Only this machine-written prefix schedules a retry, and only for historical
# probes. A Telegram join event replaces the detail and is never delayed.
UNRESOLVED_ID = 'Unresolved ID | '
ID_ERRORS = frozenset({
    'participant_id_invalid', 'user_id_invalid', 'user_not_found',
    'member_not_found', 'user_not_participant',
})


def error_description(exc):
    """Keep Telegram's reason, never a request URL, token or DB exception text."""
    kind = type(exc).__name__
    if kind not in ('BadRequest', 'Forbidden'):
        return kind
    text = ' '.join(str(exc).split())
    text = re.sub(r'(?i)(?:https?://|tg://|t\.me/)\S+', '[link]', text)
    text = re.sub(r'(?i)(?:bot)?\d{5,}:[\w-]{10,}', '[redacted]', text)
    text = re.sub(r'(?i)\b(?:bearer\s+|(?:\w*token|password|secret)\s*[:=]\s*)\S+', '[redacted]', text)
    return f'{kind}: {text[:120]}' if text else kind


def unresolved_id(exc):
    if type(exc).__name__ != 'BadRequest':
        return None
    msg = str(exc).strip().lower().removeprefix('bad request:').strip()
    key = '_'.join(msg.rstrip('.').split())
    return key if key in ID_ERRORS else None


def stamp():
    return datetime.now(UTC).isoformat()


def dt(value):
    if not value:
        return None
    try:
        t = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return t.replace(tzinfo=UTC) if t.tzinfo is None else t.astimezone(UTC)
    except (ValueError, TypeError):
        return None


def role(member):
    value = getattr(member, 'status', '')
    return str(getattr(value, 'value', value)).lower()


def membership(member):
    r = role(member)
    if r in ('member', 'administrator', 'creator', 'owner'):
        return True
    if r == 'restricted':
        return bool(getattr(member, 'is_member', False))
    if r in ('left', 'kicked', 'banned'):
        return False
    return None


class LifetimeAccessAudit:
    def __init__(self, api):
        self.api = api
        self.db = api['db']
        self.lock = asyncio.Lock()
        self.ready = False
        self.last_error = ''

    def targets(self):
        # Never treat a separate lifetime product as an ordinary 150/300 plan.
        groups = self.api['LIFETIME_PRODUCT_CHAT']
        counts = Counter(int(v) for v in groups.values() if int(v) < 0)
        special = set(self.api['_validity100_ids']())
        registry = {int(r[0]): (int(r[1]), str(r[2])) for r in self.api['_access_chat_rows'](True)}
        reserved = set(self.api['_env_paid_reserved_ids']()) - set(counts)
        # Subtracting lifetime IDs must not hide a collision with another feature.
        for key in ('GROUP_CHAT_ID','PREMIUM_MAIN_CHAT_ID','MAIN_CHANNEL_ID','SUB_GROUP_ID','JOIN_REQUEST_DM_CHAT_ID'):
            reserved.add(int(self.api.get(key,0) or 0))
        # Public channels, storage/demo-only chats and 100-day groups are not lifetime products.
        for key in ('DEMO_STORAGE_GROUP_ID','DEMO_STORAGE_CHANNEL_ID','DEMO_MANUAL_POST_GROUP_ID','INDIAN_MASALA_CHAT_ID','BACKUP_CHAT_ID','BACKUP_GROUP_ID','BACKUP_CHANNEL_ID'):
            import os
            try:
                reserved.add(int(os.getenv(key, '0') or 0))
            except ValueError:
                pass
        demos = set(self.api['LIFETIME_DEMO_MANAGER'].chat_to_product)
        result = {}
        for product, raw in groups.items():
            cid = int(raw)
            if cid <= -1000000000 and counts[cid] == 1 and cid not in special and cid not in registry and cid not in reserved:
                result[cid] = ('lifetime', str(product), 'Lifetime: ' + str(product))
        # Older source explicitly excluded two ordinary paid slots from its audit.
        # Monitor only active, registered paid slots; never infer scope from a name.
        regular_ids = {-1003978521885, -1004328296184} | set(self.api.get("ACCESS_AUDIT_EXCLUDED_CHAT_IDS", ()))
        cfg, errors = self.api['_env_paid_chat_config']()
        for key in ('PAID_BUNDLE_MOM_CHAT_ID', 'PAID_BUNDLE_ALBUM_CHAT_ID'):
            if key in cfg and key not in errors:
                regular_ids.add(int(cfg[key][0]))
        for cid in regular_ids & registry.keys():
            scope, title = registry[cid]
            if scope in (150, 300) and cid not in counts and cid not in special and cid not in reserved and cid not in demos:
                result[cid] = ('regular', scope, title)
        return result

    def initialize(self):
        c = self.db()
        try:
            c.execute('''CREATE TABLE IF NOT EXISTS lifetime_audit_chats(
                chat_id INTEGER PRIMARY KEY, cutover TEXT NOT NULL,
                scan_cursor INTEGER NOT NULL DEFAULT 0)''')
            c.execute('''CREATE TABLE IF NOT EXISTS lifetime_audit_members(
                chat_id INTEGER NOT NULL,user_id INTEGER NOT NULL,
                joined_event_at TEXT,event_at TEXT,checked_at TEXT,
                state TEXT NOT NULL,detail TEXT NOT NULL DEFAULT '',last_removed_at TEXT,
                PRIMARY KEY(chat_id,user_id))''')
            c.execute('CREATE INDEX IF NOT EXISTS ix_lifetime_audit_due ON lifetime_audit_members(chat_id,state,checked_at)')
            c.commit()
        finally:
            c.close()
        self.refresh_targets()
        self.ready = True

    def refresh_targets(self, family=None):
        groups = self.targets()
        if family is not None:
            groups = {cid: target for cid,target in groups.items() if target[0] == family}
        if not groups:
            return groups
        c = self.db()
        try:
            for cid in groups:
                c.execute('INSERT OR IGNORE INTO lifetime_audit_chats(chat_id,cutover) VALUES(?,?)',(cid,stamp()))
            c.commit()
        finally:
            c.close()
        return groups

    def claim_daily_run(self):
        """At most one automatic start per IST date on the shared local DB.

        Record the attempt before any Telegram action, even if the service
        restarts halfway through. Manual read-only scans never use this key.
        """
        now = now_ist()
        if now.time() < DAILY_TIME.replace(tzinfo=None):
            return False
        c = self.db()
        try:
            result = c.execute('''INSERT INTO bot_settings(key,value) VALUES(?,?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value
                WHERE substr(bot_settings.value,1,10) < substr(excluded.value,1,10)''',
                (DAILY_KEY, now.strftime('%Y-%m-%d %H:%M')))
            claimed = result.rowcount == 1
            c.commit()
            return claimed
        finally:
            c.close()

    def cutoff(self, cid):
        c = self.db()
        try:
            row = c.execute('SELECT cutover FROM lifetime_audit_chats WHERE chat_id=?',(cid,)).fetchone()
            return dt(row[0]) if row else None
        finally:
            c.close()

    def classify(self, uid, cid, target):
        """Return status/detail, not a Telegram operation. Exceptions => review by caller."""
        family, key, _ = target
        now = datetime.now(UTC)
        cutover = self.cutoff(cid)
        if not cutover:
            return 'review', 'No reliable cutover'
        # Explicit Admin access always protects removal for this exact chat.
        if self.api['_mg_active'](uid,cid):
            return 'manual', 'Active independent manual access'
        c = self.db()
        try:
            if c.execute('SELECT 1 FROM manual_access_grants WHERE user_id=? AND chat_id=? AND active=1',(uid,cid)).fetchone():
                return 'manual', 'Existing recorded manual access'
            if family == 'lifetime':
                ent = c.execute('SELECT status FROM lifetime_entitlements WHERE user_id=? AND product_code=?',(uid,key)).fetchone()
                if ent and ent[0] == 'active':
                    return 'paid', 'Exact lifetime entitlement'
                # A pre-existing registry entry is grandfathered, but never overrides an explicit revoke.
                old = c.execute('SELECT first_seen_at FROM lifetime_permanent_members WHERE user_id=? AND chat_id=?',(uid,cid)).fetchone()
                if not ent and old and dt(old[0]) and dt(old[0]) < cutover:
                    return 'legacy', 'Previously recorded lifetime member'
                trial = c.execute('SELECT state,invite_expires_at,ends_at FROM lifetime_product_demos WHERE user_id=? AND chat_id=?',(uid,cid)).fetchone()
                if trial:
                    if trial[0] == 'active' and dt(trial[2]) and dt(trial[2]) > now:
                        return 'demo', 'Active timed demo'
                    if trial[0] == 'approved' and dt(trial[1]) and dt(trial[1]) > now:
                        return 'demo', 'Verified trial approval awaiting join observation'
                if ent and ent[0] not in ('revoked','cancelled'):
                    return 'review', 'Unexpected entitlement state'
                # Payment approval and entitlement insertion are separate in the original code.
                # Protect approved matching payments with missing entitlements for manual repair.
                if not ent:
                    pays = c.execute("SELECT plan_code,status,created_at FROM lifetime_payments WHERE user_id=? AND status IN ('approved','pending')",(uid,)).fetchall()
                    for plan,status,created in pays:
                        products = self.api['LIFETIME_PLAN_CONFIG'].get(str(plan),{}).get('products',())
                        if key in products and (status == 'approved' or (dt(created) and dt(created) > now-timedelta(minutes=15))):
                            return 'review', 'Matching payment needs verification/reconciliation'
                return 'unauthorized', 'No active entitlement for this exact group'
        finally:
            c.close()
        category, detail = self.api['_access_audit_classify'](uid,cid,key)
        if category in ('authorized','demo','paid_sync_grace','expired_grace','review'):
            return ('paid' if category=='authorized' else 'demo' if category=='demo' else 'review'),detail
        if category in ('no_record','wrong_plan','revoked','expired_eligible'):
            return 'unauthorized',detail
        return 'review',detail

    def protection(self, cid, uid):
        """Hook for old BBC/Album demo manager; None leaves non-target groups untouched."""
        try:
            t = self.targets().get(int(cid))
            if not t or t[0] != 'lifetime':
                return None
            return self.classify(int(uid),int(cid),t)[0]
        except Exception:
            return 'review'  # Never remove or promote access on a failed lookup.

    def record_event(self, cm):
        cid = int(cm.chat.id)
        if cid not in self.targets():
            return
        if self.cutoff(cid) is None:
            self.refresh_targets()
        uid = int(cm.new_chat_member.user.id)
        old, new = membership(cm.old_chat_member), membership(cm.new_chat_member)
        if uid <= 0 or getattr(cm.new_chat_member.user,'is_bot',False) or new is None or old is None or old == new:
            return
        event = dt(getattr(cm,"date",None))
        if event is None:
            return  # No trustworthy join timestamp; do not schedule a destructive action.
        c = self.db()
        try:
            previous = c.execute('SELECT event_at FROM lifetime_audit_members WHERE chat_id=? AND user_id=?',(cid,uid)).fetchone()
            if previous and dt(previous[0]) and event <= dt(previous[0]):
                return
            joined = event.isoformat() if new else None
            c.execute('''INSERT INTO lifetime_audit_members(chat_id,user_id,joined_event_at,event_at,checked_at,state,detail)
                VALUES(?,?,?,?,NULL,?,?) ON CONFLICT(chat_id,user_id) DO UPDATE SET
                joined_event_at=excluded.joined_event_at,event_at=excluded.event_at,checked_at=NULL,state=excluded.state,detail=excluded.detail''',
                (cid,uid,joined,event.isoformat(),'pending' if new else 'left','Telegram membership event'))
            c.commit()
        finally:
            c.close()

    def save_result(self,cid,uid,state,detail,*,event_version=None,store=True):
        c=self.db()
        try:
            if not store:
                return
            # A newer join/leave during an API request must not be overwritten.
            if event_version is not None:
                c.execute('UPDATE lifetime_audit_members SET state=?,detail=?,checked_at=? WHERE chat_id=? AND user_id=? AND event_at=?',
                          (state,detail[:200],stamp(),cid,uid,event_version))
            else:
                c.execute('''INSERT INTO lifetime_audit_members(chat_id,user_id,checked_at,state,detail) VALUES(?,?,?,?,?)
                    ON CONFLICT(chat_id,user_id) DO UPDATE SET checked_at=excluded.checked_at,state=excluded.state,detail=excluded.detail
                    WHERE lifetime_audit_members.event_at IS NULL''',(cid,uid,stamp(),state,detail[:200]))
            if state=='removed':
                c.execute('UPDATE lifetime_audit_members SET last_removed_at=? WHERE chat_id=? AND user_id=?',(stamp(),cid,uid))
            c.commit()
        finally:
            c.close()

    def row(self,cid,uid):
        c=self.db()
        try:
            return c.execute('SELECT joined_event_at,event_at,state FROM lifetime_audit_members WHERE chat_id=? AND user_id=?',(cid,uid)).fetchone()
        finally:
            c.close()

    def auto_enabled(self):
        return str(self.api['get_setting']('lifetime_audit_auto_remove','1')).lower() in ('1','true','yes','on') and bool(self.api['_access_audit_auto_remove_enabled']())

    def _failure(self, cid, uid, step, exc, family):
        reason = error_description(exc)
        detail = f'{step} | {reason}'
        self.last_error = f'chat={cid} user={uid} {detail}'
        LOG.warning('Access audit failed family=%s chat=%s user=%s step=%s: %s',
                    family, cid, uid, step, reason)
        return detail

    async def check(self,bot,cid,uid,target,*,allow_remove=True,lookup_counts=None):
        row=self.row(cid,uid)
        version=row[1] if row else None
        step='getChatMember(user)'
        try:
            live=await bot.get_chat_member(cid,uid)
            step='membership'
            present=membership(live)
            if present is not True:
                if row and row[2]=='removed' and present is False:
                    return
                self.save_result(cid,uid,'left' if present is False else 'review','Not in group' if present is False else 'Unknown Telegram membership',event_version=version,store=bool(row) or present is None)
                return
            if role(live) in ('administrator','creator','owner') or getattr(live.user,'is_bot',False) or uid==int(self.api['ADMIN_CHAT_ID']):
                self.save_result(cid,uid,'admin','Admin or bot protected',event_version=version)
                return
            step='classify'
            state,detail=await asyncio.to_thread(self.classify,uid,cid,target)
            cutoff=self.cutoff(cid)
            new_join=bool(row and dt(row[0]) and cutoff and dt(row[0])>=cutoff)
            if state=='unauthorized' and not new_join:
                state,detail='review','Historical/unknown join date: '+detail
            if state=='unauthorized' and allow_remove and self.auto_enabled() and not self.api['is_maintenance']():
                # Give a fresh join 30 seconds for payment/demo events to settle.
                if (datetime.now(UTC)-dt(row[0])).total_seconds() >= 30:
                    if target[0]=='regular':
                        step='database.sync'
                        await asyncio.to_thread(self.api['DATABASE'].sync)
                    # Confirm bot can remove and live member is still non-admin.
                    step='getChatMember(bot recheck)'
                    me=await bot.get_chat_member(cid,bot.id)
                    step='getChatMember(user recheck)'
                    live=await bot.get_chat_member(cid,uid)
                    step='eligibility recheck'
                    fresh=self.row(cid,uid)
                    if (role(me) in ('administrator','creator','owner') and (role(me) in ('creator','owner') or getattr(me,'can_restrict_members',False))
                        and membership(live) is True and role(live) not in ('administrator','creator','owner')
                        and not getattr(live.user,'is_bot',False) and fresh and fresh[1]==version and self.targets().get(cid)==target):
                        last,detail2=await asyncio.to_thread(self.classify,uid,cid,target)
                        if last=='unauthorized' and self.auto_enabled() and not self.api['is_maintenance']() and (self.row(cid,uid) or (None,None))[1]==version:
                            # Kick only this group. Allow a future properly authorized join.
                            step='banChatMember'
                            await bot.ban_chat_member(cid,uid)
                            try:
                                await bot.unban_chat_member(cid,uid,only_if_banned=True)
                                state,detail='removed','Unauthorized new join removed; rejoin requires authorization'
                            except Exception as exc:
                                issue=self._failure(cid,uid,'unbanChatMember',exc,target[0])
                                state,detail='removed','Removed; unban needs Admin review | '+issue
                        else:
                            state,detail=last,detail2
            step='save_result'
            self.save_result(cid,uid,state,detail,event_version=version)
        except Exception as exc:
            # A historical ID may be unknown to this bot. It is NOT proof of
            # absence. Keep live join, chat/permission and moderation errors visible.
            key = unresolved_id(exc) if step=='getChatMember(user)' and version is None else None
            if key:
                detail = f'{UNRESOLVED_ID}{step} | BadRequest: {key}'
                if lookup_counts is not None:
                    lookup_counts[key] += 1
                else:
                    LOG.info('Access audit family=%s chat=%s user=%s %s',target[0],cid,uid,detail)
            else:
                detail = self._failure(cid,uid,step,exc,target[0])
            self.save_result(cid,uid,'review',detail,event_version=version)

    def candidates(self,cid,limit=25,*,daily=False):
        c=self.db()
        try:
            # First re-check witnessed joins; then rotate through known IDs to audit historical membership.
            # Once daily, include every outstanding join so the old 10/minute
            # batch size cannot leave new arrivals queued for days.
            join_limit = -1 if daily else limit
            due=c.execute('''SELECT user_id FROM lifetime_audit_members WHERE chat_id=? AND joined_event_at IS NOT NULL
                AND state NOT IN ('left','removed') ORDER BY CASE WHEN checked_at IS NULL THEN 0 ELSE 1 END,checked_at LIMIT ?''',(cid,join_limit)).fetchall()
            cursor=c.execute('SELECT scan_cursor FROM lifetime_audit_chats WHERE chat_id=?',(cid,)).fetchone()[0]
            retry_cutoff=(datetime.now(UTC)-LOOKUP_RETRY).isoformat()
            known=c.execute('''SELECT k.user_id FROM (SELECT user_id FROM users UNION SELECT user_id FROM group_members
                 UNION SELECT user_id FROM lifetime_entitlements UNION SELECT user_id FROM lifetime_permanent_members
                 UNION SELECT user_id FROM manual_group_validity UNION SELECT user_id FROM manual_access_grants
                 UNION SELECT user_id FROM lifetime_product_demos UNION SELECT user_id FROM lifetime_perm_scan) AS k
                 WHERE k.user_id>? AND NOT EXISTS (
                   SELECT 1 FROM lifetime_audit_members AS m WHERE m.chat_id=? AND m.user_id=k.user_id
                   AND m.event_at IS NULL AND m.state='review' AND m.detail LIKE ? AND m.checked_at>?
                 ) ORDER BY k.user_id LIMIT ?''',
                 (int(cursor),cid,UNRESOLVED_ID+'%',retry_cutoff,max(1,limit//2))).fetchall()
            c.execute('UPDATE lifetime_audit_chats SET scan_cursor=? WHERE chat_id=?',(int(known[-1][0]) if known else 0,cid))
            c.commit()
            return list(dict.fromkeys(int(r[0]) for r in due+known if int(r[0])>0))
        finally:
            c.close()

    async def run(self,bot,*,allow_remove=True,limit=10,family=None):
        # Automatic jobs have disjoint targets. A manual request uses both
        # families with allow_remove=False, independently of the daily clock.
        daily = family == 'lifetime'
        if self.lock.locked() and not daily:
            return False
        async with self.lock:
            try:
                if daily and not await asyncio.to_thread(self.claim_daily_run):
                    return False
                groups=await asyncio.to_thread(self.refresh_targets,family)
                checked = skipped = 0
                for cid,target in groups.items():
                    try:
                        me=await bot.get_chat_member(cid,bot.id)
                        if role(me) not in ('administrator','creator','owner'):
                            self.last_error=f'Bot not Admin: {cid}'
                            skipped += 1
                            continue
                    except Exception as exc:
                        self._failure(cid,bot.id,'getChatMember(bot)',exc,target[0])
                        skipped += 1
                        continue
                    lookup_counts=Counter()
                    for uid in await asyncio.to_thread(self.candidates,cid,limit,daily=daily):
                        await self.check(bot,cid,uid,target,allow_remove=allow_remove,lookup_counts=lookup_counts)
                        checked += 1
                        await asyncio.sleep(.08)
                    if lookup_counts:
                        LOG.info('Access audit family=%s chat=%s getChatMember(user) BadRequest: %s; historical IDs kept for review',
                                 target[0],cid, ', '.join(f'{key}={n}' for key,n in sorted(lookup_counts.items())))
                if daily:
                    LOG.info('Lifetime daily audit finished groups=%d skipped=%d membership_checks=%d',
                             len(groups),skipped,checked)
                return True
            except Exception as exc:
                self.last_error=type(exc).__name__
                LOG.exception('Lifetime access audit failed; no further removals')
                return False

    def report(self):
        c=self.db()
        try:
            groups=self.targets()
            text=['LIFETIME & EXTRA PAID ACCESS AUDIT', 'Auto-remove: '+('ON' if self.auto_enabled() else 'OFF'), 'Maintenance: '+('ON (paused)' if self.api['is_maintenance']() else 'OFF'), 'Only confirmed new joins can be auto-removed. Historical unknowns are review-only.']
            text.append(f'Lifetime automatic scan daily at {DAILY_TIME:%H:%M} IST. Extra paid groups keep their existing schedule.')
            text.append('Last daily start (IST) — '+self.api['get_setting'](DAILY_KEY,'No run recorded'))
            for cid,(_,_,title) in groups.items():
                counts=dict(c.execute('SELECT state,COUNT(*) FROM lifetime_audit_members WHERE chat_id=? GROUP BY state',(cid,)).fetchall())
                removed=c.execute('SELECT COUNT(*) FROM lifetime_audit_members WHERE chat_id=? AND last_removed_at IS NOT NULL',(cid,)).fetchone()[0]
                text.append(f'\n{title[:65]} ({cid})\nPaid/legacy/manual: {sum(counts.get(s,0) for s in ("paid","legacy","manual"))} | Demo: {counts.get("demo",0)} | Review: {counts.get("review",0)} | Unauthorized: {counts.get("unauthorized",0)} | Removed: {removed} | Pending: {counts.get("pending",0)}')
            skipped=set(int(v) for v in self.api['LIFETIME_PRODUCT_CHAT'].values() if int(v)<0)-set(groups)
            if skipped:
                text.append('Lifetime configuration conflict; skipped IDs: '+', '.join(map(str,sorted(skipped))))
            text.append('\nKnown users and observed joins only; counts are not a full Telegram member export.')
            if self.last_error:
                text.append('Last issue: '+self.last_error[:180])
            for cid,uid,state,detail in c.execute("SELECT chat_id,user_id,state,detail FROM lifetime_audit_members WHERE state IN ('unauthorized','removed','review') ORDER BY checked_at DESC LIMIT 12").fetchall():
                if int(cid) in groups:
                    note = ' | '+detail[:140] if detail.startswith((UNRESOLVED_ID,'getChatMember(','banChatMember','Removed; unban')) else ''
                    text.append(f'{uid} | {cid} | {state}'+note)
            return '\n'.join(text)[:3900]
        finally:
            c.close()


def install_lifetime_access_audit(app,api):
    from telegram.ext import ChatMemberHandler, CommandHandler, CallbackQueryHandler, ApplicationHandlerStop
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    if app.bot_data.get('lifetime_access_audit_installed'):
        return
    audit=LifetimeAccessAudit(api)
    audit.initialize()
    # Existing demo manager may not create new permanent access merely from a member scan.
    api['LIFETIME_DEMO_MANAGER'].strict_access_check=audit.protection
    app.bot_data['lifetime_access_audit_installed']=True
    app.bot_data['lifetime_access_audit']=audit
    async def event(update,context):
        cm=getattr(update,'chat_member',None)
        if cm:
            try:
                await asyncio.to_thread(audit.record_event,cm)
            except Exception:
                LOG.exception('Lifetime join observation failed; existing handler continues')
    def allowed(update):
        return bool(update.effective_chat and update.effective_chat.type=='private' and update.effective_user and int(update.effective_user.id)==int(api['ADMIN_CHAT_ID']))
    def buttons():
        return InlineKeyboardMarkup([[InlineKeyboardButton('Refresh / scan',callback_data='laudit_scan')],[InlineKeyboardButton('Auto-remove ON',callback_data='laudit_on'),InlineKeyboardButton('Auto-remove OFF',callback_data='laudit_off')]])
    async def admin(update,context):
        q=getattr(update,'callback_query',None)
        if not allowed(update):
            if q: await q.answer('Admin only',show_alert=True)
            raise ApplicationHandlerStop
        action=(q.data.removeprefix('laudit_') if q else (context.args[0].lower() if context.args else 'report'))
        if q: await q.answer()
        if action in ('on','off'):
            api['set_setting']('lifetime_audit_auto_remove','1' if action=='on' else '0')
        if action=='scan':
            # Admin scan is non-destructive. Normal worker handles new joins separately.
            await update.effective_message.reply_text('Running a limited read-only membership scan.')
            if not await audit.run(context.bot,allow_remove=False,limit=20):
                await update.effective_message.reply_text('Scan busy or interrupted. Showing the saved report.')
        await update.effective_message.reply_text(await asyncio.to_thread(audit.report),reply_markup=buttons())
        raise ApplicationHandlerStop
    async def daily_worker(context):
        await audit.run(context.bot,family='lifetime')
    async def regular_worker(context):
        await audit.run(context.bot,family='regular')
    app.add_handler(ChatMemberHandler(event,ChatMemberHandler.CHAT_MEMBER),group=-18)
    app.add_handler(CommandHandler('lifetimeaudit',admin),group=-18)
    app.add_handler(CallbackQueryHandler(admin,pattern=r'^laudit_(report|scan|on|off)$'),group=-18)
    if app.job_queue:
        app.job_queue.run_daily(daily_worker, time=DAILY_TIME, name='lifetime_access_daily_ist',
                                job_kwargs={'max_instances':1,'coalesce':True,'misfire_grace_time':3600})
        # Restart after the scheduled time? Recover a missed run only once.
        now = now_ist()
        if (now.time() >= DAILY_TIME.replace(tzinfo=None)
                and api['get_setting'](DAILY_KEY,'')[:10] != now.date().isoformat()):
            app.job_queue.run_once(daily_worker,when=45,name='lifetime_access_missed_today')
        app.job_queue.run_repeating(regular_worker,interval=60,first=15,name='extra_paid_access_audit',
                                    job_kwargs={'max_instances':1,'coalesce':True})
        LOG.info('Lifetime automatic audit daily at %s IST. Extra paid audit scheduled separately.',DAILY_TIME.strftime('%H:%M'))
    else:
        LOG.warning('Lifetime audit: no JobQueue; automatic cleanup unavailable')
    LOG.info('Lifetime access audit registered (prospective removal only)')
