"""Offline V40.3 regression tests; synthetic accounts, fake Telegram transport."""
import asyncio
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace, ModuleType
import sys
import test_priority_queue_v40 as old
import priority_queue_v40 as mod
from priority_queue_v40 import Queue,Runtime,SERVICE_KIND,SELF_TEST_KIND,SERVICE_TEXT,SELF_TEST_TEXT

class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.path=self.root/'queue.db';self.q=Queue(self.path)
        self.biz=self.root/'business.db'
        with sqlite3.connect(self.biz) as c:
            c.executescript('''CREATE TABLE users(user_id INTEGER PRIMARY KEY,can_receive INTEGER,last_seen TEXT);
                CREATE TABLE blocked_users(user_id INTEGER PRIMARY KEY);
                CREATE TABLE subscriptions(user_id INTEGER,status TEXT,end_at TEXT);
                CREATE TABLE lifetime_entitlements(user_id INTEGER,status TEXT);''')
            c.executemany("INSERT INTO users VALUES(?,?,datetime('now'))",((i,1) for i in range(1,724)))
            c.executemany("INSERT INTO users VALUES(?,?,datetime('now','-200 days'))",[(724,1),(725,1),(726,1),(727,1),(728,0)])
            c.execute("INSERT INTO subscriptions VALUES(725,'active',datetime('now','+1 day'))")
            c.execute("INSERT INTO lifetime_entitlements VALUES(726,'active')")
            c.execute("INSERT INTO subscriptions VALUES(727,'active',datetime('now','-1 day'))")
            c.execute('INSERT INTO blocked_users VALUES(723)')
        self.rt=Runtime({'db':lambda:sqlite3.connect(self.biz),'segment_users':lambda t:(t,[(i,) for i in range(1,724)]),'mark_unreachable':lambda i:None},self.q)
        self.saved_interval=mod.SEND_INTERVAL;mod.SEND_INTERVAL=0
    def tearDown(self):
        mod.SEND_INTERVAL=self.saved_interval;self.tmp.cleanup()
    def test_service_scope_current_relationship(self):
        ids=self.rt.service_candidates()
        self.assertEqual(len(ids),724)
        self.assertNotIn(723,ids);self.assertNotIn(724,ids);self.assertNotIn(727,ids);self.assertNotIn(728,ids)
        self.assertIn(725,ids);self.assertIn(726,ids)
        self.assertEqual(self.rt.service_candidates(723),[])
        self.assertEqual(self.rt.service_candidates(726),[726])
    def test_service_counts_keep_promo_zero(self):
        async def go():
            self.assertEqual(await self.rt.preview_counts('all'),(723,0))
            ids,d=await self.rt.service_preview();self.assertEqual((d['reachable'],d['unset']),(724,724))
            self.q.preference(1,False);self.q.preference(2,True)
            jid,n=await self.rt.service_enqueue(999,ids)
            self.assertEqual(n,722)
            self.assertEqual(self.q.preference_status(3),None)
            self.assertEqual(await self.rt.preview_counts('all'),(723,1))
            self.assertEqual(self.q.enqueue_service(999,[3,4]),(jid,n))
            self.assertEqual(len(self.q.reports()),1)
        asyncio.run(go())
    def test_723_service_batches(self):
        jid,n=self.q.enqueue_service(999,range(1,724));self.assertEqual(n,723)
        for size in [50]*14+[23]:
            rows=self.q.batch(time.time());self.assertEqual(len(rows),size)
            for j,u in rows:
                payload,_=self.q.claim(j,u);self.assertEqual(payload,{'kind':SERVICE_KIND});self.q.settle(j,u,'sent')
        report=self.q.reports()[0];self.assertEqual((report['sent'],report['total'],report['state']),(723,723,'complete'))
        self.assertEqual(self.q.audience_counts(range(1,724)),(723,0))
        self.assertEqual(self.q.enqueue_service(999,range(1,724)),(jid,723))
        with self.q.read() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM pending').fetchone()[0],0)
    def test_no_unbounded_service_content_or_test(self):
        with self.assertRaises(ValueError):self.q.enqueue('bypass','all',{'kind':SERVICE_KIND,'text':'promotion'},999,[1,2])
        with self.assertRaises(ValueError):self.q.enqueue('bypass','all',{'kind':SELF_TEST_KIND},999,[1,2])
        jid,n=self.q.enqueue_self_test(999,123);self.assertEqual(n,1)
        self.assertEqual(self.q.batch(time.time()),[(jid,999)])
        self.assertEqual(self.q.enqueue_self_test(999,123),(jid,1))
        self.assertIsNone(self.q.preference_status(999))
    def test_preference_recheck_and_snapshot(self):
        async def go():
            jid,n=await self.rt.service_enqueue(999,[1,2,3,723,724]);self.assertEqual(n,3)
            self.q.preference(1,False);self.q.preference(2,True)
            self.assertIsNone(self.q.claim(jid,1));self.assertIsNone(self.q.claim(jid,2))
            self.assertEqual(self.q.claim(jid,3)[0]['kind'],SERVICE_KIND)
            self.q.settle(jid,3,'sent')
            self.assertEqual(self.q.reports()[0]['skipped'],2)
        asyncio.run(go())
    def test_empty_service_can_retry(self):
        self.q.preference(1,False)
        self.assertEqual(self.q.enqueue_service(999,[1]),(None,0))
        self.assertIsNone(self.q.service_job())
        self.assertEqual(self.q.enqueue_service(999,[2])[1],1)
    def test_restart_inflight_not_resent(self):
        j,n=self.q.enqueue_service(999,[1,2,3]);self.q.claim(j,1);self.q.settle(j,1,'sent');self.q.claim(j,2)
        q2=Queue(self.path);self.assertEqual(q2.batch(time.time()),[(j,3)])
        self.assertEqual(q2.service_job()['uncertain'],1);self.assertEqual(q2.enqueue_service(999,[1,2,3]),(j,n))
    def test_actual_worker_service_rechecks_blocked(self):
        class Bot:
            def __init__(self):self.calls=[]
            async def send_message(self,chat_id,text,**kw):self.calls.append((chat_id,text))
        bot=Bot();ctx=SimpleNamespace(bot=bot)
        j,n=self.q.enqueue_service(999,[1,2,3]);self.q.preference(2,False)
        with sqlite3.connect(self.biz) as c:c.execute('INSERT INTO blocked_users VALUES(3)')
        asyncio.run(self.rt.worker(ctx))
        self.assertEqual(bot.calls[0],(1,SERVICE_TEXT));self.assertEqual(len(bot.calls),2)
        self.assertEqual(self.q.service_job()['sent'],1);self.assertEqual(self.q.service_job()['skipped'],2)
        self.assertIsNone(self.q.preference_status(1))
    def test_actual_worker_admin_self_test(self):
        class Bot:
            def __init__(self):self.calls=[]
            async def send_message(self,chat_id,text,**kw):self.calls.append((chat_id,text))
        bot=Bot();self.q.enqueue_self_test(999,123)
        asyncio.run(self.rt.worker(SimpleNamespace(bot=bot)))
        self.assertEqual(bot.calls[0],(999,SELF_TEST_TEXT));self.assertTrue(all(uid==999 for uid,_ in bot.calls))
        self.assertIsNone(self.q.preference_status(999))
    def test_admin_registration_and_confirm(self):
        # Real register/handler code with fake Telegram types. No network.
        import telegram
        telegram.InlineKeyboardButton=lambda text,callback_data:SimpleNamespace(text=text,callback_data=callback_data)
        telegram.InlineKeyboardMarkup=lambda rows:rows
        ext=ModuleType('telegram.ext')
        class Stop(Exception):pass
        class Cmd:
            def __init__(self,commands,callback):self.commands=commands;self.callback=callback
        class CB:
            def __init__(self,callback,pattern):self.callback=callback;self.pattern=pattern
        ext.CommandHandler=Cmd;ext.CallbackQueryHandler=CB;ext.ApplicationHandlerStop=Stop;sys.modules['telegram.ext']=ext
        handlers=[]
        app=SimpleNamespace(add_handler=lambda h,**kw:handlers.append(h),job_queue=SimpleNamespace(run_repeating=lambda *a,**kw:None))
        self.rt.api.update({'is_admin':lambda u:u.effective_user.id==999,'DATABASE':SimpleNamespace(is_turso=False)})
        self.rt.register(app)
        command=next(h.callback for h in handlers if isinstance(h,Cmd) and h.commands=='broadcastservice')
        callback=next(h.callback for h in handlers if isinstance(h,CB) and 'v403_service' in h.pattern)
        class Msg:
            async def reply_text(self,*a,**kw):self.reply=(a,kw)
        class Q:
            def __init__(self,data):self.data=data
            async def answer(self,*a,**kw):pass
            async def edit_message_text(self,*a,**kw):self.reply=a
        ctx=SimpleNamespace(user_data={})
        u=SimpleNamespace(effective_user=SimpleNamespace(id=999),effective_chat=SimpleNamespace(id=999,type='private'),effective_message=Msg())
        async def go():
            with self.assertRaises(Stop):await command(u,ctx)
            state=ctx.user_data['v403_service_preview'];self.assertEqual(len(state['ids']),724)
            self.assertEqual(self.q.reports(),[])
            u.callback_query=Q('v403_service:'+'a'*16)
            with self.assertRaises(Stop):await callback(u,ctx)
            self.assertEqual(self.q.reports(),[])
            u.callback_query=Q('v403_service:'+state['nonce'])
            with self.assertRaises(Stop):await callback(u,ctx)
            self.assertEqual(self.q.service_job()['total'],724)
            with self.assertRaises(Stop):await callback(u,ctx)
            self.assertEqual(len(self.q.reports()),1)
        asyncio.run(go())

if __name__=='__main__':unittest.main(verbosity=2)
