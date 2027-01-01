"""V40.4 compatibility tests. All recipients are synthetic; no network calls."""
import asyncio
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
import test_priority_queue_v40  # fake Telegram transport
import priority_queue_v40 as mod
from priority_queue_v40 import Queue,Runtime

class LegacyAudienceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/'queue.sqlite3'
        self.q=Queue(self.path,legacy_authorized=True)
        self.payload={'kind':'copy','chat':9999,'message':17}
    def tearDown(self):self.temp.cleanup()
    def test_original_723_authorized_15_batches_no_preference_writes(self):
        rt=Runtime({'segment_users':lambda target:(target,[(i,None,None) for i in range(1,724)])},self.q)
        async def run():
            d=await rt.preview_details('all')
            self.assertEqual((d['reachable'],d['eligible'],d['legacy'],d['opted_in']),(723,723,723,0))
            jid,n=await rt.enqueue('v39-copy','all',self.payload,9999)
            self.assertEqual(n,723)
            self.assertEqual(await rt.enqueue('v39-copy','all',self.payload,9999),(jid,723))
            return jid
        jid=asyncio.run(run());sizes=[];seen=set()
        while batch:=self.q.batch(time.time()):
            sizes.append(len(batch))
            for j,u in batch:
                self.assertEqual(j,jid);self.assertNotIn(u,seen);seen.add(u)
                p,attempt=self.q.claim(j,u)
                self.assertEqual((p['kind'],p['chat'],p['message']),('copy',9999,17))
                self.q.settle(j,u,'sent')
        self.assertEqual(sizes,[50]*14+[23]);self.assertEqual(seen,set(range(1,724)))
        self.assertEqual(self.q.reports()[0]['sent'],723)
        with self.q.read() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM pending').fetchone()[0],0)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM consent').fetchone()[0],0)
    def test_opt_out_before_enqueue_and_during_delivery(self):
        self.q.preference(2,False);self.q.preference(3,True)
        d=self.q.audience_details([1,2,3,4,4]);self.assertEqual((d['reachable'],d['eligible'],d['disabled'],d['legacy']),(4,3,1,2))
        j,n=self.q.enqueue('job','all',self.payload,9999,[1,2,3,4,4]);self.assertEqual(n,3)
        self.q.preference(4,False)
        self.assertIsNone(self.q.claim(j,4))
        self.assertIsNotNone(self.q.claim(j,1));self.q.settle(j,1,'sent')
        self.assertIsNotNone(self.q.claim(j,3));self.q.settle(j,3,'sent')
        r=self.q.reports()[0];self.assertEqual((r['sent'],r['skipped'],r['state']),(2,1,'complete'))
    def test_restart_and_explicit_mode_off(self):
        j,n=self.q.enqueue('job','all',self.payload,9999,[1,2,3,4]);self.assertEqual(n,4)
        self.q.preference(4,True)
        self.q.claim(j,1);self.q.settle(j,1,'sent');self.q.claim(j,2)
        q=Queue(self.path,legacy_authorized=True)
        self.assertEqual(q.batch(time.time()),[(j,3),(j,4)])
        self.assertEqual(q.reports()[0]['uncertain'],1)
        strict=Queue(self.path)
        self.assertIsNone(strict.claim(j,3));self.assertIsNotNone(strict.claim(j,4));strict.settle(j,4,'sent')
        r=strict.reports()[0];self.assertEqual((r['sent'],r['skipped'],r['uncertain']),(2,1,1))
    def test_notice_promise_is_preserved(self):
        self.q.preference(1,True)
        jid,n=self.q.enqueue_service(9999,[2,3]);self.assertEqual(n,2)
        d=self.q.audience_details([1,2,3]);self.assertFalse(d['legacy_active']);self.assertEqual(d['eligible'],1)
        self.q.claim(jid,2);self.q.settle(jid,2,'sent');self.q.cancel(jid)
        q=Queue(self.path,legacy_authorized=True)
        self.assertEqual(q.audience_counts([1,2,3]),(3,1))
    def test_old_jobs_never_expanded(self):
        q=Queue(self.path);q.preference(1,True)
        j,n=q.enqueue('old','all',self.payload,9999,[1,2,3]);self.assertEqual(n,1)
        q=Queue(self.path,legacy_authorized=True)
        self.assertEqual(q.enqueue('old','all',self.payload,9999,[1,2,3]),(j,1))
        self.assertEqual(q.batch(time.time()),[(j,1)])
    def test_fake_worker_exact_copy_and_live_reachability(self):
        db=self.path.parent/'business.sqlite3'
        with sqlite3.connect(db) as c:
            c.executescript('CREATE TABLE users(user_id INTEGER PRIMARY KEY,can_receive INTEGER); CREATE TABLE blocked_users(user_id INTEGER PRIMARY KEY);')
            c.executemany('INSERT INTO users VALUES(?,1)',[(1,),(2,),(3,)])
        rt=Runtime({'db':lambda:sqlite3.connect(db),'segment_users':lambda target:(target,[(1,),(2,),(3,)])},self.q)
        j,n=asyncio.run(rt.enqueue('worker','all',self.payload,9999));self.assertEqual(n,3)
        with sqlite3.connect(db) as c:c.execute('INSERT INTO blocked_users VALUES(2)')
        self.q.preference(3,False)
        class Bot:
            def __init__(self):self.copies=[];self.reports=[]
            async def copy_message(self,**kw):self.copies.append(kw)
            async def send_message(self,*a,**kw):self.reports.append((a,kw))
        bot=Bot();old=mod.SEND_INTERVAL;mod.SEND_INTERVAL=0
        try:asyncio.run(rt.worker(SimpleNamespace(bot=bot)))
        finally:mod.SEND_INTERVAL=old
        self.assertEqual(bot.copies,[{'chat_id':1,'from_chat_id':9999,'message_id':17}])
        self.assertEqual(len(bot.reports),1)
        r=self.q.reports()[0];self.assertEqual((r['sent'],r['skipped'],r['state']),(1,2,'complete'))
    def test_default_strict_mode_remains(self):
        q=Queue(self.path)
        self.assertEqual(q.audience_counts(range(1,724)),(723,0))
        q.preference(1,True);self.assertEqual(q.audience_counts(range(1,724)),(723,1))
    def test_legacy_marker_cannot_be_injected_by_payload(self):
        q=Queue(self.path);q.preference(1,True)
        j,n=q.enqueue('x','all',dict(self.payload,_legacy_v404=True),9999,[1,2]);self.assertEqual(n,1)
        with q.read() as c:
            import json
            self.assertNotIn('_legacy_v404',json.loads(c.execute('SELECT payload FROM jobs WHERE id=?',(j,)).fetchone()[0]))

if __name__=='__main__':unittest.main(verbosity=2)
