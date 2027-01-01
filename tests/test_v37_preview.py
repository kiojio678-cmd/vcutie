import asyncio
import os
import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from membership_preview import Catalogue, tags_from, kind_of, bind, STATE_KEY
from install_v37 import patch_main, patch_mirror

N=types.SimpleNamespace
class Stop(Exception): pass
class Button:
    def __init__(self,text,callback_data): self.text=text;self.callback_data=callback_data
class Markup:
    def __init__(self,rows):self.inline_keyboard=rows
class RetryAfter(Exception):retry_after=30
class Bot:
    def __init__(self):self.copied=[];self.messages=[];self.fail=None
    async def copy_message(self,**kwargs):
        if self.fail:raise self.fail
        self.copied.append(kwargs)
    async def send_message(self,uid,text,**kwargs):self.messages.append((uid,text,kwargs))

def update(data='plan_150',uid=7,kind='private'):
    async def answer(*args,**kwargs): pass
    return N(effective_user=N(id=uid,is_bot=False),effective_chat=N(id=uid,type=kind),
             callback_query=N(data=data,answer=answer))

class Tests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.db=lambda:sqlite3.connect(Path(self.tmp.name)/'test.db')
        self.env={'MEMBERSHIP_PREVIEW_STORAGE_ID':'-100999','MEMBERSHIP_PREVIEW_ENABLED':'1','MEMBERSHIP_PREVIEW_BATCH':'3'}
        self.cat=Catalogue(self.db,77,self.env);self.assertTrue(self.cat.initialize())
        self.ctx=N(bot=Bot(),user_data={},args=[])
        mod=N(InlineKeyboardButton=Button,InlineKeyboardMarkup=Markup)
        self.mods=patch.dict(sys.modules,{'telegram':mod,'telegram.ext':N(ApplicationHandlerStop=Stop)})
        self.mods.start();self.addCleanup(self.mods.stop)
    def test_tags(self):
        self.assertEqual(tags_from('#preview #Marathi #COMMON #nope'),['COMMON','MARATHI'])
        self.assertEqual(tags_from('#MARATHI'),[])
        self.assertEqual(tags_from('#PREVIEW #PREMIUM_extra'),[])
    def test_config_protection(self):
        c=Catalogue(self.db,77,self.env,forbidden=[-100999]);c.initialize();self.assertFalse(c.active)
    def test_unsafe_disabled_default(self):
        c=Catalogue(self.db,77,{});c.initialize();self.assertFalse(c.active)
    def test_isolation_and_common(self):
        for mid,tags in [(1,['MARATHI']),(2,['PREMIUM']),(3,['COMMON','MARATHI'])]: self.cat.register(mid,'video',tags)
        self.assertEqual(self.cat.rows('150'),[3,1]);self.assertEqual(self.cat.rows('649'),[3,2])
        self.assertEqual(self.cat.rows('399'),[3]);self.assertEqual(self.cat.rows('999'),[])
    def test_edit_and_remove(self):
        self.cat.register(1,'video',['MARATHI','COMMON']);self.cat.register(1,'video',['ALBUM'])
        self.assertEqual(self.cat.rows('150'),[]);self.assertEqual(self.cat.rows('275'),[1])
        self.cat.register(1,'',[]);self.assertEqual(self.cat.rows('275'),[])
    def test_unbounded_catalogue(self):
        for i in range(1,101):self.cat.register(i,'video',['MARATHI'])
        self.assertEqual(self.cat.counts()['MARATHI'],100)
        self.assertEqual(self.cat.rows('150'),[100,99,98,97])
        self.assertEqual(self.cat.rows('150',98),[97,96,95,94])
    async def test_new_and_edited_channel_posts(self):
        msg=N(chat_id=-100999,chat=N(type='channel'),message_id=1,caption='#PREVIEW #MARATHI',video=True)
        await self.cat.observe(N(channel_post=msg),self.ctx)
        self.assertEqual(self.cat.rows('150'),[1]);msg.caption='not approved'
        await self.cat.observe(N(edited_channel_post=msg),self.ctx);self.assertEqual(self.cat.rows('150'),[])
        msg.chat_id=-100998;msg.caption='#PREVIEW #MARATHI';await self.cat.observe(N(channel_post=msg),self.ctx);self.assertEqual(self.cat.rows('150'),[])
    async def test_automatic_and_more_no_duplicates(self):
        for i in range(1,8):self.cat.register(i,'video',['MARATHI'])
        await self.cat.selected(update(),self.ctx,'150');self.assertEqual([p['message_id'] for p in self.ctx.bot.copied],[7,6,5])
        state=self.ctx.user_data[STATE_KEY];state['last']-=3
        with self.assertRaises(Stop):await self.cat.more(update('pv37_more_'+state['token']),self.ctx)
        self.assertEqual([p['message_id'] for p in self.ctx.bot.copied],[7,6,5,4,3,2])
        self.assertTrue(all(p['protect_content'] and p['chat_id']==7 for p in self.ctx.bot.copied))
        await self.cat.selected(update(),self.ctx,'150');self.assertEqual(len(self.ctx.bot.copied),6)
    async def test_stale_buttons_do_not_open_previous_plan(self):
        self.cat.register(1,'video',['MARATHI']);self.cat.register(2,'video',['ALBUM'])
        await self.cat.selected(update(),self.ctx,'150');token=self.ctx.user_data[STATE_KEY]['token']
        await self.cat.selected(update('lifeplan_album_275'),self.ctx,'275')
        with self.assertRaises(Stop):await self.cat.more(update('pv37_more_'+token),self.ctx)
        self.assertEqual([p['message_id'] for p in self.ctx.bot.copied],[1,2])
    async def test_nonprivate_not_sent(self):
        self.cat.register(1,'video',['COMMON']);await self.cat.selected(update(kind='group'),self.ctx,'150');self.assertEqual(self.ctx.bot.copied,[])
    async def test_rate_limit(self):
        self.cat.register(1,'video',['COMMON']);self.ctx.bot.fail=RetryAfter()
        await self.cat.selected(update(),self.ctx,'150');self.assertGreater(self.cat.pause_until,0);self.assertIsNone(self.ctx.user_data[STATE_KEY]['before'])
    async def test_original_payment_first_and_eligibility(self):
        calls=[]
        async def base(u,c):calls.append('original')
        host={'db':self.db,'ADMIN_CHAT_ID':77,'plan_callback':base,'start':base,'lifetime_user_callback':base,'sixmonth_payment_callback':base,'getpremium_649_callback':base,'is_bot_blocked':lambda uid:False,'is_maintenance':lambda:False,'SIXMONTH_ENABLED':True,'_sxm_new_eligible':lambda uid:False,'_lifetime_plan':lambda code:None}
        with patch.dict(os.environ,self.env):cat=bind(host)
        cat.initialize();cat.register(1,'video',['COMMON'])
        await host['plan_callback'](update(),self.ctx);self.assertEqual(calls,['original']);self.assertEqual(len(self.ctx.bot.copied),1)
        await host['getpremium_649_callback'](update('getpremium_649'),self.ctx)
        await host['lifetime_user_callback'](update('lifeplan_album_275'),self.ctx)
        self.assertEqual(len(calls),3);self.assertEqual(len(self.ctx.bot.copied),1)
        host['is_bot_blocked']=lambda uid:True
        await host['plan_callback'](update('plan_300'),self.ctx);self.assertEqual(len(self.ctx.bot.copied),1)
    def test_mirror_idempotent(self):
        original="BUSINESS_TABLES=(\n    'users',\n)\n"
        patched=patch_mirror(original);self.assertEqual(patched.count("'membership_preview_content'"),1);self.assertEqual(patch_mirror(patched),patched)
    def test_installer_refuses_unknown_source(self):
        with self.assertRaises(ValueError):patch_main('print(1)')

if __name__=='__main__':unittest.main()
