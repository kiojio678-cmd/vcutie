"""V35 tests use actual SQLite and fake Telegram; no network or live messages."""
import asyncio
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

from left_group_notification import LeftGroupNotification
from local_cloud_mirror import LocalCloudRowMirror

OLD, OLD2, MAIN, SUB = -1001234567890,-1001234567891,-1001234567892,-1001234567893
ENV = dict(LEFT_MEMBER_AUTO_DM_ENABLED='1', LEFT_MEMBER_OLD_GROUP_IDS=f'{OLD},{OLD2}',
           LEFT_MEMBER_NEW_MAIN_GROUP_ID=str(MAIN),LEFT_MEMBER_NEW_SUB_GROUP_ID=str(SUB),
           LEFT_MEMBER_NEW_MAIN_GROUP_LINK='https://t.me/+exampleMain',
           LEFT_MEMBER_NEW_SUB_GROUP_LINK='https://t.me/+exampleSub')

class NetworkError(Exception): pass
class Forbidden(Exception): pass
class RetryAfter(Exception): retry_after=60

class V35Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'db.sqlite'
        self.connect=lambda:sqlite3.connect(self.path,timeout=10)
        with closing(self.connect()) as c,c:
            c.execute('CREATE TABLE users(user_id INTEGER PRIMARY KEY,can_receive INTEGER)')
            c.executemany('INSERT INTO users VALUES(?,?)',[(1,1),(2,1),(3,1),(4,0),(5,1),(6,1)])
            c.execute('CREATE TABLE blocked_users(user_id INTEGER PRIMARY KEY)')
            c.execute('INSERT INTO blocked_users VALUES(5)')
            c.execute('CREATE TABLE subscriptions(user_id INTEGER PRIMARY KEY,expiry TEXT)')
            c.execute("INSERT INTO subscriptions VALUES(1,'2030-01-01')")
        self.a=self.make();self.a.initialize()
        self.bot=NS(send_message=AsyncMock());self.ctx=NS(bot=self.bot)

    def make(self,env=ENV):
        a=LeftGroupNotification(self.connect,99,env)
        a.keyboard=Mock(return_value='buttons')
        return a

    def optin(self,uid=1):
        self.assertEqual(self.a.preference(uid,True),'ON')

    def event(self,uid=1,cid=OLD,old='member',new='left',actor=None,date=None,is_bot=False):
        u=NS(id=uid,is_bot=is_bot)
        return NS(chat_member=NS(chat=NS(id=cid),old_chat_member=NS(status=old,user=u),
                   new_chat_member=NS(status=new,user=u),from_user=NS(id=uid if actor is None else actor),
                   date=date or datetime.now(timezone.utc)))

    def rows(self,table):
        with closing(self.connect()) as c:return c.execute('SELECT * FROM '+table).fetchall()

    async def test_consented_notice_and_dedup_after_restart(self):
        self.optin();e=self.event();await self.a.event(e,self.ctx);await self.a.event(e,self.ctx)
        b=self.make();b.initialize();await b.event(self.event(cid=OLD2),self.ctx)
        self.bot.send_message.assert_awaited_once()
        self.assertEqual(self.bot.send_message.call_args.kwargs['chat_id'],1)
        self.assertEqual(len(self.rows('left_group_notice_events')),2)
        self.assertEqual(self.rows('left_group_notice_delivery')[0][3],'sent')
        self.assertEqual(self.rows('subscriptions'),[(1,'2030-01-01')])

    async def test_no_consent_is_observed_but_never_messaged(self):
        await self.a.event(self.event(),self.ctx)
        self.bot.send_message.assert_not_awaited()
        self.assertEqual(len(self.rows('left_group_notice_events')),1)
        self.assertEqual(self.rows('left_group_notice_delivery'),[])

    async def test_ignore_kicks_bans_other_groups_join_and_bot(self):
        self.optin()
        for e in [self.event(actor=999),self.event(new='kicked'),self.event(cid=MAIN),self.event(old='left',new='member'),self.event(old='left'),self.event(is_bot=True)]:
            await self.a.event(e,self.ctx)
        self.bot.send_message.assert_not_awaited();self.assertEqual(self.rows('left_group_notice_events'),[])

    async def test_optout_and_no_historical_send(self):
        self.optin();old_event=self.event(date=datetime.now(timezone.utc)-timedelta(minutes=20));await self.a.event(old_event,self.ctx)
        self.a.preference(1,False);await self.a.event(self.event(),self.ctx)
        self.bot.send_message.assert_not_awaited()
        self.assertEqual(len(self.rows('left_group_notice_events')),1)

    async def test_consent_must_predate_event(self):
        e=self.event();self.optin();await self.a.event(e,self.ctx)
        self.bot.send_message.assert_not_awaited()

    async def test_unreachable_blocked_unknown(self):
        for uid in (4,5,9):
            self.assertIn('/start',self.a.preference(uid,True));await self.a.event(self.event(uid=uid),self.ctx)
        self.bot.send_message.assert_not_awaited()

    async def test_unsubscribe_after_claim_skips(self):
        self.optin()
        self.a.still_eligible=Mock(return_value=False)
        await self.a.event(self.event(),self.ctx)
        self.bot.send_message.assert_not_awaited();self.assertEqual(self.rows('left_group_notice_delivery')[0][3],'skipped')

    async def test_network_error_no_duplicate_retry(self):
        self.optin();self.bot.send_message.side_effect=NetworkError('ambiguous')
        await self.a.event(self.event(),self.ctx)
        self.bot.send_message.side_effect=None
        await self.a.event(self.event(cid=OLD2),self.ctx)
        self.bot.send_message.assert_awaited_once();self.assertEqual(self.rows('left_group_notice_delivery')[0][3],'uncertain')

    async def test_floodwait_pauses_others(self):
        self.optin();self.optin(2);self.bot.send_message.side_effect=RetryAfter()
        await self.a.event(self.event(),self.ctx);await self.a.event(self.event(uid=2),self.ctx)
        self.bot.send_message.assert_awaited_once();self.assertEqual(self.rows('left_group_notice_delivery')[0][3],'failed')
        self.assertEqual(len(self.rows('left_group_notice_events')),2)

    async def test_concurrent_duplicate_is_atomic(self):
        self.optin();b=self.make();b.initialize()
        await asyncio.gather(self.a.event(self.event(),self.ctx),b.event(self.event(cid=OLD2),self.ctx))
        self.bot.send_message.assert_awaited_once()

    async def test_off_and_invalid_config(self):
        self.optin()
        for e in [dict(ENV,LEFT_MEMBER_AUTO_DM_ENABLED='0'),dict(ENV,LEFT_MEMBER_NEW_MAIN_GROUP_LINK='https://other.com/'),dict(ENV,LEFT_MEMBER_OLD_GROUP_IDS=f'{MAIN},{OLD}'),dict(ENV,LEFT_MEMBER_OLD_GROUP_IDS=f'{OLD},bad')]:
            b=self.make(e);b.initialize();self.assertFalse(b.enabled);await b.event(self.event(),self.ctx)
        self.bot.send_message.assert_not_awaited();self.assertEqual(self.rows('left_group_notice_events'),[])

    def test_additive_idempotent_schema_and_mirror(self):
        self.optin();self.a.initialize()
        mirror=LocalCloudRowMirror(NS(_raw=self.connect))
        self.assertTrue({'left_group_notice_preferences','left_group_notice_events','left_group_notice_delivery'}<=set(mirror.initialize()))
        self.a.observe(OLD,1,datetime.now(timezone.utc).isoformat())
        with closing(self.connect()) as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM _railway_local_row_sync_pending WHERE table_name='left_group_notice_events'").fetchone()[0],1)
        self.assertEqual(self.a.preference(1),'ON')

    def test_exact_two_buttons(self):
        import types,sys
        telegram=types.ModuleType('telegram')
        telegram.InlineKeyboardButton=lambda text,url:NS(text=text,url=url)
        telegram.InlineKeyboardMarkup=lambda rows:NS(inline_keyboard=rows)
        a=LeftGroupNotification(self.connect,99,ENV)
        with patch.dict(sys.modules,{'telegram':telegram}):
            rows=a.keyboard().inline_keyboard
        self.assertEqual([row[0].url for row in rows],[ENV['LEFT_MEMBER_NEW_SUB_GROUP_LINK'],ENV['LEFT_MEMBER_NEW_MAIN_GROUP_LINK']])

if __name__=='__main__': unittest.main()
