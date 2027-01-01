import sys, types
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch
from test_left_group_notification import V35Tests as Base, OLD, OLD2, MAIN

class ServiceTests(Base):
    def service(self,uid=1,cid=OLD,actor=None,kind='supergroup',sender_chat=None,date=None):
        return NS(message=NS(chat=NS(id=cid,type=kind),left_chat_member=NS(id=uid,is_bot=False),
                   from_user=NS(id=uid if actor is None else actor),sender_chat=sender_chat,
                   date=date or datetime.now(timezone.utc)))
    async def test_service_fallback_and_dedup_across_sources(self):
        self.optin();self.bot.get_chat_member=AsyncMock(return_value=NS(status='left'))
        e=self.service();await self.a.raw_observer(e,self.ctx);await self.a.route_event(e,self.ctx)
        normal=self.event(cid=OLD2);await self.a.raw_observer(normal,self.ctx);await self.a.route_event(normal,self.ctx)
        self.assertEqual(self.a.raw_counts['left_service'],1);self.assertEqual(self.a.raw_counts['chat_member'],1)
        self.assertEqual(self.a.event_counts['recorded'],2);self.bot.send_message.assert_awaited_once()
    async def test_service_without_consent_no_send(self):
        self.bot.get_chat_member=AsyncMock(return_value=NS(status='left'))
        await self.a.route_event(self.service(),self.ctx)
        self.assertEqual(self.a.event_counts['recorded'],1);self.bot.send_message.assert_not_awaited()
    async def test_service_reject_admin_remove_stale_and_anonymous(self):
        self.optin();self.bot.get_chat_member=AsyncMock(return_value=NS(status='left'))
        for e in (self.service(actor=99),self.service(cid=MAIN),self.service(kind='channel'),self.service(sender_chat=NS(id=OLD)),self.service(date=datetime.now(timezone.utc)-timedelta(minutes=20))):
            await self.a.route_event(e,self.ctx)
        self.bot.get_chat_member.assert_not_awaited();self.bot.send_message.assert_not_awaited()
    async def test_service_verify_current_status(self):
        self.optin();self.bot.get_chat_member=AsyncMock(side_effect=[NS(status='kicked'),NS(status='member'),RuntimeError('private')])
        for _ in range(3): await self.a.route_event(self.service(),self.ctx)
        self.assertEqual(self.a.event_counts['service_unverified'],3);self.bot.send_message.assert_not_awaited()
    async def test_raw_observer_only_and_separate_registration(self):
        e=self.event();await self.a.raw_observer(e,self.ctx)
        self.assertEqual(self.a.raw_counts['chat_member'],1);self.assertEqual(self.a.event_counts['received'],0)
        telegram=types.ModuleType('telegram');telegram.Update=object
        ext=types.ModuleType('telegram.ext');ext.TypeHandler=lambda typ,callback:NS(callback=callback);ext.CommandHandler=lambda cmds,callback:NS(callback=callback)
        app=NS(add_handler=Mock())
        with patch.dict(sys.modules,{'telegram':telegram,'telegram.ext':ext}):
            self.a.install(app);self.a.install(app)
        self.assertEqual([c.kwargs['group'] for c in app.add_handler.call_args_list],[-29,-1001,-32]);self.bot.send_message.assert_not_awaited()
