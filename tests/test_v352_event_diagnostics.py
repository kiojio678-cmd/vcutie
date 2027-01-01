from unittest.mock import AsyncMock,Mock
from types import SimpleNamespace as NS
from test_left_group_notification import V35Tests, OLD, MAIN
import sqlite3

class DiagnosticsTests(V35Tests):
    async def test_event_counters(self):
        for event in [self.event(cid=MAIN),self.event(actor=999),self.event(old='left',new='member'),self.event()]:
            await self.a.event(event,self.ctx)
        self.assertEqual(self.a.event_counts['received'],4)
        self.assertEqual(self.a.event_counts['configured'],3)
        self.assertEqual(self.a.event_counts['matched'],1)
        self.assertEqual(self.a.event_counts['recorded'],1)
        self.assertIn('actor_mismatch: 1',self.a.report())
        self.bot.send_message.assert_not_awaited()
    async def test_db_error_diagnostic(self):
        self.a.observe=Mock(side_effect=sqlite3.OperationalError('database is locked'))
        await self.a.event(self.event(),self.ctx)
        self.assertEqual(self.a.event_counts['matched'],1)
        self.assertEqual(self.a.event_counts['recorded'],0)
        self.assertIn('Last event issue: DB_BUSY',self.a.report())
        self.bot.send_message.assert_not_awaited()
    async def test_readonly_check(self):
        self.bot.get_me=AsyncMock(return_value=NS(id=99,username='TestBot'))
        self.bot.get_chat_member=AsyncMock(side_effect=[NS(status='administrator'),NS(status='member')])
        result=await self.a.check_groups(self.bot)
        self.assertIn('ADMIN OK',result)
        self.assertIn('NOT ADMIN (member)',result)
        self.assertIn('@TestBot',result)
        self.bot.send_message.assert_not_awaited()
