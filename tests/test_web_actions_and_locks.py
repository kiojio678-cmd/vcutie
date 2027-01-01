"""Offline checks with local SQLite, a real Linux wake signal and mock services."""
import ast
import asyncio
import gc
import hmac
import json
import logging
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

import web_action_events as events

ROOT = Path(__file__).resolve().parents[1]
BOT = ROOT / 'final_demo_bot_group_v9_final_railway.py'
WEB = ROOT / 'admin_web.py'
with patch.dict(sys.modules,{
    'telegram': NS(InlineKeyboardButton=Mock(), InlineKeyboardMarkup=Mock()),
    'telegram.error': NS(TelegramError=Exception),
}):
    from support_chat_interface import SupportChatInterface


class SupportLocks(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.ui=SupportChatInterface(None,1,None)
        self.elapsed=0
        self.ui._lock_clock=lambda:self.elapsed

    async def test_exact_expiry_and_refresh(self):
        async with self.ui.lock(10): pass
        async with self.ui.lock(20): pass
        self.elapsed=43199
        self.assertEqual(self.ui.cleanup_idle_locks(),0)
        async with self.ui.lock('10'): pass
        self.elapsed=43200
        self.assertEqual(self.ui.cleanup_idle_locks(),1)
        self.assertEqual(list(self.ui.locks),[10])
        self.elapsed+=43199
        self.assertEqual(self.ui.cleanup_idle_locks(),1)

    async def test_active_waiting_and_handoff(self):
        entered=asyncio.Event()
        leave=asyncio.Event()
        async def other():
            async with self.ui.lock(12):
                entered.set()
                await leave.wait()
        async with self.ui.lock(12):
            obj=self.ui.locks[12]
            task=asyncio.create_task(other())
            await asyncio.sleep(0)
            self.elapsed=90000
            self.assertEqual(self.ui.cleanup_idle_locks(),0)
            self.assertFalse(entered.is_set())
        self.assertEqual(self.ui.cleanup_idle_locks(),0)
        await asyncio.wait_for(entered.wait(),1)
        self.assertIs(self.ui.locks[12],obj)
        self.elapsed+=90000
        self.assertEqual(self.ui.cleanup_idle_locks(),0)
        leave.set()
        await task
        self.assertEqual(self.ui.cleanup_idle_locks(),0)
        self.elapsed+=43200
        self.assertEqual(self.ui.cleanup_idle_locks(),1)

    async def test_cancelled_waiter_and_exception(self):
        async def wait():
            async with self.ui.lock(1): pass
        with self.assertRaises(RuntimeError):
            async with self.ui.lock(1):
                task=asyncio.create_task(wait())
                await asyncio.sleep(0)
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                raise RuntimeError('cancel simulation')
        self.assertFalse(self.ui._lock_users)
        self.elapsed+=43200
        self.assertEqual(self.ui.cleanup_idle_locks(),1)

    async def test_10000_idle_locks_no_receipt_loss(self):
        self.ui._ack_bubbles[1]={'expires_at':time.monotonic()+200}
        for uid in range(10000):
            async with self.ui.lock(uid): pass
        self.assertEqual(len(self.ui.locks),10000)
        self.elapsed=43200
        self.assertEqual(self.ui.cleanup_idle_locks(),10000)
        gc.collect()
        self.assertFalse(self.ui.locks or self.ui._idle_locks or self.ui._lock_users)
        self.assertIn(1,self.ui._ack_bubbles)


class Jobs:
    def __init__(self):
        self.calls=[]
        self.called=asyncio.Event()
    def run_once(self,callback,**kwargs):
        self.calls.append((callback,kwargs))
        self.called.set()
    def get_jobs_by_name(self,name):
        return [c for c in self.calls if c[1]['name']==name]
    async def next(self):
        await asyncio.wait_for(self.called.wait(),2)
        func,opts=self.calls.pop(0)
        if not self.calls:
            self.called.clear()
        await func(NS(job_queue=self,bot=NS()))
        return opts


class Session(dict):
    permanent=False


class WebJobs(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        main=ast.parse(BOT.read_text(encoding='utf8'))
        web=ast.parse(WEB.read_text(encoding='utf8'))
        names={'local_web_actions_job','_web_local_action_finish','_manual_bundle_plan_queue','support_read_ram_cleanup_job'}
        nodes=[n for n in main.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name in names
               or isinstance(n,ast.Assign) and isinstance(n.value,ast.Name) and n.value.id=='local_web_actions_job']
        cls.botcode=compile(ast.Module(body=nodes,type_ignores=[]),str(BOT),'exec')
        cls.ddl=[n.value for n in ast.walk(main) if isinstance(n,ast.Constant) and isinstance(n.value,str)
                 and n.value.startswith('CREATE ') and ('web_local_actions' in n.value or 'scheduled_broadcasts' in n.value)]
        decls=[n for n in web.body if isinstance(n,ast.FunctionDef) and n.name in
               {'_wake_admin_actions','login','logout','_queue_local_action','nowiso'}]
        for n in decls:n.decorator_list=[]
        cls.webcode=compile(ast.Module(body=decls,type_ignores=[]),str(WEB),'exec')
        cls.inserts=[(n.name,ast.unparse(n)) for n in web.body if isinstance(n,ast.FunctionDef)
                     and ('INSERT INTO web_local_actions' in ast.unparse(n) or 'INSERT INTO scheduled_broadcasts' in ast.unparse(n))]
        cls.polls=[n.lineno for n in ast.walk(main) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute)
                   and n.func.attr=='run_repeating' and n.args and getattr(n.args[0],'id',None)=='local_web_actions_job']

    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path=Path(folder.name)/'local.db'
        self.trace=[]
        with closing(sqlite3.connect(self.path)) as c:
            for command in sorted(self.ddl,key=lambda q: 'INDEX' in q):c.execute(command)
            c.execute('CREATE TABLE users(user_id INTEGER PRIMARY KEY)')
            c.executemany('INSERT INTO users VALUES(?)',[(i,) for i in range(1,51)])
            c.commit()
        self.jobs=Jobs()
        self.session=Session()
        self.request=NS(method='POST',remote_addr='test',form={'username':'test','password':'correct-test'})
        self.env=dict(logging=logging,json=json,asyncio=asyncio,datetime=datetime,timezone=timezone,time=time,
                      secrets=secrets,hmac=hmac,flash=Mock(),redirect=lambda u:u,url_for=lambda u:u,
                      render_template=Mock(),_failed={},csrf=Mock(),request=self.request,session=self.session,
                      WEB_PASSWORD='correct-test',WEB_USERNAME='test',WEB_ADMIN_ACTIVE=True,
                      db=self.db, DATABASE=NS(config=NS(local_file=self.path)),notify_web_actions=events.notify,
                      _manual_bundle_plan_validation=Mock(),ADMIN_CHAT_ID=1,log_admin=Mock(),
                      _ADMIN_ACTIVATION_DURATIONS={},is_bot_blocked=lambda uid:False,
                      _lifetime_plan=lambda plan:{'products':('a',)},_lifetime_products_for_user=lambda uid:(),
                      _lifetime_grant_local=Mock(),_lifetime_send_delivery=AsyncMock(),
                      _web_validity_refresh=AsyncMock(return_value=(True,'ok')),scheduled_broadcast_job=AsyncMock(),
                      _master_parse_dt=datetime.fromisoformat, SUPPORT_CHAT_UI=Mock(),
                      _V40_RUNTIME=NS(schedule_retry_after={}))
        exec(self.webcode,self.env)
        exec(self.botcode,self.env)
        self.worker=events.WebActionEvents(self.path,self.db,self.jobs,self.env['local_web_actions_job'])
        self.env['_WEB_ACTION_EVENTS']=self.worker
        self.addCleanup(self.worker.close)

    def db(self,**kwargs):
        c=sqlite3.connect(self.path)
        c.set_trace_callback(self.trace.append)
        return c

    def sql(self,query,args=()):
        with closing(self.db()) as c:
            rows=c.execute(query,args).fetchall()
            c.commit()
            return rows

    async def test_no_periodic_queries_before_login_or_after_logout(self):
        self.assertEqual(self.polls,[])
        await self.worker.start()
        self.trace.clear()
        self.session['user_site_user_id']=12
        self.env['_wake_admin_actions']()
        self.request.form['password']='not-correct'
        self.env['login']()
        for _ in range(1440): self.worker.check_marker()
        await asyncio.sleep(.01)
        self.assertEqual((self.trace,self.jobs.calls),([],[]))
        self.request.form['password']='correct-test'
        self.assertEqual(self.env['login'](),'dashboard')
        self.worker.check_marker()
        await self.jobs.next()
        self.assertTrue(self.trace)
        self.env['logout']()
        self.trace.clear()
        for _ in range(1440): self.worker.check_marker()
        await asyncio.sleep(.01)
        self.assertEqual((self.trace,self.jobs.calls),([],[]))

    async def test_work_survives_logout_and_one_notification(self):
        await self.worker.start()
        self.session['admin_ok']=True
        self.env['_queue_local_action']('validity_refresh',12)
        self.env['logout']()
        self.worker.check_marker()
        await self.jobs.next()
        self.assertEqual(self.sql('SELECT status FROM web_local_actions'),[('completed',)])
        self.env['_web_validity_refresh'].assert_awaited_once()
        self.assertFalse(self.jobs.calls)

    async def test_restart_drains_more_than_one_specialized_batch(self):
        for uid in range(1,21):
            self.sql("INSERT INTO web_local_actions(kind,user_id,status,created_at,details) VALUES('admin_plan_activation',?,'pending','now',?)",
                     (uid,json.dumps({'plan_code':'album_275'})))
        await self.worker.start()
        for _ in range(3): await self.jobs.next()
        self.assertFalse(self.jobs.calls)
        self.assertEqual(self.env['_lifetime_grant_local'].call_count,20)
        self.assertEqual(self.sql('SELECT status,count(*) FROM web_local_actions GROUP BY status'),[('completed',20)])

    async def test_telegram_without_web_session(self):
        await self.worker.start()
        self.env['_manual_bundle_plan_queue'](9,'bbc_399')
        self.worker.check_marker()
        await self.jobs.next()
        self.assertEqual(self.sql('SELECT status FROM web_local_actions'),[('completed',)])
        self.env['_lifetime_grant_local'].assert_called_once()

    @unittest.skipUnless(sys.platform.startswith('linux'),'Railway Linux cross-process notification')
    async def test_real_cross_process_wake(self):
        await self.worker.start()
        self.assertIsNotNone(self.worker.fd)
        await asyncio.to_thread(subprocess.run,
            [sys.executable,'-c','from web_action_events import notify; import sys; notify(sys.argv[1])',str(self.path)],
            cwd=ROOT,check=True,timeout=5)
        await self.jobs.next()
        self.assertFalse(self.jobs.calls)

    async def test_marker_fallback_and_schedule_discovery(self):
        await self.worker.start()
        self.sql("INSERT INTO scheduled_broadcasts(target,message_text,run_at,status,created_at) VALUES('paid','test','2030-01-01T12:00:00+00:00','pending','now')")
        with patch.object(events,'_open_pipe',side_effect=OSError('busy')):
            events.notify(self.path)
        await self.env['support_read_ram_cleanup_job'](NS(job_queue=self.jobs))
        await self.jobs.next()
        self.assertEqual(len(self.jobs.get_jobs_by_name('scheduled_broadcast_1')),1)
        self.assertFalse(events._marker(self.path).exists())

    async def test_deferred_schedule_retry_only_after_backoff(self):
        retry=self.env['_V40_RUNTIME'].schedule_retry_after
        retry[11]=time.monotonic()+60
        tick=self.env['support_read_ram_cleanup_job']
        await tick(NS(job_queue=self.jobs))
        self.assertFalse(self.jobs.calls)
        retry[11]=time.monotonic()-2
        for _ in range(2): await tick(NS(job_queue=self.jobs))
        self.assertEqual(len(self.jobs.get_jobs_by_name('scheduled_broadcast_11')),1)
        self.assertFalse(retry)

    async def test_notifications_during_worker_coalesce(self):
        async def worker(context):
            for _ in range(5): self.worker.request()
        self.worker.worker=worker
        for _ in range(10):self.worker.request()
        self.assertEqual(len(self.jobs.calls),1)
        await self.jobs.next()
        self.assertEqual(len(self.jobs.calls),1)
        self.worker.worker=AsyncMock()
        await self.jobs.next()
        self.assertFalse(self.jobs.calls)

    async def test_idle_logged_in_session_has_no_polling(self):
        await self.worker.start()
        self.env['login']()
        self.worker.check_marker()
        await self.jobs.next()
        self.assertTrue(self.session['admin_ok'])
        self.trace.clear()
        for _ in range(1440):
            await self.env['support_read_ram_cleanup_job'](NS(job_queue=self.jobs))
        self.assertEqual(self.trace,[])
        self.assertFalse(self.jobs.calls)

    async def test_new_job_while_earlier_work_finishes(self):
        async def older_job(ctx):
            self.sql("INSERT INTO web_local_actions(kind,user_id,created_at) VALUES('validity_refresh',44,'now')")
            self.worker.request()
        self.worker.worker=older_job
        self.worker.request()
        await self.jobs.next()
        self.worker.worker=self.env['local_web_actions_job']
        await self.jobs.next()
        self.env['_web_validity_refresh'].assert_awaited_once()
        self.assertFalse(self.jobs.calls)

    async def test_queue_index_and_admin_commit_paths(self):
        self.assertEqual(len(self.inserts),5)
        for name,src in self.inserts:
            self.assertIn('_wake_admin_actions()',src,name)
            self.assertLess(src.index('.commit()'),src.index('_wake_admin_actions()'),name)
        query="EXPLAIN QUERY PLAN SELECT 1 FROM web_local_actions WHERE status='pending' LIMIT 1"
        self.assertIn('ix_web_action_pending',self.sql(query)[0][3])
