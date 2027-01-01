import ast
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, AsyncMock
from types import SimpleNamespace as N
import membership_preview as m
from test_v37_preview import Bot, update, Button, Markup, Stop
import sys

EXPECTED = {'150':'MARATHI','275':'ALBUM','289':'SINGLE289','300':'PREMIUM','399':'BBC','499':'PREMIUM','550':'COMBO550','649':'PREMIUM','750':'COMBO'}

EXPECTED_GROUPS = {p: {t, 'COMMON'} for p,t in EXPECTED.items()}
EXPECTED_GROUPS['550'] = {'ALBUM','BBC','COMBO550','COMMON'}
EXPECTED_GROUPS['750'] = {'SINGLE289','ALBUM','BBC','COMBO','COMMON'}

class AllPlans(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.db=lambda:sqlite3.connect(Path(t.name)/'test.sqlite')
        self.env={'MEMBERSHIP_PREVIEW_STORAGE_ID':'-100999','MEMBERSHIP_PREVIEW_ENABLED':'1'}
        self.calls=[]
        async def original(u,c):self.calls.append('payment')
        self.host={k:original for k in ('plan_callback','start','lifetime_user_callback','sixmonth_payment_callback','getpremium_649_callback','single289_payment_callback')}
        self.host.update(db=self.db,ADMIN_CHAT_ID=77,is_bot_blocked=lambda uid:False,is_maintenance=lambda:False,SIXMONTH_ENABLED=True,SINGLE_289_ENABLED=True,_sxm_new_eligible=lambda uid:True,_sxm_had_full_combo=lambda uid:True,_lifetime_plan=lambda code:{'amount':1})
        with patch.dict(os.environ,self.env):self.cat=m.bind(self.host)
        self.assertTrue(self.cat.initialize())
        self.mods=patch.dict(sys.modules,{'telegram':N(InlineKeyboardButton=Button,InlineKeyboardMarkup=Markup),'telegram.ext':N(ApplicationHandlerStop=Stop)})
        self.mods.start();self.addCleanup(self.mods.stop)
        self.by_tag={tag:i for i,tag in enumerate(sorted(m.ALLOWED),1)}
        for tag,mid in self.by_tag.items():self.cat.register(mid,'video',[tag])
    def context(self,args=None):return N(bot=Bot(),user_data={},args=args or [])
    def test_registry_complete(self):
        self.assertEqual(m.PLAN_TAG,EXPECTED)
        self.assertEqual(set(m.CALLBACK_PLANS.values()),set(EXPECTED))
        self.assertEqual(set(m.START_PLANS.values()),set(EXPECTED))
    def test_new_tag_and_resync(self):
        for tag in ('SINGLE289','COMBO550'):
            self.assertEqual(m.tags_from('#PREVIEW #'+tag),[tag])
            self.assertEqual(m.parse_resync([tag,'4-10','APPROVED'])['tag'],tag)
    def test_catalogue_isolation_all_plans(self):
        for plan,tag in EXPECTED.items():
            self.assertEqual(set(self.cat.rows(plan,limit=20)),{self.by_tag[t] for t in EXPECTED_GROUPS[plan]})
    async def test_all_callbacks(self):
        for data,plan in m.CALLBACK_PLANS.items():
            handler=('single289_payment_callback' if data=='single289_payment' else 'lifetime_user_callback' if data.startswith('lifeplan_') else 'sixmonth_payment_callback' if data.startswith('sixmonth_') else 'getpremium_649_callback' if data=='getpremium_649' else 'plan_callback')
            ctx=self.context();await self.host[handler](update(data),ctx)
            self.assertEqual(set(x['message_id'] for x in ctx.bot.copied),set(sorted((self.by_tag[t] for t in EXPECTED_GROUPS[plan]),reverse=True)[:self.cat.page_size]),data)
            self.assertEqual(ctx.user_data[m.STATE_KEY]['plan'],plan)
        self.assertEqual(len(self.calls),len(m.CALLBACK_PLANS))
    async def test_all_deep_links(self):
        for data,plan in m.START_PLANS.items():
            ctx=self.context([data]);await self.host['start'](update(),ctx)
            self.assertEqual(set(x['message_id'] for x in ctx.bot.copied),set(sorted((self.by_tag[t] for t in EXPECTED_GROUPS[plan]),reverse=True)[:self.cat.page_size]),data)
    async def test_disabled_single_and_renewal(self):
        self.host['SINGLE_289_ENABLED']=False;self.host['_sxm_had_full_combo']=lambda uid:False
        for fn,arg in [('single289_payment_callback','single289_payment'),('sixmonth_payment_callback','sixmonth_renew')]:
            ctx=self.context();await self.host[fn](update(arg),ctx);self.assertFalse(ctx.bot.copied)
        for arg in ('single289','renew499'):
            ctx=self.context([arg]);await self.host['start'](update(),ctx);self.assertFalse(ctx.bot.copied)
    async def test_lifetime_admin_only_and_unavailable(self):
        for cfg in (None,{'admin_only':True}):
            self.host['_lifetime_plan']=lambda code:cfg
            ctx=self.context();await self.host['lifetime_user_callback'](update('lifeplan_combo_550'),ctx);self.assertFalse(ctx.bot.copied)
    async def test_menus_do_not_trigger_preview(self):
        for fn,arg in [('lifetime_user_callback','lifetime_menu'),('start','allplans')]:
            ctx=self.context([arg]);await self.host[fn](update(arg),ctx);self.assertFalse(ctx.bot.copied)

if __name__=='__main__':unittest.main()
