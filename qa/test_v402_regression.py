"""Offline regressions. Synthetic recipients; no real Telegram/Turso operations."""
import asyncio, sqlite3, tempfile, time, unittest, threading, sys
from pathlib import Path
from types import SimpleNamespace, ModuleType
from datetime import datetime, timezone
from unittest.mock import Mock
import test_priority_queue_v40 as legacy
from priority_queue_v40 import Queue, Runtime
from database_backend import DatabaseRouter, DatabaseConfig, LocalConnection

class QueueRegressions(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        self.path=self.root/'queue.db'; self.q=Queue(self.path)
    def tearDown(self):self.tmp.cleanup()
    def opted(self,n):
        with self.q.tx() as c:c.executemany('INSERT INTO consent VALUES(?,1)',((i,) for i in range(1,n+1)))
    def enqueue(self,ids):return self.q.enqueue('example','all',{'kind':'text','text':'offline test'},999,ids)
    def test_723_batches_and_final_removal(self):
        self.opted(723); jid,n=self.enqueue(range(1,724)); self.assertEqual(n,723)
        sizes=[]; seen=set()
        while batch:=self.q.batch(time.time()):
            sizes.append(len(batch))
            for j,u in batch:
                self.assertNotIn(u,seen); seen.add(u)
                self.assertIsNotNone(self.q.claim(j,u)); self.q.settle(j,u,'sent')
        self.assertEqual(sizes,[50]*14+[23]); self.assertEqual(len(seen),723)
        self.assertEqual(self.q.reports()[0]['sent'],723)
        with self.q.read() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM pending').fetchone()[0],0)
            self.assertEqual(c.execute('SELECT count(*) FROM consent').fetchone()[0],723)
    def test_separate_preference_counts(self):
        self.opted(3); self.q.preference(2,False)
        self.assertEqual(self.q.audience_details([1,2,3,3,4]),{'reachable':4,'eligible':2,'disabled':1,'unset':1,'opted_in':2,'legacy':0,'legacy_active':False})
    def test_unsubscribe_before_claim(self):
        self.opted(2); jid,n=self.enqueue([1,2]); self.q.preference(1,False)
        self.assertIsNone(self.q.claim(jid,1)); self.assertIsNotNone(self.q.claim(jid,2)); self.q.settle(jid,2,'sent')
        r=self.q.reports()[0]; self.assertEqual((r['skipped'],r['sent'],r['state']),(1,1,'complete'))
    def test_cancel_in_flight_waits_for_final_report(self):
        self.opted(3); jid,n=self.enqueue([1,2,3]); self.q.claim(jid,1)
        self.assertEqual(self.q.cancel(jid),2); self.assertEqual(self.q.unannounced(),[])
        self.q.settle(jid,1,'sent'); r=self.q.unannounced()[0]
        self.assertEqual((r['state'],r['sent'],r['skipped']),('cancelled',1,2))
    def test_cancel_in_flight_retry_does_not_strand(self):
        self.opted(2); jid,n=self.enqueue([1,2]); self.q.claim(jid,1);self.q.cancel(jid)
        self.q.settle(jid,1,'retry',60);r=self.q.unannounced()[0]
        self.assertEqual((r['state'],r['skipped']),('cancelled',2)); self.assertFalse(self.q.batch(time.time()+61))
    def test_legacy_cancelled_retry_repair(self):
        self.opted(2); jid,n=self.enqueue([1,2]);self.q.claim(jid,1);self.q.cancel(jid)
        with self.q.tx() as c:c.execute("UPDATE pending SET state='pending' WHERE job=?",(jid,))
        q=Queue(self.path); self.assertEqual(q.reports()[0]['skipped'],2);self.assertTrue(q.unannounced())
    def test_queue_read_during_writer(self):
        self.opted(1)
        with self.q.tx() as c:
            c.execute('UPDATE consent SET enabled=0 WHERE uid=1')
            self.assertTrue(self.q.consented(1)) # WAL snapshot reads don't claim writer lock
        self.assertFalse(self.q.consented(1))
    def test_schedule_failure_deferred(self):
        rt=Runtime({'ADMIN_CHAT_ID':999},self.q)
        rt._schedule_row=Mock(side_effect=sqlite3.OperationalError('database is locked'))
        ctx=SimpleNamespace(job=SimpleNamespace(data={'schedule_id':42}))
        async def go():
            await rt.schedule(ctx);await rt.schedule(ctx)
        asyncio.run(go());self.assertEqual(rt._schedule_row.call_count,1)
        self.assertGreater(rt.schedule_retry_after[42],time.monotonic())
    def test_scheduled_enqueue_idempotent(self):
        self.opted(2)
        rt=Runtime({'ADMIN_CHAT_ID':999,'segment_users':lambda t:(t,[(1,),(2,)])},self.q)
        rt._schedule_row=lambda sid:('all','offline','pending',None,None,0)
        rt._schedule_running=Mock()
        ctx=SimpleNamespace(job=SimpleNamespace(data={'schedule_id':42}))
        async def go():await rt.schedule(ctx);await rt.schedule(ctx)
        asyncio.run(go());self.assertEqual(len(self.q.reports()),1);self.assertEqual(self.q.reports()[0]['total'],2)
    def test_invalid_target_not_expanded(self):
        rt=Runtime({'segment_users':lambda t:('all',[(1,)])},self.q)
        with self.assertRaises(ValueError):asyncio.run(rt.preview_counts('typo'))
    def test_pending_sync_push_only(self):
        db=SimpleNamespace(_pending_outbox_count=Mock(return_value=5),flush_pending_validity=Mock(),sync=Mock())
        rt=Runtime({'DATABASE':db},self.q);asyncio.run(rt.pending_sync(None))
        db.flush_pending_validity.assert_called_once_with();db.sync.assert_not_called()
    def test_stale_confirm_cannot_send_new_preview(self):
        # Exercise the actual installed callback with fake PTB handlers.
        ext=ModuleType('telegram.ext')
        class Stop(Exception):pass
        class Cmd:
            def __init__(self,commands,callback):self.commands=commands;self.callback=callback
        class CB:
            def __init__(self,callback,pattern):self.callback=callback;self.pattern=pattern
        ext.CommandHandler=Cmd;ext.CallbackQueryHandler=CB;ext.ApplicationHandlerStop=Stop
        sys.modules['telegram.ext']=ext
        handlers=[]
        app=SimpleNamespace(add_handler=lambda h,**kw:handlers.append(h),job_queue=SimpleNamespace(run_repeating=lambda *a,**kw:None))
        rt=Runtime({'is_admin':lambda u:True,'DATABASE':SimpleNamespace(is_turso=False),'segment_users':lambda t:(t,[(1,)])},self.q)
        self.opted(1);rt.register(app)
        cb=next(h.callback for h in handlers if isinstance(h,CB) and 'ab_bsend' in h.pattern)
        class Q:
            def __init__(self,data):self.data=data;self.answers=[]
            async def answer(self,*a,**kw):self.answers.append(a)
            async def edit_message_text(self,*a,**kw):pass
        pending={'nonce':'b'*16,'target':'all','text':'new preview'}
        ctx=SimpleNamespace(user_data={'ab_bcast_pending':pending})
        async def go():
            u=SimpleNamespace(callback_query=Q('ab_bsend:'+'a'*16),effective_user=SimpleNamespace(id=999),effective_chat=SimpleNamespace(id=999))
            with self.assertRaises(Stop):await cb(u,ctx)
            self.assertEqual(ctx.user_data['ab_bcast_pending'],pending);self.assertEqual(self.q.reports(),[])
            u.callback_query=Q('ab_bsend:'+'b'*16)
            with self.assertRaises(Stop):await cb(u,ctx)
            self.assertEqual(len(self.q.reports()),1)
            with self.assertRaises(Stop):await cb(u,ctx)
            self.assertEqual(len(self.q.reports()),1)
        asyncio.run(go())

class DbRegressions(unittest.TestCase):
    def test_push_only_no_pull(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);cfg=DatabaseConfig('turso',root/'local.db',root/'legacy.db',local_first=True)
            cloud=Mock();db=DatabaseRouter(cfg,cloud=cloud)
            db._recover=Mock();db._push_local_outbox=Mock(return_value=(5,False))
            self.assertEqual(db.flush_pending_validity(),(5,False));cloud.version.assert_not_called();cloud.snapshot.assert_not_called()
    def test_begin_state_error_releases_writer_lock(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'local.db';conn=sqlite3.connect(path,isolation_level=None)
            try:
                lc=LocalConnection.__new__(LocalConnection);lc.conn=conn;lc._internal=False
                lc.router=SimpleNamespace(_check_writable=lambda c:None,_state=Mock(side_effect=RuntimeError('state missing')))
                with self.assertRaises(RuntimeError):lc._begin()
                self.assertFalse(conn.in_transaction)
                other=sqlite3.connect(path,timeout=.1,isolation_level=None)
                try:other.execute('BEGIN IMMEDIATE');other.rollback()
                finally:other.close()
            finally:conn.close()

if __name__=='__main__':unittest.main(verbosity=2)
