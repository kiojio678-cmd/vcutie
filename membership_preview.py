"""V37: private, admin-approved promotional preview catalogue.
Only explicitly requested, non-explicit preview posts; never paid access or DMs to leavers.
"""
import asyncio
import logging
import os
import re
import secrets
import time
from contextlib import closing
from datetime import datetime, timezone

LOG = logging.getLogger(__name__)
VERSION = 'V38'
TABLE = 'membership_preview_content'
# Existing purchase routes: eight public prices, plus eligible-only renewal.
PLAN_TAG = {'150':'MARATHI','300':'PREMIUM','649':'PREMIUM','499':'PREMIUM',
            '275':'ALBUM','289':'SINGLE289','399':'BBC','550':'COMBO550','750':'COMBO'}
# Combo purchases reuse the component catalogue. Optional existing combo-specific
# posts stay available only in their own combo. No change to paid entitlements.
PLAN_TAGS = {plan: (tag,) for plan, tag in PLAN_TAG.items()}
# Full premium and eligible renewal share Marathi plus other premium previews.
# These are preview mappings only; billing and validity remain in the host.
for _premium_plan in ('300', '649', '499'):
    PLAN_TAGS[_premium_plan] = ('MARATHI', 'PREMIUM')
PLAN_TAGS['550'] = ('ALBUM', 'BBC', 'COMBO550')
PLAN_TAGS['750'] = ('SINGLE289', 'ALBUM', 'BBC', 'COMBO')
ALLOWED = frozenset(PLAN_TAG.values()) | {'COMMON'}
CALLBACK_PLANS = {'plan_150':'150','plan_300':'300','getpremium_649':'649',
                  'sixmonth_new':'649','sixmonth_renew':'499',
                  'single289_payment':'289','lifeplan_album_275':'275',
                  'lifeplan_bbc_399':'399','lifeplan_combo_550':'550','lifeplan_combo_750':'750'}
START_PLANS = {'plan150':'150','plan300':'300','offer649':'649','renew499':'499',
               'single289':'289','album275':'275','bbc399':'399',
               'combo550':'550','combo750':'750'}
LIFETIME_CODE = {'275':'album_275','399':'bbc_399','550':'combo_550','750':'combo_750'}
STATE_KEY = '_membership_preview_v37'


def num(value, default=0):
    try: return int(value)
    except (ValueError, TypeError): return default


def yes(value):
    return str(value).strip().lower() in ('1','true','yes','on')


def tags_from(text):
    # Only posts explicitly reviewed/approved for promotional use are copied.
    tokens = set(re.findall(r'(?<![\w#])#([A-Z0-9_]+)\b', (text or '').upper()))
    return sorted(tokens & ALLOWED) if 'PREVIEW' in tokens else []


def kind_of(msg):
    if getattr(msg, 'video', None): return 'video'
    if getattr(msg, 'photo', None): return 'photo'
    if getattr(msg, 'text', None): return 'text'
    return ''



# History indexing is admin-only and reads metadata from the one configured channel.
HISTORY_BATCH = 200
HISTORY_RANGE_MAX = 500
MAX_MESSAGE_ID = 2147483646


class HistoryAccessError(RuntimeError):
    pass


def tag_only(text):
    return not re.sub(r'(?<![\w#])#[\w]+', '', text or '').strip()


def parse_resync(args):
    args = [str(a).strip() for a in args]
    if not args:
        return {'mode':'recent','before':0,'tag':None}
    if len(args)==2 and args[0].lower()=='before':
        before=num(args[1])
        if 1 < before <= MAX_MESSAGE_ID:
            return {'mode':'recent','before':before,'tag':None}
    tag=None
    if len(args)==3 and args[2].upper()=='APPROVED' and args[0].upper() in ALLOWED:
        tag=args[0].upper()
        args=[args[1]]
    if len(args)==1 and re.fullmatch(r'[0-9]+(?:-[0-9]+)?',args[0]):
        a,*rest=args[0].split('-'); lo=num(a); hi=num(rest[0]) if rest else lo
        if 1<=lo<=hi<=MAX_MESSAGE_ID and hi-lo+1<=HISTORY_RANGE_MAX:
            return {'mode':'range','lo':lo,'hi':hi,'tag':tag}
    raise ValueError('Use /previewresync, /previewresync 4-10, /previewresync before ID, or /previewresync MARATHI 4-10 APPROVED (max 500 IDs per range).')


def history_metadata(message):
    """No media bytes, forwards or sends. Only ID, approved tags and media kind."""
    mid=num(getattr(message,'id',0))
    if getattr(message,'action',None):
        return mid,'',[],False
    text=getattr(message,'raw_text',None) or getattr(message,'message',None) or ''
    if getattr(message,'video',None): kind='video'
    elif getattr(message,'photo',None): kind='photo'
    elif not getattr(message,'media',None) and text: kind='text'
    else: kind=''
    only=kind=='text' and tag_only(text)
    return mid,kind,tags_from(text) if kind and not only else [],only


async def read_history(chat, spec):
    from telethon import TelegramClient, utils
    from telethon.sessions import StringSession
    api_id=num(os.getenv('TELEGRAM_API_ID'))
    api_hash=os.getenv('TELEGRAM_API_HASH','').strip()
    session=os.getenv('PERSONAL_SESSION','').strip()
    if not api_id or not api_hash or not session:
        raise HistoryAccessError('Existing personal session/API credentials unavailable.')
    client=TelegramClient(StringSession(session),api_id,api_hash,
                          receive_updates=False, flood_sleep_threshold=0,
                          request_retries=0, connection_retries=1)
    try:
        await client.connect()
        if not await client.is_user_authorized():
            raise HistoryAccessError('Personal session is not authorized.')
        # Find only the configured channel in the account's existing dialogs.
        # Do not join a channel or read any unrelated message history.
        entity=None
        try:
            entity=await client.get_entity(chat)
        except ValueError:
            async for dialog in client.iter_dialogs(limit=1000):
                if dialog.id==chat:
                    entity=dialog.entity
                    break
        if (entity is None or utils.get_peer_id(entity)!=chat or
                not getattr(entity,'broadcast',False) or getattr(entity,'left',False)):
            raise HistoryAccessError('Personal account must already have access to the configured private storage channel.')
        if spec['mode']=='range':
            opts={'min_id':spec['lo']-1,'max_id':spec['hi']+1,
                  'limit':spec['hi']-spec['lo']+1}
        else:
            opts={'limit':HISTORY_BATCH+1,'offset_id':spec['before']}
        records=[]
        async for message in client.iter_messages(entity,**opts):
            record=history_metadata(message)
            if record[0]>0:
                records.append(record)
        more=spec['mode']=='recent' and len(records)>HISTORY_BATCH
        if more: records=records[:HISTORY_BATCH]
        return records, (min(r[0] for r in records) if more else None)
    finally:
        await client.disconnect()


def private_user(update):
    chat = getattr(update,'effective_chat',None)
    user = getattr(update,'effective_user',None)
    if not chat or not user or getattr(user,'is_bot',False): return None
    if str(getattr(chat.type,'value',chat.type)) != 'private': return None
    return user.id if int(chat.id)==int(user.id) and int(user.id)>0 else None


class Catalogue:
    def __init__(self, connect, admin_id, environ=None, forbidden=()):
        env = os.environ if environ is None else environ
        self.connect = connect
        self.admin_id = num(admin_id)
        self.chat = num(env.get('MEMBERSHIP_PREVIEW_STORAGE_ID'))
        self.enabled = yes(env.get('MEMBERSHIP_PREVIEW_ENABLED','0'))
        self.page_size = min(5,max(1,num(env.get('MEMBERSHIP_PREVIEW_BATCH'),3)))
        self.ready = False
        self.pause_until = 0.0
        self.last_issue = ''
        self.config_ok = self.chat < 0 and self.chat not in {num(x) for x in forbidden}
        self.sessions_ttl = 1800
        self.resync_busy = False
        self.history_pause_until = 0.0
        self.interface = None

    @property
    def active(self): return self.enabled and self.ready and self.config_ok

    def initialize(self):
        try:
            with closing(self.connect()) as c:
                c.execute('''CREATE TABLE IF NOT EXISTS membership_preview_content (
                    source_chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL,
                    plan_tag TEXT NOT NULL, media_kind TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL,
                    PRIMARY KEY(source_chat_id,message_id,plan_tag))''')
                c.execute('''CREATE INDEX IF NOT EXISTS membership_preview_lookup
                    ON membership_preview_content(source_chat_id,enabled,plan_tag,message_id)''')
                c.commit()
            self.ready = True
        except Exception as exc:
            self.last_issue = 'Schema: '+type(exc).__name__
            LOG.exception('V37 preview catalogue initialization failed; old bot features remain active')
        return self.ready

    def register(self, message_id, kind, tags):
        mid = num(message_id)
        if not self.config_ok or mid<=0: return
        tags = sorted(set(tags) & ALLOWED) if kind in ('photo','video','text') else []
        now = datetime.now(timezone.utc).isoformat()
        with closing(self.connect()) as c:
            c.execute('''UPDATE membership_preview_content SET enabled=0,updated_at=?
                         WHERE source_chat_id=? AND message_id=?''',(now,self.chat,mid))
            for tag in tags:
                c.execute('''INSERT INTO membership_preview_content
                   (source_chat_id,message_id,plan_tag,media_kind,enabled,updated_at)
                   VALUES(?,?,?,?,1,?) ON CONFLICT(source_chat_id,message_id,plan_tag)
                   DO UPDATE SET media_kind=excluded.media_kind,enabled=1,updated_at=excluded.updated_at''',
                   (self.chat,mid,tag,kind,now))
            c.commit()

    def rows(self, plan, before=None, limit=None):
        tags = PLAN_TAGS.get(plan)
        if not tags or not self.config_ok: return []
        limit = self.page_size+1 if limit is None else max(1,min(20,int(limit)))
        cursor = 9223372036854775807 if before is None else int(before)
        tags = (*tags, 'COMMON')
        placeholders = ','.join('?' for _ in tags)
        with closing(self.connect()) as c:
            return [int(r[0]) for r in c.execute(f'''SELECT DISTINCT message_id
                FROM membership_preview_content WHERE source_chat_id=? AND enabled=1
                AND plan_tag IN ({placeholders}) AND message_id<?
                ORDER BY message_id DESC LIMIT ?''',(self.chat,*tags,cursor,limit)).fetchall()]

    def counts(self):
        with closing(self.connect()) as c:
            return {str(r[0]):int(r[1]) for r in c.execute('''SELECT plan_tag,COUNT(*)
                FROM membership_preview_content WHERE source_chat_id=? AND enabled=1
                GROUP BY plan_tag''',(self.chat,)).fetchall()}

    def resync_records(self, records, spec):
        """Non-destructive import. Automatic mode never re-enables disabled rows.
        Explicit APPROVED range is an admin's publication approval of reviewed
        video/photo posts (not a substitute for checking the actual content).
        """
        stats=dict(scanned=0,added=0,existing=0,disabled=0,skipped=0,missing=0)
        seen=set(); now=datetime.now(timezone.utc).isoformat()
        if not self.active: raise RuntimeError('Preview disabled or storage/database not ready')
        with closing(self.connect()) as c:
            for mid,kind,tags,only in records:
                if mid<=0 or mid in seen: continue
                if spec['mode']=='range' and not spec['lo']<=mid<=spec['hi']: continue
                seen.add(mid); stats['scanned']+=1
                if only:
                    # Disable tag-only test messages; do not touch original posts.
                    c.execute('''UPDATE membership_preview_content SET enabled=0,updated_at=?
                                 WHERE source_chat_id=? AND message_id=? AND media_kind='text' AND enabled=1''',(now,self.chat,mid))
                    stats['skipped']+=1; continue
                manual=spec.get('tag')
                if manual:
                    tags=[manual] if kind in ('video','photo') else []
                if kind not in ('video','photo','text'): tags=[]
                tags=sorted(set(tags)&ALLOWED)
                if not tags:
                    stats['skipped']+=1; continue
                for tag in tags:
                    old=c.execute('''SELECT enabled FROM membership_preview_content
                         WHERE source_chat_id=? AND message_id=? AND plan_tag=?''',(self.chat,mid,tag)).fetchone()
                    if old is not None and int(old[0])==0 and not manual:
                        stats['disabled']+=1; continue
                    if old is not None and int(old[0])==1:
                        stats['existing']+=1; continue
                    if manual:
                        c.execute('''INSERT INTO membership_preview_content
                            (source_chat_id,message_id,plan_tag,media_kind,enabled,updated_at)
                            VALUES(?,?,?,?,1,?) ON CONFLICT(source_chat_id,message_id,plan_tag)
                            DO UPDATE SET media_kind=excluded.media_kind,enabled=1,updated_at=excluded.updated_at''',(self.chat,mid,tag,kind,now))
                    else:
                        c.execute('''INSERT INTO membership_preview_content
                            (source_chat_id,message_id,plan_tag,media_kind,enabled,updated_at)
                            VALUES(?,?,?,?,1,?) ON CONFLICT(source_chat_id,message_id,plan_tag) DO NOTHING''',(self.chat,mid,tag,kind,now))
                    stats['added']+=1
            c.commit()
        if spec['mode']=='range': stats['missing']=spec['hi']-spec['lo']+1-len(seen)
        return stats

    async def resync(self, bot, spec):
        if not self.active: return 'Preview disabled or storage/database not ready.'
        if time.monotonic()<self.history_pause_until:
            return 'Telegram history rate limit. Retry only after the pause expires.'
        if not all(os.getenv(k,'').strip() for k in ('TELEGRAM_API_ID','TELEGRAM_API_HASH','PERSONAL_SESSION')):
            return 'Existing PERSONAL_SESSION / TELEGRAM_API_ID / TELEGRAM_API_HASH required.'
        try:
            chat=await bot.get_chat(self.chat)
            member=await bot.get_chat_member(self.chat,bot.id)
            if (str(getattr(chat.type,'value',chat.type))!='channel' or
                str(getattr(member.status,'value',member.status)).lower() not in ('administrator','creator','owner')):
                return 'Storage check failed: bot must be admin in the configured channel.'
            records,cursor=await asyncio.wait_for(read_history(self.chat,spec),timeout=90)
            counts=await asyncio.to_thread(self.resync_records,records,spec)
            lines=[f'{VERSION} PREVIEW RESYNC',f'Scanned posts: {counts["scanned"]}',
                   f'New/re-enabled catalogue entries: {counts["added"]}',f'Already indexed: {counts["existing"]}',
                   f'Disabled entries preserved: {counts["disabled"]}',f'Skipped unapproved/unsupported/test posts: {counts["skipped"]}',
                   f'Missing/inaccessible IDs: {counts["missing"]}']
            totals=await asyncio.to_thread(self.counts)
            lines.extend(f'#{tag}: {totals.get(tag,0)}' for tag in sorted(ALLOWED))
            if cursor: lines.append(f'Older posts: /previewresync before {cursor}')
            lines.append('Catalogue only. No customer messages or channel posts changed.')
            return '\n'.join(lines)
        except Exception as exc:
            name=type(exc).__name__
            self.last_issue='Resync: '+name
            if name in ('FloodWaitError','FloodPremiumWaitError','RetryAfter'):
                seconds=getattr(exc,'seconds',getattr(exc,'retry_after',30))
                if hasattr(seconds,'total_seconds'): seconds=seconds.total_seconds()
                self.history_pause_until=time.monotonic()+max(1,num(seconds,30))
                return f'Telegram rate limit: retry after {max(1,num(seconds,30))} seconds.'
            if isinstance(exc,HistoryAccessError): return str(exc)
            LOG.warning('Preview resync failed: %s',name)
            return 'Resync unavailable: '+name+'. Check personal account access to storage, existing session, and Railway logs.'

    async def observe(self, update, context):
        # Only the configured channel's own posts/edits are indexed.
        if not self.active: return
        msg = getattr(update,'channel_post',None) or getattr(update,'edited_channel_post',None)
        if not msg or num(getattr(msg,'chat_id',0)) != self.chat: return
        if str(getattr(msg.chat.type,'value',msg.chat.type)) != 'channel': return
        try:
            text = getattr(msg,'caption',None) or getattr(msg,'text',None) or ''
            kind = kind_of(msg)
            tags = tags_from(text) if not (kind=='text' and tag_only(text)) else []
            await asyncio.to_thread(self.register,msg.message_id,kind,tags)
        except Exception as exc:
            self.last_issue = 'Index: '+type(exc).__name__
            LOG.warning('V37 preview index failed: %s',type(exc).__name__)

    async def send_page(self, context, uid, state):
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup
        if not self.active: return
        if time.monotonic() < self.pause_until:
            if self.interface and state.get('v38'):
                await self.interface.page_controls(context,uid,state,0,0,True,True)
            else:
                await context.bot.send_message(uid,'Preview temporarily busy. Please try again later.')
            return
        ids = await asyncio.to_thread(self.rows,state['plan'],state['before'])
        page = ids[:self.page_size]
        sent = skipped = 0
        for mid in page:
            try:
                await context.bot.copy_message(chat_id=uid,from_chat_id=self.chat,
                    message_id=mid,protect_content=True,read_timeout=15,write_timeout=15)
                sent += 1
            except Exception as exc:
                err = type(exc).__name__
                self.last_issue = 'Delivery: '+err
                if err == 'RetryAfter':
                    seconds = getattr(exc,'retry_after',30)
                    if hasattr(seconds,'total_seconds'): seconds = seconds.total_seconds()
                    self.pause_until = time.monotonic()+max(1,num(seconds,30))
                    break
                if err == 'Forbidden':
                    # User blocked the bot, or source permission failed. Do not retry.
                    return
                # No automatic retry of uncertain sends; admin can inspect source.
                skipped += 1
                LOG.warning('V37 preview copy failed: %s',err)
            state['before'] = mid
        remaining = await asyncio.to_thread(self.rows,state['plan'],state['before'],1)
        if self.interface and state.get('v38'):
            await self.interface.page_controls(context,uid,state,sent,skipped,remaining,time.monotonic()<self.pause_until)
            return
        buttons = []
        if remaining:
            buttons.append([InlineKeyboardButton('Watch more previews',callback_data='pv37_more_'+state['token'])])
        buttons.extend([[InlineKeyboardButton('Free demo',callback_data='menu_demo')],
                        [InlineKeyboardButton('Other membership plans',callback_data='menu_payment')]])
        message = f'Plan preview: {sent} sent.' if page else 'No more approved previews are available for this plan.'
        if skipped: message += f' {skipped} unavailable; skipped.'
        if time.monotonic()<self.pause_until: message += ' Telegram rate limit; try later.'
        message += '\nPayment and membership verification are unchanged.'
        await context.bot.send_message(uid,message,reply_markup=InlineKeyboardMarkup(buttons))

    async def selected(self, update, context, plan):
        uid = private_user(update)
        if not self.active or not uid or plan not in PLAN_TAG: return
        # Do not repeat the initial page for rapid accidental double-clicks.
        old = context.user_data.get(STATE_KEY)
        now = time.monotonic()
        if old and old['plan']==plan and now-old['created']<15: return
        if old and old.get('busy'): return
        state = {'plan':plan,'before':None,'token':secrets.token_hex(6),
                 'created':now,'last':now,'busy':True}
        context.user_data[STATE_KEY] = state
        try:
            await self.send_page(context,uid,state)
        finally:
            state['busy']=False

    async def more(self, update, context):
        from telegram.ext import ApplicationHandlerStop
        q = update.callback_query
        uid = private_user(update)
        state = context.user_data.get(STATE_KEY)
        if not uid or not self.active or not state or q.data!='pv37_more_'+state['token'] or time.monotonic()-state['created']>self.sessions_ttl:
            await q.answer('Preview expired. Select your plan again.',show_alert=True)
            raise ApplicationHandlerStop
        if self.interface and state.get('v38') and not self.interface.eligible(uid,state['plan']):
            await q.answer('This plan is not available for your account.',show_alert=True)
            raise ApplicationHandlerStop
        if state['busy'] or time.monotonic()-state['last']<2:
            await q.answer('Please wait before opening more previews.')
            raise ApplicationHandlerStop
        await q.answer()
        state['busy']=True
        state['last']=time.monotonic()
        try:
            await self.send_page(context,uid,state)
        except Exception as exc:
            self.last_issue = 'Preview page: '+type(exc).__name__
            LOG.warning('V37 preview page failed: %s',type(exc).__name__)
        finally:
            state['busy']=False
        raise ApplicationHandlerStop

    async def admin(self, update, context):
        from telegram.ext import ApplicationHandlerStop
        if not self.admin_id or private_user(update)!=self.admin_id:
            raise ApplicationHandlerStop
        msg=update.effective_message
        cmd=msg.text.split()[0].split('@')[0].lower()
        try:
            if cmd=='/previewresync':
                try: spec=parse_resync(context.args)
                except ValueError as exc:
                    await msg.reply_text(str(exc)); raise ApplicationHandlerStop
                if self.resync_busy:
                    await msg.reply_text('A preview resync is already running.'); raise ApplicationHandlerStop
                self.resync_busy=True
                async def work():
                    try:
                        report=await self.resync(context.bot,spec)
                        await msg.reply_text(report)
                    finally: self.resync_busy=False
                try:
                    await msg.reply_text('Reading configured storage metadata. No customer messages will be sent.')
                    context.application.create_task(work(),update=update)
                except BaseException:
                    self.resync_busy=False
                    raise
            elif cmd=='/previewremove':
                if not self.ready or not self.config_ok or len(context.args)!=1 or num(context.args[0])<=0:
                    await msg.reply_text('Use /previewremove MESSAGE_ID (storage catalogue only).')
                else:
                    await asyncio.to_thread(self.register,num(context.args[0]),'',[])
                    await msg.reply_text('Preview disabled in catalogue. Original storage post unchanged.')
            else:
                lines=[f'{VERSION} MEMBERSHIP PREVIEWS',f'Enabled: {self.enabled}',
                       f'Storage config: {"valid" if self.config_ok else "invalid / unset"}',
                       f'Database ready: {self.ready}',f'Batch: {self.page_size}']
                if self.config_ok and self.ready:
                    try:
                        ch=await context.bot.get_chat(self.chat)
                        cm=await context.bot.get_chat_member(self.chat,context.bot.id)
                        status=str(getattr(cm.status,'value',cm.status)).lower()
                        lines.append('Storage API: '+('ADMIN OK' if str(ch.type)=='channel' and status in ('administrator','creator','owner') else 'CHECK CHANNEL/ADMIN'))
                    except Exception as exc: lines.append('Storage API: '+type(exc).__name__)
                    counts=await asyncio.to_thread(self.counts)
                    lines.extend(f'#{tag}: {counts.get(tag,0)}' for tag in sorted(ALLOWED))
                lines.append('Resync: '+('running' if self.resync_busy else 'idle'))
                if self.last_issue: lines.append('Last issue: '+self.last_issue)
                await msg.reply_text('\n'.join(lines))
        except ApplicationHandlerStop:
            raise
        except Exception as exc:
            LOG.warning('V37 admin preview operation failed: %s',type(exc).__name__)
            await msg.reply_text('Preview operation unavailable: '+type(exc).__name__)
        raise ApplicationHandlerStop

    def install(self, app):
        from telegram import Update
        from telegram.ext import TypeHandler, CallbackQueryHandler, CommandHandler
        app.add_handler(TypeHandler(Update,self.observe),group=-41)
        # Run AFTER the existing private/global guards (group -1).
        # Registered before broad group-0 callback handlers.
        app.add_handler(CallbackQueryHandler(self.more,pattern=r'^pv37_more_[a-f0-9]{12}$'))
        app.add_handler(CommandHandler(['previewstatus','previewremove','previewresync'],self.admin))
        if self.interface: self.interface.install(app)


def bind(host):
    """Wrap only already-existing purchase entry points. Original handles all payment logic."""
    if host.get('_V37_PREVIEW') is not None: return host['_V37_PREVIEW']
    forbidden = [host.get('MAIN_CHANNEL_ID'),os.getenv('BACKUP_CHANNEL_ID'),
                 host.get('GROUP_CHAT_ID'),host.get('INDIAN_MASALA_CHAT_ID')]
    cat = Catalogue(host['db'],host.get('ADMIN_CHAT_ID'),forbidden=forbidden)
    host['_V37_PREVIEW']=cat
    def permitted(update, plan):
        uid=private_user(update)
        if not uid or not cat.active or host['is_bot_blocked'](uid) or host['is_maintenance'](): return False
        if plan=='649':
            return bool(host.get('SIXMONTH_ENABLED') and host['_sxm_new_eligible'](uid))
        if plan=='499':
            eligible=host.get('_sxm_had_full_combo')
            return bool(host.get('SIXMONTH_ENABLED') and callable(eligible) and eligible(uid))
        if plan=='289':
            return bool(host.get('SINGLE_289_ENABLED',False))
        if plan in LIFETIME_CODE:
            cfg=host['_lifetime_plan'](LIFETIME_CODE[plan])
            return bool(cfg and not cfg.get('admin_only'))
        return True
    def wrap(fn, start=False):
        async def wrapped(update, context):
            if start:
                args=getattr(context,'args',None) or []
                plan=START_PLANS.get(str(args[0]).strip().lower()) if args else None
            else:
                q=getattr(update,'callback_query',None)
                plan=CALLBACK_PLANS.get(str(getattr(q,'data','')))
            # Always preserve the original handler and its eligibility/payment logic.
            result=await fn(update,context)
            if plan:
                try:
                    if permitted(update,plan): await cat.selected(update,context,plan)
                except Exception as exc:
                    cat.last_issue='Selection: '+type(exc).__name__
                    LOG.warning('V37 preview unavailable after original plan handler: %s',type(exc).__name__)
            return result
        return wrapped
    for name in ('plan_callback','lifetime_user_callback','sixmonth_payment_callback','getpremium_649_callback','single289_payment_callback','start'):
        if callable(host.get(name)): host[name]=wrap(host[name],start=name=='start')
    try:
        from membership_interface import attach
        cat.interface=attach(host,cat,private_user,STATE_KEY,PLAN_TAGS,CALLBACK_PLANS,START_PLANS,LIFETIME_CODE)
    except Exception:
        LOG.exception('V38 interface unavailable; retaining V37 preview integration')
    return cat
