import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace,ModuleType
import sys,time
from priority_queue_v40 import Queue,Runtime

# Fake Telegram transport for local tests; never sends a real message.
class TelegramError(Exception):pass
class NetworkError(TelegramError):pass
class BadRequest(NetworkError):pass
class Forbidden(TelegramError):pass
class RetryAfter(TelegramError):
    retry_after=2
telegram=ModuleType('telegram'); telegram.MessageEntity=SimpleNamespace(de_json=lambda x,b:x)
errors=ModuleType('telegram.error')
for cls in (TelegramError,NetworkError,BadRequest,Forbidden,RetryAfter):setattr(errors,cls.__name__,cls)
sys.modules['telegram']=telegram;sys.modules['telegram.error']=errors

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'q.sqlite3';self.q=Queue(self.path)
        for i in range(1,126): self.q.preference(i,True)
    def tearDown(self):self.tmp.cleanup()
    def enqueue(self,ids=range(1,126)):
        return self.q.enqueue('same','all',{'kind':'text','text':'test'},999,ids)
    def test_batch_50_50_25(self):
        jid,n=self.enqueue();self.assertEqual(n,125)
        for size in (50,50,25):
            b=self.q.batch(time.time());self.assertEqual(len(b),size)
            for j,u in b:self.q.claim(j,u);self.q.settle(j,u,'sent')
        r=self.q.reports()[0];self.assertEqual((r['state'],r['sent']),('complete',125));self.assertFalse(self.q.batch(time.time()))
    def test_opt_in_dedupe(self):
        self.q.preference(1,False);a=self.enqueue([1,2,2,999]);b=self.enqueue([2,3]);self.assertEqual(a,b);self.assertEqual(a[1],1)
    def test_restart_no_duplicate(self):
        jid,n=self.enqueue(range(1,61));self.q.claim(jid,1);self.q.settle(jid,1,'sent');self.q.claim(jid,2)
        q=Queue(self.path);r=q.reports()[0];self.assertEqual((r['sent'],r['uncertain']),(1,1));self.assertEqual(q.batch(time.time())[0],(jid,3))
    def test_rate_limit(self):
        j,n=self.enqueue([1,2]);self.q.claim(j,1);self.q.settle(j,1,'retry',60);self.assertFalse(self.q.batch(time.time()));self.assertEqual(len(self.q.batch(time.time()+61)),2)
    def test_cancel(self):
        j,n=self.enqueue(range(1,61));self.q.claim(j,1);self.q.settle(j,1,'sent');self.assertEqual(self.q.cancel(j),59);r=self.q.reports()[0];self.assertEqual((r['state'],r['sent'],r['skipped']),('cancelled',1,59));self.assertFalse(self.q.batch(time.time()))
    def test_worker(self):
        import priority_queue_v40 as m
        m.SEND_INTERVAL=0
        class Bot:
            def __init__(self):self.calls=[];self.retry=True
            async def send_message(self,chat_id,text,**kw):
                if chat_id==3 and self.retry:self.retry=False;raise RetryAfter()
                self.calls.append(chat_id)
        j,n=self.enqueue(range(1,56));self.q.preference(2,False)
        rt=Runtime({},self.q);rt.reachable=lambda uid: True
        bot=Bot();ctx=SimpleNamespace(bot=bot)
        async def go():
            await rt.worker(ctx);self.assertEqual(bot.calls,[1]);self.assertTrue(self.q.paused(time.time()))
            with self.q.tx() as c:c.execute('UPDATE config SET value=0');c.execute('UPDATE pending SET due=0')
            await rt.worker(ctx);self.assertEqual(len(bot.calls),51)
            await rt.worker(ctx);self.assertEqual(len(bot.calls),55) # 54 opted/reachable sends + report
        asyncio.run(go());r=self.q.reports()[0];self.assertEqual((r['sent'],r['skipped']),(54,1));self.assertEqual(len(set(bot.calls)),len(bot.calls))
    def test_preview_723_empty_consent(self):
        q=Queue(Path(self.tmp.name)/'empty.sqlite3')
        rt=Runtime({'segment_users':lambda target:(target,[(i,None,None) for i in range(1,724)])},q)
        async def go():
            self.assertEqual(await rt.preview_counts('all'),(723,0))
            j,n=await rt.enqueue('zero','all',{'kind':'copy','chat':999,'message':1},999)
            self.assertEqual(n,0)
            self.assertEqual(q.reports()[0]['state'],'no_recipients')
            self.assertIn('NO ELIGIBLE',rt.enqueue_notice(j,n))
            self.assertFalse(q.batch(time.time()))
            self.assertEqual(q.unannounced()[0]['id'],j)
        asyncio.run(go())
    def test_preview_and_enqueue_same_filter(self):
        rt=Runtime({'segment_users':lambda target:(target,[(i,None,None) for i in [1,1,2,3,999]])},self.q)
        self.q.preference(2,False)
        async def go():
            self.assertEqual(await rt.preview_counts('all'),(4,2))
            j,n=await rt.enqueue('match','all',{'kind':'copy','chat':999,'message':1},999)
            self.assertEqual(n,2)
            self.assertEqual(self.q.batch(time.time()),[(j,1),(j,3)])
        asyncio.run(go())
    def test_old_empty_job_reclassified(self):
        q=Queue(self.path)
        j,n=q.enqueue('old','all',{'kind':'text','text':'test'},999,[999])
        with q.tx() as c:c.execute("UPDATE jobs SET state='complete' WHERE id=?",(j,))
        self.assertEqual(Queue(self.path).reports()[0]['state'],'no_recipients')
    def test_maintenance_serial(self):
        rt=Runtime({},self.q);events=[]
        async def job(c):events.append('start');await asyncio.sleep(.01);events.append('end')
        async def go():await asyncio.gather(rt.low(job)(None),rt.low(job)(None))
        asyncio.run(go());self.assertEqual(events,['start','end','start','end'])
if __name__=='__main__':unittest.main(verbosity=2)
