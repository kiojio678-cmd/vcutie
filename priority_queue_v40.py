"""V40: durable, opt-in notification queue and bounded maintenance scheduling.
Single bot process on the existing persistent Railway volume. No entitlement writes.
"""
import asyncio
from contextlib import contextmanager, closing
from datetime import time as clock_time, timedelta
import functools
import json
import logging
import secrets
import sqlite3
import time
from pathlib import Path
from zoneinfo import ZoneInfo

LOG = logging.getLogger(__name__)
BATCH = 50
GAP = 15.0
SEND_INTERVAL = .20
SERVICE_KIND = 'v403_preference_notice'
SELF_TEST_KIND = 'v403_self_test'
SERVICE_KEY = 'service:notification-preferences:v403'
SERVICE_TEXT = (
    'Account notification settings update / सूचना सेटिंग अपडेट\n\n'
    'Optional announcements are off until you enable them. Use /broadcastsettings '
    'to choose your preference. Your existing account access, payments and support are unchanged.\n\n'
    'ऐच्छिक सूचना सुरू किंवा बंद करण्यासाठी /broadcastsettings वापरा. '
    'तुमचे सदस्यत्व, पेमेंट आणि सपोर्ट पूर्वीप्रमाणे राहतील.\n\n'
    'वैकल्पिक सूचनाओं की पसंद के लिए /broadcastsettings खोलें। '
    'आपकी मौजूदा सदस्यता, भुगतान और सहायता में कोई बदलाव नहीं है।'
)
SELF_TEST_TEXT = 'V40.3 delivery test: your own admin account only. Queue delivery succeeded.'
# Genuine account-update notice only for an existing, recently active or
# currently entitled customer. Reachability is never imported as promo consent.
SERVICE_WHERE = """u.can_receive=1 AND u.user_id>0
    AND NOT EXISTS (SELECT 1 FROM blocked_users b WHERE b.user_id=u.user_id)
    AND (julianday(u.last_seen)>=julianday('now','-90 days')
      OR EXISTS(SELECT 1 FROM subscriptions s WHERE s.user_id=u.user_id
         AND s.status='active' AND julianday(s.end_at)>julianday('now'))
      OR EXISTS(SELECT 1 FROM lifetime_entitlements l WHERE l.user_id=u.user_id
         AND l.status='active'))"""

class Queue:
    def __init__(self, path, legacy_authorized=False):
        # Opt-in remains the default. The operator may explicitly select an
        # existing, independently authorized V39 audience; reachability alone
        # is not authorization. No preference rows are synthesized.
        self.legacy_authorized = bool(legacy_authorized)
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # WAL is scoped to this separate queue database, never the payment DB.
        with closing(sqlite3.connect(self.path, timeout=3)) as bootstrap:
            bootstrap.execute('PRAGMA journal_mode=WAL')
        with self.tx() as c:
            c.executescript('''CREATE TABLE IF NOT EXISTS jobs(
                id INTEGER PRIMARY KEY, job_key TEXT UNIQUE NOT NULL, target TEXT NOT NULL,
                payload TEXT NOT NULL, admin INTEGER NOT NULL, created REAL NOT NULL,
                total INTEGER NOT NULL, sent INTEGER DEFAULT 0, failed INTEGER DEFAULT 0,
                skipped INTEGER DEFAULT 0, uncertain INTEGER DEFAULT 0, state TEXT DEFAULT 'queued',
                announced INTEGER DEFAULT 0, schedule_id INTEGER);
              CREATE TABLE IF NOT EXISTS pending(job INTEGER, uid INTEGER,
                state TEXT DEFAULT 'pending', attempts INTEGER DEFAULT 0, due REAL DEFAULT 0,
                PRIMARY KEY(job,uid));
              CREATE TABLE IF NOT EXISTS consent(uid INTEGER PRIMARY KEY, enabled INTEGER NOT NULL);
              CREATE TABLE IF NOT EXISTS config(key TEXT PRIMARY KEY, value REAL NOT NULL);
              CREATE INDEX IF NOT EXISTS pending_ready ON pending(job,state,due,uid);''')
            # A crash after an API request but before its ACK is ambiguous.
            # Never automatically resend those recipients.
            for jid,n in c.execute("SELECT job,COUNT(*) FROM pending WHERE state='sending' GROUP BY job").fetchall():
                c.execute('UPDATE jobs SET uncertain=uncertain+? WHERE id=?',(n,jid))
            c.execute("DELETE FROM pending WHERE state='sending'")
            # Repair pending retry rows stranded by earlier V40 cancellation.
            for jid,n in c.execute("SELECT p.job,COUNT(*) FROM pending p JOIN jobs j ON j.id=p.job WHERE j.state='cancelled' GROUP BY p.job").fetchall():
                c.execute('UPDATE jobs SET skipped=skipped+? WHERE id=?',(n,jid))
            c.execute("DELETE FROM pending WHERE job IN (SELECT id FROM jobs WHERE state='cancelled')")
            self._finish(c)
            c.execute("UPDATE jobs SET state='no_recipients' WHERE state='complete' AND total=0")

    @contextmanager
    def tx(self):
        c=sqlite3.connect(self.path,timeout=3)
        c.row_factory=sqlite3.Row
        try:
            c.execute('BEGIN IMMEDIATE')
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()

    @contextmanager
    def read(self):
        c=sqlite3.connect(self.path,timeout=3)
        c.row_factory=sqlite3.Row
        try:
            c.execute('BEGIN')
            yield c
        finally:
            c.close()

    def preference(self, uid, enabled):
        with self.tx() as c:
            c.execute('INSERT INTO consent VALUES(?,?) ON CONFLICT(uid) DO UPDATE SET enabled=excluded.enabled',(uid,int(enabled)))

    def consented(self, uid):
        return self.preference_status(uid) is True

    def preference_status(self, uid):
        with self.read() as c:
            row=c.execute('SELECT enabled FROM consent WHERE uid=?',(uid,)).fetchone()
            return bool(row[0]) if row else None

    def _legacy_active(self, c):
        if not self.legacy_authorized:
            return False
        # V40.3 may already have promised that optional notifications are OFF.
        # Its summary does not retain individual delivered IDs. Conservatively
        # suspend legacy compatibility if that notice is pending, was sent,
        # or has uncertain delivery. Never reset a user's promise on upgrade.
        notice=c.execute("SELECT 1 FROM jobs WHERE job_key=? AND (sent>0 OR uncertain>0 OR EXISTS(SELECT 1 FROM pending WHERE job=jobs.id))",(SERVICE_KEY,)).fetchone()
        return notice is None

    def _audience(self, c, ids, allow_legacy=True):
        candidates={int(i) for i in ids if int(i)>0}
        preferences={int(r[0]):bool(r[1]) for r in c.execute('SELECT uid,enabled FROM consent')}
        opted={u for u in candidates if preferences.get(u) is True}
        disabled={u for u in candidates if preferences.get(u) is False}
        unset=candidates-opted-disabled
        legacy=bool(allow_legacy and self._legacy_active(c))
        eligible=opted | (unset if legacy else set())
        return candidates,eligible,{'reachable':len(candidates),'eligible':len(eligible),'disabled':len(disabled),
                'unset':len(unset),'opted_in':len(opted),'legacy':len(unset) if legacy else 0,
                'legacy_active':legacy}

    def audience_details(self, ids, allow_legacy=True):
        with self.read() as c:
            return self._audience(c,ids,allow_legacy)[2]

    def audience_counts(self, ids):
        d=self.audience_details(ids)
        return d['reachable'],d['eligible']

    def enqueue(self, key, target, payload, admin, ids, schedule_id=None):
        # Only normal text/copy payloads are accepted here. The selection mode
        # is controlled by the operator, not by arbitrary payload metadata.
        if payload.get('kind') not in ('text','copy'):
            raise ValueError('Unknown ordinary broadcast payload')
        return self._enqueue(key,target,payload,admin,ids,schedule_id)

    def service_job(self):
        with self.read() as c:
            r=c.execute('SELECT id,total,state,sent,failed,skipped,uncertain FROM jobs WHERE job_key=?',(SERVICE_KEY,)).fetchone()
            return dict(r) if r else None

    def enqueue_service(self,admin,ids):
        return self._enqueue(SERVICE_KEY,'service:preferences',{'kind':SERVICE_KIND},admin,ids)

    def enqueue_self_test(self,admin,message_id):
        admin=int(admin)
        if admin<=0:raise ValueError('Private admin chat required')
        return self._enqueue(f'v403-test:{admin}:{int(message_id)}','test:self',{'kind':SELF_TEST_KIND},admin,[admin])

    def _enqueue(self,key,target,payload,admin,ids,schedule_id=None):
        with self.tx() as c:
            prev=c.execute('SELECT id,total FROM jobs WHERE job_key=?',(key,)).fetchone()
            if prev: return int(prev['id']),int(prev['total'])
            kind=payload.get('kind')
            payload=dict(payload)
            payload.pop('_legacy_v404',None)
            candidates,eligible,details=self._audience(c,ids,allow_legacy=kind in ('text','copy'))
            if kind in ('text','copy') and details['legacy_active']:
                payload['_legacy_v404']=True
            if kind==SERVICE_KIND:
                # No automatic migration or alteration of optional preferences.
                configured={r[0] for r in c.execute('SELECT uid FROM consent')}
                eligible=candidates-configured
                if not eligible:return None,0 # no permanent one-time key on empty preview
            elif kind==SELF_TEST_KIND:
                eligible=candidates & {int(admin)}
            ids=sorted(eligible)
            cur=c.execute('INSERT INTO jobs(job_key,target,payload,admin,created,total,schedule_id) VALUES(?,?,?,?,?,?,?)',
                (key,str(target),json.dumps(payload,ensure_ascii=False),int(admin),time.time(),len(ids),schedule_id))
            jid=cur.lastrowid
            c.executemany('INSERT INTO pending(job,uid) VALUES(?,?)',((jid,i) for i in ids))
            self._finish(c)
            return jid,len(ids)

    @staticmethod
    def _finish(c):
        c.execute("UPDATE jobs SET state=CASE WHEN total=0 THEN 'no_recipients' ELSE 'complete' END,payload='{}' WHERE state='queued' AND NOT EXISTS(SELECT 1 FROM pending WHERE job=jobs.id)")

    def paused(self,now):
        with self.read() as c:
            row=c.execute("SELECT value FROM config WHERE key='pause_until'").fetchone()
            return bool(row and row[0]>now)

    def pause(self,delay):
        with self.tx() as c:
            c.execute("INSERT INTO config VALUES('pause_until',?) ON CONFLICT(key) DO UPDATE SET value=MAX(value,excluded.value)",(time.time()+delay,))

    def batch(self, now):
        with self.read() as c:
            pause=c.execute("SELECT value FROM config WHERE key='pause_until'").fetchone()
            if pause and pause[0]>now: return []
            job=c.execute("SELECT j.id FROM jobs j WHERE j.state='queued' AND EXISTS(SELECT 1 FROM pending p WHERE p.job=j.id AND p.state='pending' AND p.due<=?) ORDER BY j.id LIMIT 1",(now,)).fetchone()
            if not job: return []
            return [(r['job'],r['uid']) for r in c.execute("SELECT job,uid FROM pending WHERE job=? AND state='pending' AND due<=? ORDER BY uid LIMIT ?",(job[0],now,BATCH))]

    def pending_kind(self,jid,uid):
        with self.read() as c:
            row=c.execute("SELECT j.payload FROM jobs j JOIN pending p ON p.job=j.id WHERE j.id=? AND p.uid=? AND j.state='queued' AND p.state='pending'",(jid,uid)).fetchone()
            return json.loads(row[0]).get('kind') if row else None

    def claim(self, jid, uid):
        with self.tx() as c:
            row=c.execute("SELECT j.payload,p.attempts,j.admin FROM jobs j JOIN pending p ON p.job=j.id WHERE j.id=? AND p.uid=? AND j.state='queued' AND p.state='pending'",(jid,uid)).fetchone()
            if not row: return None
            payload=json.loads(row['payload']);kind=payload.get('kind')
            pref=c.execute('SELECT enabled FROM consent WHERE uid=?',(uid,)).fetchone()
            # Recheck atomically: opt-out or a newly chosen preference makes
            # the one-time settings notice unnecessary. Self-test is explicitly
            # requested by its sole recipient and does not change preference.
            allowed=(pref is None if kind==SERVICE_KIND else
                     int(uid)==int(row['admin']) if kind==SELF_TEST_KIND else
                     kind in ('text','copy') and (
                        bool(pref[0]) if pref is not None else
                        bool(payload.get('_legacy_v404') and self._legacy_active(c))))
            if not allowed:
                c.execute('DELETE FROM pending WHERE job=? AND uid=?',(jid,uid))
                c.execute('UPDATE jobs SET skipped=skipped+1 WHERE id=?',(jid,))
                self._finish(c)
                return None
            c.execute("UPDATE pending SET state='sending',attempts=attempts+1 WHERE job=? AND uid=?",(jid,uid))
            return payload,int(row['attempts'])+1

    def skip_pending(self,jid,uid):
        with self.tx() as c:
            n=c.execute("DELETE FROM pending WHERE job=? AND uid=? AND state='pending'",(jid,uid)).rowcount
            if n:
                c.execute('UPDATE jobs SET skipped=skipped+1 WHERE id=?',(jid,))
                self._finish(c)
            return n

    def settle(self,jid,uid,result,delay=0):
        with self.tx() as c:
            if not c.execute("SELECT 1 FROM pending WHERE job=? AND uid=? AND state='sending'",(jid,uid)).fetchone(): return
            if result=='retry' and c.execute("SELECT 1 FROM jobs WHERE id=? AND state='cancelled'",(jid,)).fetchone():
                # A cancelled in-flight request explicitly rejected by Telegram
                # is not eligible for retry. Count it as skipped.
                result='skipped'
            if result=='retry':
                c.execute("UPDATE pending SET state='pending',due=? WHERE job=? AND uid=?",(time.time()+delay,jid,uid))
                c.execute("INSERT INTO config VALUES('pause_until',?) ON CONFLICT(key) DO UPDATE SET value=MAX(value,excluded.value)",(time.time()+delay,))
            elif result in ('sent','failed','skipped','uncertain'):
                c.execute('DELETE FROM pending WHERE job=? AND uid=?',(jid,uid))
                c.execute(f'UPDATE jobs SET {result}={result}+1 WHERE id=?',(jid,))
            else: raise ValueError(result)
            self._finish(c)

    def reports(self,limit=10):
        with self.read() as c:
            return [dict(r) for r in c.execute('SELECT id,target,total,sent,failed,skipped,uncertain,state,admin,schedule_id,announced FROM jobs ORDER BY id DESC LIMIT ?',(limit,))]

    def unannounced(self):
        with self.read() as c:
            return [dict(r) for r in c.execute("SELECT id,target,total,sent,failed,skipped,uncertain,state,admin,schedule_id FROM jobs WHERE state IN ('complete','cancelled','no_recipients') AND announced=0 AND NOT EXISTS(SELECT 1 FROM pending p WHERE p.job=jobs.id) ORDER BY id LIMIT 5")]

    def announced(self,jid):
        with self.tx() as c:
            c.execute('UPDATE jobs SET announced=1 WHERE id=?',(jid,))

    def cancel(self,jid):
        with self.tx() as c:
            # Cancel only recipients not already in flight; finish in-flight ACK safely.
            n=c.execute("DELETE FROM pending WHERE job=? AND state='pending'",(jid,)).rowcount
            c.execute("UPDATE jobs SET skipped=skipped+?,state='cancelled',payload='{}' WHERE id=? AND state='queued'",(n,jid))
            return n

class Runtime:
    def __init__(self, api, queue):
        self.api=api; self.queue=queue; self.low_lock=asyncio.Lock(); self.broadcast_lock=asyncio.Lock(); self.sync_lock=asyncio.Lock()
        self.schedule_retry_after={}

    def low(self, fn):
        @functools.wraps(fn)
        async def wrapped(context):
            async with self.low_lock:
                await fn(context)
        return wrapped

    def reachable(self,uid):
        c=self.api['db']()
        try:
            return bool(c.execute('SELECT 1 FROM users u WHERE u.user_id=? AND u.can_receive=1 AND NOT EXISTS(SELECT 1 FROM blocked_users b WHERE b.user_id=u.user_id)',(uid,)).fetchone())
        finally: c.close()

    def service_candidates(self,uid=None):
        c=self.api['db']()
        try:
            sql='SELECT u.user_id FROM users u WHERE '+SERVICE_WHERE
            args=()
            if uid is not None:sql+=' AND u.user_id=?';args=(int(uid),)
            return [int(r[0]) for r in c.execute(sql,args).fetchall()]
        finally:c.close()

    async def service_preview(self):
        ids=await asyncio.to_thread(self.service_candidates)
        details=await asyncio.to_thread(self.queue.audience_details,ids,False)
        return ids,details

    async def service_enqueue(self,admin,preview_ids):
        # Do not silently expand an audience after the admin's preview.
        ids=await asyncio.to_thread(self.service_candidates)
        ids=set(ids)&set(preview_ids)
        return await asyncio.to_thread(self.queue.enqueue_service,admin,ids)

    async def resolve_audience(self,target):
        # Existing audience resolver; no discovery of new users or personal-account DMs.
        resolved,rows=await asyncio.to_thread(self.api['segment_users'],target)
        if str(resolved).lower()=='all' and str(target).lower() not in ('all','allusers','all_users'):
            raise ValueError('Unknown target; refused to fall back to all users')
        return resolved,[r[0] for r in rows]

    async def preview_details(self,target):
        resolved,ids=await self.resolve_audience(target)
        return await asyncio.to_thread(self.queue.audience_details,ids)

    async def preview_counts(self,target):
        d=await self.preview_details(target)
        return d['reachable'],d['eligible']

    async def enqueue(self, key,target,payload,admin,schedule_id=None):
        resolved,ids=await self.resolve_audience(target)
        return await asyncio.to_thread(self.queue.enqueue,key,resolved,payload,admin,ids,schedule_id)

    @staticmethod
    def enqueue_notice(jid,n):
        if not n:
            return f'Broadcast #{jid}: NO ELIGIBLE RECIPIENTS. Nothing sent. Check /broadcastaudit all. /broadcastqueue'
        return f'Broadcast #{jid} queued: {n} eligible recipients. Batch 50. /broadcastqueue'

    @staticmethod
    def summary(r):
        left=max(0,r['total']-r['sent']-r['failed']-r['skipped']-r['uncertain'])
        return (f"#{r['id']} {r['target']} | {r['state']}\nTotal {r['total']} | Sent {r['sent']} | Pending {left}\n"
                f"Failed {r['failed']} | Skipped {r['skipped']} | Delivery unconfirmed {r['uncertain']}")

    async def worker(self,context):
        from telegram import MessageEntity
        from telegram.error import RetryAfter,Forbidden,BadRequest,NetworkError,TelegramError
        if self.broadcast_lock.locked(): return
        async with self.broadcast_lock:
            for jid,uid in await asyncio.to_thread(self.queue.batch,time.time()):
                try:
                    kind=await asyncio.to_thread(self.queue.pending_kind,jid,uid)
                    if kind is None:continue
                    if kind==SERVICE_KIND:
                        reachable=bool(await asyncio.to_thread(self.service_candidates,uid))
                    elif kind==SELF_TEST_KIND:
                        reachable=True # claim restricts this to the requesting admin
                    else:
                        reachable=await asyncio.to_thread(self.reachable,uid)
                except sqlite3.OperationalError as e:
                    # No request has been sent. Keep pending and retry next tick.
                    LOG.warning('Queue eligibility check deferred (%s)',type(e).__name__)
                    break
                if not reachable:
                    await asyncio.to_thread(self.queue.skip_pending,jid,uid)
                    continue
                claimed=await asyncio.to_thread(self.queue.claim,jid,uid)
                if not claimed: continue
                p,attempt=claimed
                try:
                    if p['kind']=='copy':
                        await context.bot.copy_message(chat_id=uid,from_chat_id=p['chat'],message_id=p['message'])
                    elif p['kind'] in (SERVICE_KIND,SELF_TEST_KIND):
                        # Fixed, neutral text. No administrator-provided content,
                        # promotional links, captions, media, or extra recipients.
                        await context.bot.send_message(chat_id=uid,text=SERVICE_TEXT if p['kind']==SERVICE_KIND else SELF_TEST_TEXT,parse_mode=None)
                    else:
                        es=[MessageEntity.de_json(e,context.bot) for e in p.get('entities',[])]
                        await context.bot.send_message(chat_id=uid,text=p['text'],entities=es or None,parse_mode=None)
                except RetryAfter as e:
                    delay=e.retry_after.total_seconds() if isinstance(e.retry_after,timedelta) else float(e.retry_after)
                    # Server explicitly rejected request: retry is safe, pause ALL queued broadcasts.
                    await asyncio.to_thread(self.queue.settle,jid,uid,'retry',max(1,delay)+1)
                    break
                except Forbidden:
                    await asyncio.to_thread(self.queue.settle,jid,uid,'failed')
                    try: await asyncio.to_thread(self.api['mark_unreachable'],uid)
                    except Exception: LOG.warning('Could not mark unreachable recipient')
                except BadRequest:
                    await asyncio.to_thread(self.queue.settle,jid,uid,'failed')
                except (NetworkError,TelegramError):
                    # Unknown delivery: do not risk a duplicate after a lost ACK.
                    await asyncio.to_thread(self.queue.settle,jid,uid,'uncertain')
                except asyncio.CancelledError:
                    raise # startup recovers an in-flight row as uncertain
                except Exception:
                    await asyncio.to_thread(self.queue.settle,jid,uid,'uncertain')
                    LOG.exception('Notification queue recipient error')
                else:
                    await asyncio.to_thread(self.queue.settle,jid,uid,'sent')
                await asyncio.sleep(SEND_INTERVAL)
            if await asyncio.to_thread(self.queue.paused,time.time()):return
            for r in await asyncio.to_thread(self.queue.unannounced):
                try:
                    if r['schedule_id'] is not None:
                        await asyncio.to_thread(self.finish_schedule,r)
                    if r['admin']:
                        await context.bot.send_message(r['admin'],self.summary(r))
                    await asyncio.to_thread(self.queue.announced,r['id'])
                except RetryAfter as e:
                    delay=e.retry_after.total_seconds() if isinstance(e.retry_after,timedelta) else float(e.retry_after)
                    await asyncio.to_thread(self.queue.pause,max(1,delay)+1)
                    break
                except (Forbidden,BadRequest):
                    # A permanently undeliverable admin report must not starve
                    # later reports. Schedule reconciliation already happened.
                    await asyncio.to_thread(self.queue.announced,r['id'])
                    LOG.warning('Broadcast report #%s could not be delivered',r['id'])
                except (TelegramError,sqlite3.OperationalError):
                    break

    def finish_schedule(self,r):
        c=self.api['db']()
        try:
            c.execute("UPDATE scheduled_broadcasts SET status=?,completed_at=?,sent_count=?,failed_count=?,error=? WHERE id=?",
                ('completed' if r['state']=='complete' else ('cancelled' if r['state']=='cancelled' else 'failed'),self.api['datetime'].now(self.api['timezone'].utc).isoformat(),r['sent'],r['failed']+r['uncertain'],('No eligible recipients' if r['state']=='no_recipients' else f"Skipped {r['skipped']}; delivery unconfirmed {r['uncertain']}"),r['schedule_id']))
            c.commit()
        finally:c.close()

    def _schedule_row(self,sid):
        c=self.api['db']()
        try:
            return c.execute('SELECT target,message_text,status,source_chat_id,source_message_id,preserve_format FROM scheduled_broadcasts WHERE id=?',(sid,)).fetchone()
        finally:c.close()

    def _schedule_running(self,sid):
        c=self.api['db']()
        try:
            c.execute("UPDATE scheduled_broadcasts SET status='running',started_at=? WHERE id=? AND status='pending'",(self.api['datetime'].now(self.api['timezone'].utc).isoformat(),sid));c.commit()
        finally:c.close()

    async def schedule(self,context):
        data=getattr(context.job,'data',None) or {}; sid=data.get('schedule_id')
        if not sid:return
        sid=int(sid)
        if self.schedule_retry_after.get(sid,0)>time.monotonic():return
        try:
            row=await asyncio.to_thread(self._schedule_row,sid)
            if not row or row[2]!='pending':return
            target,txt,_,chat,mid,copy=row
            p={'kind':'copy','chat':int(chat),'message':int(mid)} if copy and chat and mid else {'kind':'text','text':txt}
            jid,total=await self.enqueue(f'schedule:{sid}',target,p,self.api['ADMIN_CHAT_ID'],sid)
            await asyncio.to_thread(self._schedule_running,sid)
            self.schedule_retry_after.pop(sid,None)
            LOG.info('V40 scheduled notification queued: id=%s count=%s',jid,total)
        except Exception as e:
            # Existing local_web_actions scans pending schedules; retry with
            # backoff instead of creating an unbounded chain of one-shot jobs.
            self.schedule_retry_after[sid]=time.monotonic()+60
            LOG.warning('Scheduled broadcast %s deferred (%s)',sid,type(e).__name__)

    async def bulk_sync(self,context):
        db=self.api['DATABASE']
        async with self.low_lock:
            try:
                async with self.sync_lock:
                    await asyncio.to_thread(db.sync)
                # Drain row-mirror snapshots in small bounded batches; leave excess durable.
                for _ in range(20):
                    n=await asyncio.to_thread(db.sync_business_mirror)
                    if not n:break
                    await asyncio.sleep(1)
            except Exception as e:LOG.warning('V40 bulk sync deferred (%s)',type(e).__name__)

    async def pending_sync(self,context):
        db=self.api['DATABASE']
        try:
            if not self.sync_lock.locked() and await asyncio.to_thread(db._pending_outbox_count):
                # A bounded local-first batch; no six-hour delay for a payment write.
                async with self.sync_lock:
                    await asyncio.to_thread(db.flush_pending_validity)
        except Exception as e:LOG.warning('V40 pending validity sync deferred (%s)',type(e).__name__)

    def register(self,app):
        from telegram.ext import CommandHandler,CallbackQueryHandler,ApplicationHandlerStop
        # These handlers are before the legacy broadcast handlers, only for the exact admin actions below.
        async def command(update,context):
            if not self.api['is_admin'](update):return
            m=update.effective_message; raw=m.text or ''; words=raw.split()
            name=words[0].split('@')[0].lstrip('/').lower()
            targets={'broadcast':'all','broadcast150':'paid150','broadcast300':'paid300','broadcastallpaid':'premium','broadcastexpired':'expired','broadcastexpired150':'expired150','broadcastexpired300':'expired300','broadcastexpiredingroup':'expiredingroup'}
            if name=='broadcastreply':
                if not m.reply_to_message:return
                target=words[1].lower() if len(words)>1 else 'all'
                p={'kind':'copy','chat':update.effective_chat.id,'message':m.reply_to_message.message_id}
            else:
                skip=1
                if name in ('sendto','segmentbroadcast','sendlang'):
                    if len(words)<2:return
                    skip=2;target=words[1].lower()
                    if name=='sendlang':
                        if target not in ('mr','hi','en'):return
                        target='lang_'+target
                else:target=targets[name]
                body,entities=self.api['_broadcast_raw_body_and_entities'](m,skip)
                if not body:return # preserve original two-step compose flow
                p={'kind':'text','text':body,'entities':[e.to_dict() for e in entities]}
            try:
                jid,n=await self.enqueue(f'msg:{update.effective_chat.id}:{m.message_id}',target,p,update.effective_user.id)
            except Exception as e:
                LOG.warning('V40 enqueue failed (%s)',type(e).__name__)
                await m.reply_text('Queue unavailable or unknown target. Check /broadcastqueue before retrying.')
                raise ApplicationHandlerStop
            await m.reply_text(self.enqueue_notice(jid,n))
            raise ApplicationHandlerStop
        async def confirm(update,context):
            if not self.api['is_admin'](update):return
            q=update.callback_query
            action,_,nonce=q.data.partition(':')
            state_key={'bcast_yes':'broadcast_preview','ab_msend':'ab_media_pending','ab_bsend':'ab_bcast_pending'}.get(action)
            if action=='v402_cancel':
                for key in ('broadcast_preview','ab_bcast_pending','ab_media_pending'):
                    pending=context.user_data.get(key)
                    if pending and nonce and pending.get('nonce')==nonce:
                        context.user_data.pop(key,None)
                        await q.answer('Cancelled');await q.edit_message_text('Broadcast cancelled.')
                        raise ApplicationHandlerStop
                await q.answer('Preview expired',show_alert=True);raise ApplicationHandlerStop
            pending=context.user_data.get(state_key) if state_key else None
            if not pending or not nonce or pending.get('nonce')!=nonce:
                await q.answer('Preview expired. Create a new preview.',show_alert=True)
                raise ApplicationHandlerStop
            await q.answer()
            if action=='ab_msend':p={'kind':'copy','chat':int(pending['source_chat_id']),'message':int(pending['message_id'])}
            elif pending.get('source_chat_id') and pending.get('source_message_id'):
                p={'kind':'copy','chat':int(pending['source_chat_id']),'message':int(pending['source_message_id'])}
            else:p={'kind':'text','text':pending.get('text',''),'entities':pending.get('entities',[])}
            try:
                jid,n=await self.enqueue(f'preview:{update.effective_user.id}:{nonce}',pending.get('target','all'),p,update.effective_user.id)
            except Exception as e:
                LOG.warning('V40 enqueue failed (%s)',type(e).__name__)
                # Keep the same preview and key; a retry cannot create a new job.
                await context.bot.send_message(update.effective_chat.id,'Queue unavailable. Check /broadcastqueue, then retry the SAME preview.')
                raise ApplicationHandlerStop
            if context.user_data.get(state_key) is pending:
                context.user_data.pop(state_key,None)
            await q.edit_message_text(self.enqueue_notice(jid,n))
            raise ApplicationHandlerStop

        async def admin_status(update,context):
            if not self.api['is_admin'](update):return
            rows=await asyncio.to_thread(self.queue.reports)
            await update.effective_message.reply_text('\n\n'.join(self.summary(r) for r in rows) or 'No queued broadcasts.')
            raise ApplicationHandlerStop
        async def cancel(update,context):
            if not self.api['is_admin'](update):return
            if len(context.args)!=1 or not context.args[0].isdigit():
                await update.effective_message.reply_text('Usage: /broadcastcancel ID')
            else:
                n=await asyncio.to_thread(self.queue.cancel,int(context.args[0]));await update.effective_message.reply_text(f'Cancelled {n} pending recipients.')
            raise ApplicationHandlerStop
        async def preference(update,context):
            if not update.effective_user or update.effective_chat.type!='private':return
            on=update.effective_message.text.split('@')[0].split()[0].lower()=='/broadcaston'
            await asyncio.to_thread(self.queue.preference,update.effective_user.id,on)
            await update.effective_message.reply_text('Broadcast notifications enabled. /broadcastoff to unsubscribe.' if on else 'Broadcast notifications disabled. Essential account/service messages are unchanged.')
            raise ApplicationHandlerStop
        async def preferences_menu(update,context):
            if not update.effective_user or not update.effective_chat or update.effective_chat.type!='private':return
            from telegram import InlineKeyboardButton, InlineKeyboardMarkup
            q=update.callback_query
            if q:
                await q.answer()
                if q.data in ('v402_notify_on','v402_notify_off'):
                    await asyncio.to_thread(self.queue.preference,update.effective_user.id,q.data=='v402_notify_on')
            status=await asyncio.to_thread(self.queue.preference_status,update.effective_user.id)
            txt=('Broadcast notifications: '+('ON' if status is True else 'OFF' if status is False else 'NOT SET (OFF)')+
                 '\nEnable only if you want optional announcements. Payments, access and support messages are unchanged.'
                 '\nExisting authorized notifications may continue where applicable; Disable stops all ordinary queued broadcasts.')
            keyboard=InlineKeyboardMarkup([[InlineKeyboardButton('Enable / सुरू करा',callback_data='v402_notify_on'),InlineKeyboardButton('Disable / बंद करा',callback_data='v402_notify_off')]])
            if q and q.data=='v402_notify':
                await context.bot.send_message(update.effective_chat.id,txt,reply_markup=keyboard)
            elif q:
                try:await q.edit_message_text(txt,reply_markup=keyboard)
                except Exception:
                    await context.bot.send_message(update.effective_chat.id,txt,reply_markup=keyboard)
            else:await update.effective_message.reply_text(txt,reply_markup=keyboard)
            raise ApplicationHandlerStop
        async def audit(update,context):
            if not self.api['is_admin'](update):return
            target=context.args[0] if context.args else 'all'
            try:
                d=await self.preview_details(target)
                mode='V39 authorized audience' if d['legacy_active'] else 'Opt-in only'
                msg=(f"Target: {target}\nReachable: {d['reachable']}\nEligible: {d['eligible']}\nOpted in: {d['opted_in']}\nOpted out: {d['disabled']}\nNot set: {d['unset']}\nAuthorized legacy: {d['legacy']}\nMode: {mode}\nBatch: {BATCH}\n"
                     "Existing permissions must be verified by the admin; no consent records are invented.\n/broadcasttest - test only your own chat")
            except Exception as e:
                LOG.warning('Broadcast audit unavailable (%s)',type(e).__name__);msg='Broadcast audit unavailable. No message sent.'
            await update.effective_message.reply_text(msg);raise ApplicationHandlerStop
        async def service_preview_command(update,context):
            if not self.api['is_admin'](update) or not update.effective_chat or update.effective_chat.type!='private':return
            from telegram import InlineKeyboardButton, InlineKeyboardMarkup
            m=update.effective_message
            try:
                previous=await asyncio.to_thread(self.queue.service_job)
                if previous:
                    await m.reply_text('One-time settings notice already queued.\n'+self.summary(dict(previous,target='service:preferences'))+'\n/broadcastqueue')
                    raise ApplicationHandlerStop
                ids,d=await self.service_preview()
                nonce=secrets.token_hex(8)
                context.user_data['v403_service_preview']={'nonce':nonce,'ids':ids,'created':time.monotonic()}
                txt=(f'ACCOUNT SETTINGS NOTICE (one time)\nActive/recent reachable: {d["reachable"]}\n'
                     f'Eligible (preference not set): {d["unset"]}\nAlready opted in: {d["eligible"]}\nOpted out: {d["disabled"]}\nBatch: {BATCH}\n'
                     'Current paid/lifetime members or accounts active in the last 90 days. No optional consent is created.\n\nExact fixed notice:\n'+SERVICE_TEXT)
                rows=([[InlineKeyboardButton('Confirm one-time notice',callback_data='v403_service:'+nonce)]] if d['unset'] else [])
                rows.append([InlineKeyboardButton('Cancel',callback_data='v403_service_cancel:'+nonce)])
                await m.reply_text(txt,reply_markup=InlineKeyboardMarkup(rows),parse_mode=None)
            except ApplicationHandlerStop:raise
            except Exception as e:
                LOG.warning('V40.3 service preview unavailable (%s)',type(e).__name__)
                await m.reply_text('Account notice preview unavailable. No message sent.')
            raise ApplicationHandlerStop

        async def service_confirm(update,context):
            if not self.api['is_admin'](update) or not update.effective_chat or update.effective_chat.type!='private':return
            q=update.callback_query;action,_,nonce=q.data.partition(':')
            state=context.user_data.get('v403_service_preview')
            if not state or state['nonce']!=nonce or time.monotonic()-state['created']>600:
                await q.answer('Preview expired. Use /broadcastservice.',show_alert=True);raise ApplicationHandlerStop
            await q.answer()
            if action=='v403_service_cancel':
                context.user_data.pop('v403_service_preview',None)
                await q.edit_message_text('Account notice cancelled.');raise ApplicationHandlerStop
            try:
                jid,n=await self.service_enqueue(update.effective_user.id,state['ids'])
            except Exception as e:
                LOG.warning('V40.3 service enqueue unavailable (%s)',type(e).__name__)
                await context.bot.send_message(update.effective_chat.id,'Queue unavailable. Check /broadcastqueue, then retry the same preview.')
                raise ApplicationHandlerStop
            if context.user_data.get('v403_service_preview') is state:context.user_data.pop('v403_service_preview',None)
            await q.edit_message_text(f'One-time account notice #{jid}: {n} recipients. Batch 50. /broadcastqueue' if n else 'No eligible account-notice recipients. Nothing sent.')
            raise ApplicationHandlerStop

        async def self_test(update,context):
            if not self.api['is_admin'](update) or not update.effective_chat or update.effective_chat.type!='private':return
            m=update.effective_message
            try:
                jid,n=await asyncio.to_thread(self.queue.enqueue_self_test,update.effective_user.id,m.message_id)
                await m.reply_text(f'Queue test #{jid}: {n} recipient (your account only). /broadcastqueue')
            except Exception as e:
                LOG.warning('V40.3 self test unavailable (%s)',type(e).__name__)
                await m.reply_text('Queue test unavailable. No other recipient selected.')
            raise ApplicationHandlerStop

        cmds=['broadcast','broadcast150' ,'broadcast300','broadcastallpaid','broadcastexpired','broadcastexpired150','broadcastexpired300','broadcastexpiredingroup','sendto','segmentbroadcast','sendlang','broadcastreply']
        app.add_handler(CommandHandler(cmds,command),group=-24)
        app.add_handler(CallbackQueryHandler(confirm,pattern=r'^(?:(?:ab_bsend|ab_msend|bcast_yes)(?::[0-9a-f]{16})?|v402_cancel:[0-9a-f]{16})$'),group=-24)
        app.add_handler(CommandHandler('broadcastqueue',admin_status),group=-24)
        app.add_handler(CommandHandler('broadcastcancel',cancel),group=-24)
        app.add_handler(CommandHandler(['broadcaston','broadcastoff'],preference),group=-24)
        app.add_handler(CommandHandler('broadcastsettings',preferences_menu),group=-24)
        app.add_handler(CallbackQueryHandler(preferences_menu,pattern=r'^v402_notify(?:_on|_off)?$'),group=-24)
        app.add_handler(CommandHandler('broadcastaudit',audit),group=-24)
        app.add_handler(CommandHandler('broadcastservice',service_preview_command),group=-24)
        app.add_handler(CallbackQueryHandler(service_confirm,pattern=r'^v403_service(?:_cancel)?:[0-9a-f]{16}$'),group=-24)
        app.add_handler(CommandHandler('broadcasttest',self_test),group=-24)
        app.job_queue.run_repeating(self.worker,interval=GAP,first=GAP,name='v40_broadcast_batch50',job_kwargs={'max_instances':1,'coalesce':True,'misfire_grace_time':60})
        db=self.api['DATABASE']
        if db.is_turso and db.config.local_first:
            for hour in (0,6,12,18):
                app.job_queue.run_daily(self.bulk_sync,time=clock_time(hour,30,tzinfo=ZoneInfo('Asia/Kolkata')),name=f'v40_bulk_sync_{hour:02d}30',job_kwargs={'max_instances':1,'coalesce':True,'misfire_grace_time':3600})
            app.job_queue.run_repeating(self.pending_sync,interval=60,first=60,name='v40_pending_validity',job_kwargs={'max_instances':1,'coalesce':True,'misfire_grace_time':120})
        LOG.info('V40.4 queue installed; legacy authorization configured=%s; batch=50',self.queue.legacy_authorized)
