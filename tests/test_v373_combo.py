import sqlite3,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace as N
from unittest.mock import patch
import sys
import membership_preview as m
from test_v37_preview import Bot,Button,Markup,Stop,update

class ComboTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.cat=m.Catalogue(lambda:sqlite3.connect(Path(temp.name)/'test.db'),77,{'MEMBERSHIP_PREVIEW_STORAGE_ID':'-100999','MEMBERSHIP_PREVIEW_ENABLED':'1','MEMBERSHIP_PREVIEW_BATCH':'3'})
        self.assertTrue(self.cat.initialize())
        self.mods=patch.dict(sys.modules,{'telegram':N(InlineKeyboardButton=Button,InlineKeyboardMarkup=Markup),'telegram.ext':N(ApplicationHandlerStop=Stop)})
        self.mods.start();self.addCleanup(self.mods.stop)
    def test_reuse_components_without_combo_uploads(self):
        for i,tag in enumerate(['ALBUM','SINGLE289','BBC'],1):self.cat.register(i,'video',[tag])
        self.assertEqual(self.cat.rows('750'),[3,2,1])
        self.assertEqual(self.cat.rows('550'),[3,1])
        self.assertEqual(self.cat.rows('289'),[2])
    def test_legacy_combo_tags_and_no_cross_leak(self):
        for i,tag in enumerate(['ALBUM','BBC','SINGLE289','COMBO','COMBO550','MARATHI','PREMIUM'],1):self.cat.register(i,'photo',[tag])
        self.assertEqual(self.cat.rows('750',limit=20),[4,3,2,1])
        self.assertEqual(self.cat.rows('550',limit=20),[5,2,1])
        self.assertEqual(self.cat.rows('275'),[1])
    async def test_dedup_and_pagination(self):
        for mid,tags in [(1,['ALBUM']),(2,['BBC']),(3,['SINGLE289','ALBUM']),(4,['COMMON','BBC']),(5,['COMBO']),(6,['PREMIUM']),(7,['COMBO550'])]:self.cat.register(mid,'photo',tags)
        ctx=N(bot=Bot(),user_data={})
        await self.cat.selected(update('lifeplan_combo_750'),ctx,'750')
        self.assertEqual([p['message_id'] for p in ctx.bot.copied],[5,4,3])
        state=ctx.user_data[m.STATE_KEY];state['last']-=3
        with self.assertRaises(Stop):await self.cat.more(update('pv37_more_'+state['token']),ctx)
        self.assertEqual([p['message_id'] for p in ctx.bot.copied],[5,4,3,2,1])
    def test_removed_component_not_shared(self):
        self.cat.register(1,'video',['ALBUM']);self.cat.register(1,'',[])
        self.assertEqual(self.cat.rows('750'),[])
        self.assertEqual(self.cat.rows('550'),[])
