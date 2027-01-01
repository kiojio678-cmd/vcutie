"""Offline regression: real bridge source; mock Telegram and network only."""
import ast
import os
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
from route_auth import make_header, parse_header

ROOT = Path(__file__).resolve().parents[1]
TREE = ast.parse((ROOT / 'indian_masala_demo_bridge.py').read_text(encoding='utf-8'))
TREE.body = [n for n in TREE.body if not (
    isinstance(n, ast.ImportFrom) and n.module.startswith('telegram')
    or isinstance(n, ast.Import) and any(a.name == 'httpx' for a in n.names)
)]
class Stop(Exception): pass
class Filter:
    def __and__(self, other): return self
    def __invert__(self): return self
class Handler:
    def __init__(self, *args, **kwargs): self.args, self.kwargs = args, kwargs
F = Filter()
ENV = dict(__name__='bridge_under_test', ApplicationHandlerStop=Stop,
           CommandHandler=Handler, MessageHandler=Handler,
           filters=NS(ChatType=NS(PRIVATE=F), REPLY=F, COMMAND=F))
exec(compile(TREE, 'indian_masala_demo_bridge.py', 'exec'), ENV)
SECRET = 'offline-secret-' + 'z' * 40
CUSTOMER = 3210987654
TICKET = '0123456789ab'
BOT = 999
ADMIN = 123

class Support(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        p = patch.dict(os.environ, {'DEMO_BOT_TOKEN':'test-token',
                      'DEMO_BRIDGE_SECRET':SECRET, 'DEMO_ASSISTANT_ADMIN_IDS':'123,124,125',
                      'ADMIN_CHAT_ID':'123'}, clear=True)
        p.start(); self.addCleanup(p.stop)
        self.send = AsyncMock(return_value=42)
        self.api = AsyncMock(return_value=55)
        self.app = NS(bot_data={}, handlers=[])
        self.app.add_handler = lambda h, group=0: self.app.handlers.append((h,group))
        self.ctx = NS(application=self.app, bot=NS(id=BOT))
    def update(self, *, source=None, actor=ADMIN, sender=BOT, media=False, mid=42, edited=False):
        orig = NS(from_user=NS(id=sender), text=None if media else source,
                  caption=source if media else None, message_id=9)
        msg = NS(reply_to_message=orig, text='Test answer', message_id=mid,
                 reply_text=AsyncMock())
        return NS(effective_user=NS(id=actor), effective_message=msg,
                  effective_chat=NS(type='private',id=actor),
                  edited_message=msg if edited else None), msg
    async def test_signed_text_and_caption_alerts(self):
        for media, actor in [(False,123),(True,124),(False,125)]:
            with self.subTest(media=media,actor=actor):
                u,m = self.update(source=make_header(SECRET,TICKET,CUSTOMER)+'\nCustomer question',media=media,actor=actor)
                with patch.dict(ENV, {'_send_customer':self.send}):
                    with self.assertRaises(Stop): await ENV['_reply'](u,self.ctx)
                self.send.assert_awaited_with(m,self.ctx,CUSTOMER)
                self.assertIn(make_header(SECRET,TICKET,CUSTOMER),m.reply_text.call_args.args[0])
    async def test_normal_main_bot_reply_falls_through(self):
        u,m=self.update(source='Ordinary Main Bot support')
        with patch.dict(ENV,{'_send_customer':self.send}): await ENV['_reply'](u,self.ctx)
        self.send.assert_not_awaited();m.reply_text.assert_not_awaited()
    async def test_forged_user_message_cannot_route(self):
        u,m=self.update(source=make_header(SECRET,TICKET,CUSTOMER),sender=54321)
        with patch.dict(ENV,{'_send_customer':self.send}): await ENV['_reply'](u,self.ctx)
        self.send.assert_not_awaited();m.reply_text.assert_not_awaited()
    async def test_signature_mismatch_fails_closed(self):
        u,m=self.update(source=make_header('other-key',TICKET,CUSTOMER))
        with patch.dict(ENV,{'_send_customer':self.send}):
            with self.assertRaises(Stop): await ENV['_reply'](u,self.ctx)
        self.send.assert_not_awaited();self.assertIn('signature invalid',m.reply_text.call_args.args[0])
    async def test_missing_config_fails_closed(self):
        u,m=self.update(source=make_header(SECRET,TICKET,CUSTOMER))
        with patch.dict(os.environ,{'DEMO_BOT_TOKEN':''}),patch.dict(ENV,{'_send_customer':self.send}):
            with self.assertRaises(Stop): await ENV['_reply'](u,self.ctx)
        self.send.assert_not_awaited();self.assertIn('DEMO_BOT_TOKEN',m.reply_text.call_args.args[0])
    async def test_unconfigured_admin_does_not_reach_legacy_lookup(self):
        u,m=self.update(source=make_header(SECRET,TICKET,CUSTOMER),actor=ADMIN)
        with patch.dict(os.environ,{'DEMO_ASSISTANT_ADMIN_IDS':''}),patch.dict(ENV,{'_send_customer':self.send}):
            with self.assertRaises(Stop): await ENV['_reply'](u,self.ctx)
        self.send.assert_not_awaited();self.assertIn('DEMO_ASSISTANT_ADMIN_IDS',m.reply_text.call_args.args[0])
    async def test_retry_after_delivery_failure(self):
        u,m=self.update(source=make_header(SECRET,TICKET,CUSTOMER))
        with patch.dict(ENV,{'_send_customer':AsyncMock(side_effect=ENV['BridgeDeliveryError']('retry'))}):
            with self.assertRaises(Stop): await ENV['_reply'](u,self.ctx)
        self.assertIn('Could not deliver',m.reply_text.call_args.args[0]);self.assertFalse(self.app.bot_data[ENV['STATE_KEY']])
        with patch.dict(ENV,{'_send_customer':self.send}):
            with self.assertRaises(Stop): await ENV['_reply'](u,self.ctx)
        self.send.assert_awaited_once()
    async def test_duplicate_reply_does_not_resend(self):
        u,m=self.update(source=make_header(SECRET,TICKET,CUSTOMER))
        with patch.dict(ENV,{'_send_customer':self.send}):
            for _ in range(2):
                with self.assertRaises(Stop): await ENV['_reply'](u,self.ctx)
        self.send.assert_awaited_once();self.assertIn('already handled',m.reply_text.call_args.args[0])
    async def test_edited_reply_not_resent(self):
        u,m=self.update(source=make_header(SECRET,TICKET,CUSTOMER),edited=True)
        with patch.dict(ENV,{'_send_customer':self.send}):
            with self.assertRaises(Stop): await ENV['_reply'](u,self.ctx)
        self.send.assert_not_awaited()
    async def test_status_ready_and_owner_missing_config(self):
        u,m=self.update()
        with self.assertRaises(Stop): await ENV['_status'](u,self.ctx)
        self.assertIn('Config: READY',m.reply_text.call_args.args[0])
        with patch.dict(os.environ,{'DEMO_ASSISTANT_ADMIN_IDS':''}):
            with self.assertRaises(Stop): await ENV['_status'](u,self.ctx)
        self.assertIn('MISSING:',m.reply_text.call_args.args[0]);self.assertIn('Reply access for this account: NO',m.reply_text.call_args.args[0])
    async def test_same_bot_token_rejected(self):
        u,m=self.update(source=make_header(SECRET,TICKET,CUSTOMER))
        with patch.dict(os.environ,{'BOT_TOKEN':'test-token'}),patch.dict(ENV,{'_send_customer':self.send}):
            with self.assertRaises(Stop): await ENV['_reply'](u,self.ctx)
        self.send.assert_not_awaited();self.assertIn('must differ',m.reply_text.call_args.args[0])
    async def test_text_uses_demo_bot_and_customer_prompt(self):
        _,m=self.update()
        with patch.dict(ENV,{'_telegram_api':self.api}):
            self.assertEqual(await ENV['_send_customer'](m,self.ctx,CUSTOMER),55)
        self.assertEqual(self.api.call_args.args,('sendMessage',))
        payload=self.api.call_args.kwargs['payload'];self.assertEqual(payload['chat_id'],CUSTOMER);self.assertTrue(payload['reply_markup']['force_reply'])
    def test_registration_priority_and_idempotence(self):
        ENV['install_main_bot_bridge'](self.app);ENV['install_main_bot_bridge'](self.app)
        self.assertEqual(len(self.app.handlers),2)
        self.assertLess(self.app.handlers[1][1],-80)
    def test_real_entrypoint_has_all_hooks(self):
        tree=ast.parse((ROOT/'final_demo_bot_group_v9_final_railway.py').read_text(encoding='utf-8'))
        main=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='main')
        def calls(name): return [n for n in ast.walk(main) if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id==name]
        polling=[n for n in ast.walk(main) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=='run_polling']
        self.assertEqual(len(polling),1)
        for hook in ('install_main_bot_bridge','install_permanent_video_post','install_lifetime_access_audit','_cma_install'):
            found=calls(hook);self.assertEqual(len(found),1,hook);self.assertLess(found[0].lineno,polling[0].lineno)
        # Import must also be present, not just a call in comments.
        self.assertTrue(any(isinstance(n,ast.ImportFrom) and n.module=='indian_masala_demo_bridge' and any(a.name=='install_main_bot_bridge' for a in n.names) for n in main.body))
        self.assertIsNotNone(parse_header(SECRET,make_header(SECRET,TICKET,CUSTOMER)))

if __name__=='__main__': unittest.main()
