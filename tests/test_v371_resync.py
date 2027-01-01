import asyncio
import os
import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import membership_preview as m
N=types.SimpleNamespace
CREDS={'PERSONAL_SESSION':'fake-session','TELEGRAM_API_ID':'1','TELEGRAM_API_HASH':'fake-hash'}

class Stop(Exception): pass
class Bot:
    id=11
    def __init__(self,admin=True): self.admin=admin;self.sent=[]
    async def get_chat(self,id): return N(type='channel')
    async def get_chat_member(self,cid,uid): return N(status='administrator' if self.admin else 'member')

class ResyncTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.db=lambda:sqlite3.connect(Path(tmp.name)/'db.sqlite')
        self.c=m.Catalogue(self.db,77,{'MEMBERSHIP_PREVIEW_STORAGE_ID':'-100999','MEMBERSHIP_PREVIEW_ENABLED':'1'});self.assertTrue(self.c.initialize())
    def test_parse(self):
        self.assertEqual(m.parse_resync([])['mode'],'recent')
        self.assertEqual(m.parse_resync(['before','42'])['before'],42)
        self.assertEqual(m.parse_resync(['4-10'])['hi'],10)
        self.assertEqual(m.parse_resync(['MARATHI','4-10','APPROVED'])['tag'],'MARATHI')
        for bad in [['MARATHI','4-10'],['0-4'],['10-4'],['1-501'],['all'],['before','1'],['INVALID','4-10','APPROVED']]:
            with self.assertRaises(ValueError):m.parse_resync(bad)
    def test_metadata(self):
        self.assertEqual(m.history_metadata(N(id=4,video=True,raw_text='#PREVIEW #MARATHI')),(4,'video',['MARATHI'],False))
        self.assertEqual(m.history_metadata(N(id=11,raw_text='#PREVIEW #MARATHI')),(11,'text',[],True))
        self.assertEqual(m.history_metadata(N(id=12,raw_text='Details #PREVIEW #COMMON')),(12,'text',['COMMON'],False))
        self.assertEqual(m.history_metadata(N(id=13,media=True,raw_text='#PREVIEW #COMMON')),(13,'',[],False))
    def test_repeat_and_missing(self):
        rows=[(i,'video',['MARATHI'],False) for i in range(4,11)]
        self.assertEqual(self.c.resync_records(rows,m.parse_resync(['4-10']))['added'],7)
        self.assertEqual(self.c.resync_records(rows,m.parse_resync(['4-10']))['existing'],7)
        self.assertEqual(self.c.counts(),{'MARATHI':7})
        self.assertEqual(self.c.resync_records(rows[:3],m.parse_resync(['4-10']))['missing'],4)
        self.assertEqual(self.c.counts(),{'MARATHI':7})
    def test_manual_approved_range_and_scope(self):
        rows=[(4,'video',[],False),(5,'photo',[],False),(6,'text',[],False),(7,'video',[],False),(11,'video',[],False)]
        report=self.c.resync_records(rows,m.parse_resync(['MARATHI','4-10','APPROVED']))
        self.assertEqual(report['added'],3);self.assertEqual(report['missing'],3)
        self.assertEqual(self.c.rows('150'),[7,5,4]);self.assertEqual(self.c.rows('300'),[])
    def test_auto_requires_tags(self):
        report=self.c.resync_records([(4,'video',[],False)],m.parse_resync(['4']))
        self.assertEqual(report['skipped'],1);self.assertEqual(self.c.counts(),{})
    def test_disabled_preserved_and_test_removed(self):
        self.c.register(4,'video',['MARATHI']);self.c.register(4,'',[])
        self.c.register(12,'text',['MARATHI'])
        report=self.c.resync_records([(4,'video',['MARATHI'],False),(12,'text',[],True)],m.parse_resync([]))
        self.assertEqual(report['disabled'],1);self.assertEqual(self.c.counts(),{})
        self.c.resync_records([(4,'video',[],False)],m.parse_resync(['MARATHI','4','APPROVED']))
        self.assertEqual(self.c.counts(),{'MARATHI':1})
    async def test_new_tag_only_not_registered(self):
        msg=N(chat_id=-100999,chat=N(type='channel'),message_id=2,text='#PREVIEW #MARATHI')
        await self.c.observe(N(channel_post=msg),None)
        self.assertEqual(self.c.counts(),{})
    async def test_resync_read_only_report(self):
        fake=AsyncMock(return_value=([(i,'video',['MARATHI'],False) for i in range(4,11)],None))
        with patch.dict(os.environ,CREDS),patch.object(m,'read_history',fake):
            b=Bot();r=await self.c.resync(b,m.parse_resync(['4-10']))
        self.assertIn('#MARATHI: 7',r);self.assertIn('Scanned posts: 7',r);self.assertEqual(b.sent,[])
        fake.assert_awaited_once_with(-100999,m.parse_resync(['4-10']))
    async def test_permission_and_missing_session(self):
        with patch.dict(os.environ,CREDS),patch.object(m,'read_history',AsyncMock()) as r:
            self.assertIn('bot must be admin',await self.c.resync(Bot(False),m.parse_resync([])))
            r.assert_not_awaited()
        with patch.dict(os.environ,{'PERSONAL_SESSION':''}):
            self.assertIn('required',await self.c.resync(Bot(),m.parse_resync([])))
    async def test_flood_pause(self):
        class FloodWaitError(Exception):seconds=60
        with patch.dict(os.environ,CREDS),patch.object(m,'read_history',AsyncMock(side_effect=FloodWaitError())):
            self.assertIn('60 seconds',await self.c.resync(Bot(),m.parse_resync([])))
            self.assertIn('pause',await self.c.resync(Bot(),m.parse_resync([])))
    async def test_admin_command_and_authorization(self):
        replies=[];tasks=[]
        async def reply(text):replies.append(text)
        def create_task(coro,**kwargs):tasks.append(asyncio.create_task(coro))
        def u(id):return N(effective_user=N(id=id,is_bot=False),effective_chat=N(id=id,type='private'),effective_message=N(text='/previewresync 4-10',reply_text=reply))
        ctx=N(args=['4-10'],application=N(create_task=create_task),bot=Bot())
        with patch.dict(sys.modules,{'telegram.ext':N(ApplicationHandlerStop=Stop)}),patch.object(self.c,'resync',AsyncMock(return_value='finished')):
            with self.assertRaises(Stop):await self.c.admin(u(123),ctx)
            self.assertEqual(replies,[])
            with self.assertRaises(Stop):await self.c.admin(u(77),ctx)
            self.assertTrue(self.c.resync_busy)
            await asyncio.gather(*tasks)
        self.assertFalse(self.c.resync_busy);self.assertEqual(replies[-1],'finished')
    async def test_history_exact_channel_range_and_disconnect(self):
        channel=N(id=-100999,broadcast=True,left=False)
        class Client:
            def __init__(self,*args,**kwargs):self.disconnected=False;self.opts=None
            async def connect(self):pass
            async def is_user_authorized(self):return True
            async def get_entity(self,chat):raise ValueError('uncached')
            async def iter_dialogs(self,**kwargs):
                yield N(id=-100888,entity=None)
                yield N(id=-100999,entity=channel)
            async def iter_messages(self,entity,**opts):
                self.opts=opts
                assert entity is channel
                for i in range(10,3,-1):yield N(id=i,video=True,raw_text='#PREVIEW #MARATHI')
            async def disconnect(self):self.disconnected=True
        c=Client()
        with patch.dict(os.environ,CREDS),patch.dict(sys.modules,{'telethon':N(TelegramClient=lambda *a,**kw:c,utils=N(get_peer_id=lambda e:e.id)),'telethon.sessions':N(StringSession=lambda s:s)}):
            rows,next_cursor=await m.read_history(-100999,m.parse_resync(['4-10']))
        self.assertEqual(len(rows),7);self.assertIsNone(next_cursor);self.assertTrue(c.disconnected);self.assertEqual(c.opts,{'min_id':3,'max_id':11,'limit':7})

if __name__=='__main__':unittest.main()
