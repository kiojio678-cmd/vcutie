import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock
from left_personal_sender import PersonalSender, PersonalNoticeSkipped
from test_left_group_notification import V35Tests, ENV, OLD2

PERSONAL_ENV=dict(ENV, LEFT_MEMBER_DM_SENDER='personal', TELEGRAM_API_ID='123', TELEGRAM_API_HASH='test', PERSONAL_SESSION='test', LEFT_MEMBER_PERSONAL_ACCOUNT_ID='99')

class Client:
    def __init__(self, messages, dialog=True):
        self.messages=messages; self.dialog=dialog
        self.connect=AsyncMock();self.disconnect=AsyncMock()
        self.is_user_authorized=AsyncMock(return_value=True)
        self.get_me=AsyncMock(return_value=NS(id=99,bot=False))
        self.send_message=AsyncMock()
    async def iter_dialogs(self,limit):
        if self.dialog: yield NS(id=1,is_user=True,entity=NS(bot=False),input_entity='private-peer')
    async def iter_messages(self,peer,limit):
        for message in self.messages: yield message

def message(command,when=None):
    return NS(out=False,sender_id=1,raw_text=command,date=when or datetime.now(timezone.utc)-timedelta(minutes=1))

class PersonalTests(unittest.IsolatedAsyncioTestCase):
    async def test_consent_and_identity(self):
        c=Client([message('GROUP UPDATES ON')]);s=PersonalSender(PERSONAL_ENV,lambda:c)
        await s.send_requested(1,datetime.now(timezone.utc).isoformat(),'links',AsyncMock(return_value=True))
        c.send_message.assert_awaited_once(); c.disconnect.assert_awaited_once()
    async def test_missing_revoked_or_late_consent(self):
        for messages,dialog in [([],True),([message('STOP'),message('GROUP UPDATES ON')],True),([message('GROUP UPDATES ON',datetime.now(timezone.utc)+timedelta(minutes=1))],True),([message('GROUP UPDATES ON')],False)]:
            c=Client(messages,dialog);s=PersonalSender(PERSONAL_ENV,lambda:c)
            with self.assertRaises(PersonalNoticeSkipped):
                await s.send_requested(1,datetime.now(timezone.utc).isoformat(),'links',AsyncMock(return_value=True))
            c.send_message.assert_not_awaited();c.disconnect.assert_awaited_once()
    async def test_wrong_account_and_bot_optout(self):
        for wrong in (True,False):
            c=Client([message('GROUP UPDATES ON')]);s=PersonalSender(PERSONAL_ENV,lambda:c)
            if wrong:c.get_me.return_value=NS(id=100,bot=False)
            with self.assertRaises(PersonalNoticeSkipped):
                await s.send_requested(1,datetime.now(timezone.utc).isoformat(),'links',AsyncMock(return_value=wrong))
            c.send_message.assert_not_awaited()
    async def test_flood_stops(self):
        class FloodWaitError(Exception):pass
        c=Client([message('GROUP UPDATES ON')]);c.send_message.side_effect=FloodWaitError()
        s=PersonalSender(PERSONAL_ENV,lambda:c)
        with self.assertRaises(FloodWaitError):await s.send_requested(1,datetime.now(timezone.utc).isoformat(),'links',AsyncMock(return_value=True))
        self.assertTrue(s.paused)
        with self.assertRaises(PersonalNoticeSkipped):await s.send_requested(1,datetime.now(timezone.utc).isoformat(),'links',AsyncMock(return_value=True))
        c.send_message.assert_awaited_once()

class PersonalIntegrationTests(V35Tests):
    async def test_route_personal_no_fallback_dedup(self):
        self.a=self.make(PERSONAL_ENV);self.a.initialize();self.optin()
        c=Client([message('GROUP UPDATES ON')]);self.a.personal.factory=lambda:c
        await self.a.event(self.event(),self.ctx);await self.a.event(self.event(cid=OLD2),self.ctx)
        self.bot.send_message.assert_not_awaited();c.send_message.assert_awaited_once()
        self.assertEqual(self.rows('left_group_notice_delivery')[0][3],'sent')
        self.assertIn('Sender: personal',self.a.report())
    async def test_no_bot_optin_no_private_connection(self):
        self.a=self.make(PERSONAL_ENV);self.a.initialize();c=Client([message('GROUP UPDATES ON')]);self.a.personal.factory=lambda:c
        await self.a.event(self.event(),self.ctx)
        c.connect.assert_not_awaited();self.bot.send_message.assert_not_awaited()
    async def test_skipped_no_personal_consent(self):
        self.a=self.make(PERSONAL_ENV);self.a.initialize();self.optin();c=Client([]);self.a.personal.factory=lambda:c
        await self.a.event(self.event(),self.ctx)
        self.assertEqual(self.rows('left_group_notice_delivery')[0][3],'skipped')
        self.assertIn('NO_PERSONAL_CONSENT',self.a.report());c.send_message.assert_not_awaited()
