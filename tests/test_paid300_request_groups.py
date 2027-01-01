"""Exercise the real registry and stacked join handlers without starting polling."""
import ast
import asyncio
from contextlib import closing
from datetime import datetime, timedelta, timezone
import html
import logging
import os
from pathlib import Path
import re
import sqlite3
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, AsyncMock, patch
import sys

import group_access_rules as group_rules
from database_backend import LocalConnection, STATE

BOT = Path(__file__).resolve().parents[1]/'final_demo_bot_group_v9_final_railway.py'
SRC = BOT.read_text(encoding='utf-8')
TREE = ast.parse(SRC)
CID = -1001112223334
OWNER = 901
UID = 801
LINK = 'https://t.me/+test_request'
class TelegramFailure(Exception): pass

FUNCS = set("""
    is_admin is_bot_blocked current_paid_plan _sc_parse_dt _registered_chat_scope
    _access_chat_rows _all_access_chat_ids _plan300_only_chat_ids _plan150_chat_ids
    _expected_chat_ids_for_plan upgrade_access_chat_registry_schema upgrade_member_sync_schema
    upgrade_paid_access_recovery_schema _paid_recovery_candidates _paid_recovery_pending_group_rows
    _paid_recovery_pending_users_for_chat upgrade_join_request_inbox_schema _joinreq_inbox_store
    member_chat_label member_plan_key _env_paid_chat_config _env_paid_reserved_ids _env_paid_chat_id
    _validity100_config _validity100_ids _mg_group_choices _mg_chat_ready _mg_approve_request
    _mg_upgrade_schema _mg_now _mg_row _mg_row_active _mg_active _where_scope_authorized
    _where_user_profile _where_live_chat_state _where_scan_user _where_record_approved_membership
    _where_try_approve_pending auto_paid_join_request_handler _sxm_bonus_join_request
    _web_register_access_chat _register_access_chat_command _access_registration_authorized
    add300_command mygroups_command register300_command register150_command unregistergroup_command
    _ab_run_handler_from_message _channel_300_group_check_text _channel_send_group_check
    _ux_group_lines create_plan_invite accessgroups_command _mg_other_access _access_audit_classify
    add499_command add649_command add100_command addgroup_command setgroup_command
""".split())
ASSIGNS = set("""
    _ENV_PAID_CHAT_SLOTS _ENV_PAID_CHAT_PREFIX _VALIDITY100_KEYS _VALIDITY100_BASE_RESERVED
    _BASE_LOCAL_JOIN_APPROVE _BASE_LOCAL_AUTO_JOIN _BASE_LIFETIME_AUTO_JOIN_REQUEST
    _BASE_LIFETIME_DEMO_JOIN_REQUEST _SXM_BASE_JOIN_REQUEST _VALIDITY100_BASE_JOIN _MG_BASE_JOIN
    _VALIDITY100_BASE_WHERE_APPROVE _MG_BASE_APPROVE _paid300_registration_lock _MG_BASE_AUDIT
    _VALIDITY100_BASE_REGISTER _VALIDITY100_BASE_PLAN_INVITE _BASE_LOCAL_PLAN_INVITE
    _BASE_DEMO_SAFETY_PLAN_INVITE _UX_PLAN_150_GROUPS _UX_PLAN_300_GROUPS
""".split())
nodes = [n for n in TREE.body if
         (isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and
          (n.name in FUNCS or n.name.startswith('_paid300_'))) or
         (isinstance(n,ast.Assign) and getattr(n.targets[0],'id','') in ASSIGNS)]
nodes.append([n for n in TREE.body if isinstance(n,ast.FunctionDef) and n.name=='admin_panel_keyboard'][-1])
CODE = compile(ast.Module(body=nodes,type_ignores=[]),str(BOT),'exec')
del TREE, nodes

class LocalDB:
    def __init__(self, path):
        self.path = path
        self.sync = Mock()
    def _raw(self):
        return sqlite3.connect(self.path)
    def _state(self, c):
        return c.execute(f'SELECT version,revision,last_sync FROM {STATE}').fetchone()
    def _check_writable(self, c):
        pass
    def connect(self, *, primary=False):
        return LocalConnection(self)

class PaidGroups(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.database = LocalDB(Path(tmp.name)/'test.db')
        with closing(self.database._raw()) as con:
            con.executescript(f"""
              CREATE TABLE {STATE}(version,revision,last_sync,singleton);
              INSERT INTO {STATE} VALUES(0,0,NULL,1);
              CREATE TABLE users(user_id INTEGER PRIMARY KEY,first_name,last_name,username,language);
              CREATE TABLE subscriptions(id INTEGER PRIMARY KEY,user_id INTEGER,plan_amount REAL,start_at TEXT,end_at TEXT,status TEXT,source TEXT,payment_id INTEGER);
              CREATE TABLE payments(id INTEGER PRIMARY KEY,user_id INTEGER,plan_amount REAL,amount REAL,status TEXT,validity_state TEXT,note TEXT);
              CREATE TABLE blocked_users(user_id INTEGER);
            """)
        self.g = dict(group_rules=group_rules,asyncio=asyncio,datetime=datetime,timezone=timezone,timedelta=timedelta,
            html=html,logging=logging,re=re,os=NS(environ={},getenv={}.get),
            db=self.database.connect,DATABASE=self.database,ADMIN_CHAT_ID=OWNER,
            GROUP_CHAT_ID=-1001123456780,PREMIUM_MAIN_CHAT_ID=-1001123456781,
            LIFETIME_PRODUCT_CHAT={'special':-1001123456782}, LIFETIME_PRODUCT_LABEL={},
            LIFETIME_DEMO_MANAGER=NS(chat_to_product={-1001123456783:'demo'}),
            TelegramError=TelegramFailure,log_admin=Mock(),refresh_member_lifecycle=Mock(),
            InlineKeyboardButton=lambda text,**kw:NS(text=text,**kw),InlineKeyboardMarkup=lambda x:x,
            _revoke_unused_paid_invites=AsyncMock(), PAID_RECOVERY_VERIFY_MEMBER_HOURS=24,
            PAID_RECOVERY_MAX_CANDIDATES_PER_RUN=20)
        exec(CODE,self.g)
        for name in ('upgrade_access_chat_registry_schema','upgrade_paid_access_recovery_schema',
                     'upgrade_member_sync_schema','upgrade_join_request_inbox_schema','_mg_upgrade_schema'):
            self.g[name]()
        self.chat = NS(id=CID,type='supergroup',title='New <A> & B',username=None)
        self.me = NS(status='administrator',can_invite_users=True,can_restrict_members=True)
        self.invite = NS(invite_link=LINK,creates_join_request=True,is_revoked=False)
        self.bot = NS(id=902,get_chat=AsyncMock(return_value=self.chat),
            get_chat_member=AsyncMock(return_value=self.me),send_message=AsyncMock(),
            create_chat_invite_link=AsyncMock(return_value=self.invite),revoke_chat_invite_link=AsyncMock(),
            approve_chat_join_request=AsyncMock(return_value=True))
        self.ctx = NS(bot=self.bot,args=[str(CID)])
        self.admin = self.message(OWNER)

    def message(self,uid,kind='private'):
        return NS(effective_user=NS(id=uid),effective_chat=NS(id=uid,type=kind),
                  effective_message=NS(reply_text=AsyncMock()))

    def sql(self,statement,*params):
        with closing(self.database._raw()) as c:
            rows = c.execute(statement,params).fetchall()
            c.commit()
            return rows

    def pay(self,uid=UID,amount=300,status='active',start=None,end=None):
        now = datetime.now(timezone.utc)
        self.sql("INSERT INTO subscriptions(user_id,plan_amount,start_at,end_at,status) VALUES(?,?,?,?,?)",uid,amount,
                 start or (now-timedelta(days=5)).isoformat(),end or (now+timedelta(days=4)).isoformat(),status)

    async def register(self):
        await self.g['add300_command'](self.admin,self.ctx)
        self.assertEqual(self.g['_registered_chat_scope'](CID),300)
        self.assertIn(LINK,self.admin.effective_message.reply_text.call_args.args[0])

    async def request(self,uid=UID,cid=CID,is_bot=False):
        req = NS(chat=NS(id=cid),from_user=NS(id=uid,full_name='User',is_bot=is_bot))
        await self.g['auto_paid_join_request_handler'](NS(chat_join_request=req),self.ctx)

    def test_routes(self):
        for cmd in ('add300','mygroups','register300'):
            self.assertEqual(SRC.count(f'CommandHandler("{cmd}", {cmd}_command)'),1)
        self.assertIn("ChatJoinRequestHandler(auto_paid_join_request_handler)",SRC)
        self.assertIn("'register300': register300_command,",SRC)
        self.assertIn('allowed_updates=Update.ALL_TYPES',SRC)

    async def test_existing_entitlement_restarts_and_approval(self):
        self.pay()
        original = self.sql('SELECT * FROM subscriptions')
        await self.register()
        self.g['upgrade_access_chat_registry_schema']()
        await self.register()
        self.bot.create_chat_invite_link.assert_awaited_once_with(chat_id=CID,name='Premium 300 request',creates_join_request=True)
        self.assertEqual(len(self.g['_paid300_links'](self.bot.id)),1)
        self.assertNotIn(CID,self.g['_expected_chat_ids_for_plan'](150))
        self.assertIn(CID,self.g['_expected_chat_ids_for_plan'](300))
        self.assertEqual(self.database.sync.call_count,0)
        await self.request()
        self.database.sync.assert_called_once_with()
        self.bot.approve_chat_join_request.assert_awaited_once_with(chat_id=CID,user_id=UID)
        self.assertEqual(self.sql("SELECT user_id,chat_id,plan_key,status FROM group_members"),[(UID,CID,'300','active')])
        self.assertEqual(self.sql('SELECT * FROM subscriptions'),original)

    async def test_reject_invalid_subscriptions(self):
        await self.register()
        self.pay(1,150)
        self.pay(2,300,'revoked')
        self.pay(3,end=(datetime.now(timezone.utc)-timedelta(hours=1)).isoformat())
        self.pay(4,start=(datetime.now(timezone.utc)+timedelta(hours=1)).isoformat())
        self.pay(5,end='invalid date')
        self.pay(6)
        self.sql('INSERT INTO blocked_users VALUES(6)')
        self.pay(7,300,'expired')
        self.pay(8,649)
        for uid in range(1,10):
            await self.request(uid)
            msg=self.message(uid)
            await self.g['mygroups_command'](msg,self.ctx)
            self.assertNotIn('reply_markup',msg.effective_message.reply_text.call_args.kwargs)
        self.assertEqual(len(self.sql('SELECT user_id FROM join_request_inbox')),9)
        self.bot.approve_chat_join_request.assert_not_awaited()

    async def test_unregistered_bot_and_sync_outage(self):
        self.pay()
        await self.request()
        await self.register()
        await self.request(is_bot=True)
        self.database.sync.assert_not_called()
        self.database.sync.side_effect=RuntimeError('offline')
        await self.request()
        self.bot.approve_chat_join_request.assert_not_awaited()
        self.database.sync.side_effect=None
        await self.request()
        self.bot.approve_chat_join_request.assert_awaited_once()

    async def test_multiple_groups_active_only_and_no_customer_broadcast(self):
        self.pay()
        await self.register()
        self.chat.id=CID-1
        self.chat.title='Second group'
        self.invite.invite_link=LINK+'2'
        await self.g['_ab_run_handler_from_message'](self.admin,self.ctx,self.g['register300_command'],[CID-1])
        self.assertEqual(self.ctx.args,[str(CID)])
        self.bot.send_message.assert_not_awaited()
        msg=self.message(UID)
        await self.g['mygroups_command'](msg,self.ctx)
        keys=msg.effective_message.reply_text.call_args.kwargs['reply_markup']
        self.assertEqual({r[0].url for r in keys},{LINK,LINK+'2'})
        self.assertIn('/mygroups', self.g['_ux_group_lines'](300))
        self.assertNotIn('/mygroups', self.g['_ux_group_lines'](150))
        await self.g['unregistergroup_command'](self.admin,self.ctx)
        await self.request()
        self.database.sync.assert_not_called()
        self.bot.approve_chat_join_request.assert_not_awaited()
        self.assertEqual(self.g['_paid300_links'](self.bot.id),[(CID-1,'Second group',LINK+'2')])
        await self.request(cid=CID-1)
        self.bot.approve_chat_join_request.assert_awaited_once_with(chat_id=CID-1,user_id=UID)

    async def test_no_unauthorized_setup_or_group_disclosure(self):
        self.pay()
        for msg in (self.message(UID),self.message(OWNER,'supergroup')):
            await self.g['add300_command'](msg,self.ctx)
            msg.effective_message.reply_text.assert_not_awaited()
        for args in ([],['1'],['-0'],['-100123','x'],['-1001','new','foo'],['-9'*50]):
            self.ctx.args=args
            await self.g['add300_command'](self.admin,self.ctx)
        self.bot.get_chat.assert_not_awaited()
        msg=self.message(UID,'supergroup')
        await self.g['mygroups_command'](msg,self.ctx)
        msg.effective_message.reply_text.assert_not_awaited()

    async def test_reserved_group_and_150_conflict(self):
        self.g['os'].environ={'VALIDITY_100_GROUP_1_ID':'-1001123456784','PAID_LONG_CHAT_ID':'-1001123456785'}
        for i in range(6):
            result=await self.g['_paid300_register'](self.bot,-1001123456780-i)
            self.assertFalse(result[0])
        self.sql("INSERT INTO access_chats(chat_id,plan_scope,registered_at) VALUES(?,150,'x')",CID)
        await self.g['add300_command'](self.admin,self.ctx)
        self.bot.get_chat.assert_not_awaited()
        self.assertEqual(self.g['_registered_chat_scope'](CID),150)

    async def test_permissions_and_api_errors(self):
        self.me.can_invite_users=False
        await self.g['add300_command'](self.admin,self.ctx)
        self.me.can_invite_users=True
        self.me.status='member'
        await self.g['add300_command'](self.admin,self.ctx)
        self.me.status='administrator'
        self.chat.username='public'
        await self.g['add300_command'](self.admin,self.ctx)
        self.bot.create_chat_invite_link.assert_not_awaited()
        self.chat.username=None
        self.bot.create_chat_invite_link.side_effect=TelegramFailure('failure')
        await self.g['add300_command'](self.admin,self.ctx)
        self.assertIsNone(self.g['_registered_chat_scope'](CID))

    async def test_bad_link_and_rolled_back_registration(self):
        self.invite.creates_join_request=False
        await self.g['add300_command'](self.admin,self.ctx)
        self.invite.creates_join_request=True
        self.sql("""CREATE TRIGGER stop_save BEFORE INSERT ON paid300_request_links
                    BEGIN SELECT RAISE(ABORT,'failed'); END""")
        await self.g['add300_command'](self.admin,self.ctx)
        self.assertIsNone(self.g['_registered_chat_scope'](CID))
        self.assertEqual(self.bot.revoke_chat_invite_link.await_count,2)

    async def test_web_action_and_same_scope(self):
        self.me.can_restrict_members=False
        ok,desc=await self.g['_web_register_access_chat'](self.ctx,CID,300)
        self.assertTrue(ok)
        self.assertIn('Ban Users',desc)
        self.assertNotIn(LINK,desc)
        self.assertEqual(self.bot.send_message.call_args.args[0],OWNER)
        self.assertIn(LINK,self.bot.send_message.call_args.args[1])
        self.assertFalse((await self.g['_web_register_access_chat'](self.ctx,CID,150))[0])
        await self.g['register150_command'](self.admin,self.ctx)
        self.assertEqual(self.g['_registered_chat_scope'](CID),300)
        self.assertNotIn(LINK,str(self.g['log_admin'].call_args_list))

    async def test_no_bypass_via_sweep_or_one_time_invite(self):
        await self.register()
        self.pay()
        self.pay(UID+1,150)
        candidates = self.g['_paid_recovery_candidates']()
        self.assertTrue(candidates)
        self.assertNotIn(CID,[r[2] for r in candidates])
        self.assertNotIn(CID,[r[0] for r in self.g['_paid_recovery_pending_group_rows']()])
        self.assertEqual(self.g['_paid_recovery_pending_users_for_chat'](CID)[1],0)
        self.assertEqual(await self.g['create_plan_invite'](self.ctx,UID,CID,'where300'),LINK)
        self.assertIsNone(await self.g['create_plan_invite'](self.ctx,UID+1,CID,'where300'))
        self.bot.create_chat_invite_link.assert_awaited_once()

    async def test_live_check_and_two_different_groups_with_same_name(self):
        self.pay()
        await self.register()
        self.chat.id=CID-1
        self.ctx.args=[str(CID-1)]
        await self.g['add300_command'](self.admin,self.ctx)
        text=await self.g['_channel_300_group_check_text'](self.ctx,UID)
        self.assertIn('4/4',text)
        self.assertEqual(text.count('New &lt;A&gt; &amp; B'),2)
        self.assertNotIn('12 GROUP',text)
        pages=list(self.g['_paid300_pages'](['<b>'+'a'*120+'</b>']*90))
        self.assertGreater(len(pages),1)
        self.assertTrue(all(len(page)<=3500 and page.endswith('</b>') for page in pages))

    async def test_expiry_during_approval(self):
        self.pay()
        await self.register()
        old=self.g['_paid300_eligible']
        def eligible(uid):
            current=old(uid)
            self.sql("UPDATE subscriptions SET status='revoked'")
            return current
        self.g['_paid300_eligible']=eligible
        await self.request()
        self.bot.approve_chat_join_request.assert_not_awaited()

    async def test_standard_150_unchanged(self):
        self.pay(amount=150)
        await self.request(cid=self.g['GROUP_CHAT_ID'])
        self.bot.approve_chat_join_request.assert_awaited_once_with(chat_id=self.g['GROUP_CHAT_ID'],user_id=UID)

    async def test_manual_grant_stays_per_group(self):
        await self.register()
        self.sql("INSERT INTO manual_group_validity VALUES(?,?,?,NULL,'active',?,?,0)",UID,CID,'stamp',OWNER,'stamp')
        await self.request()
        await self.request(cid=self.g['PREMIUM_MAIN_CHAT_ID'])
        self.bot.approve_chat_join_request.assert_awaited_once_with(chat_id=CID,user_id=UID)

    async def test_callback_does_not_scan_or_leak_on_expiry(self):
        self.pay()
        await self.register()
        self.assertIn('CallbackQueryHandler(mygroups_command, pattern=r"^ch_links300$")', SRC)
        msg=self.message(UID)
        msg.callback_query=NS(answer=AsyncMock())
        self.bot.get_chat_member.reset_mock()
        await self.g['mygroups_command'](msg,self.ctx)
        msg.callback_query.answer.assert_awaited_once()
        self.assertEqual(msg.effective_message.reply_text.call_args.kwargs['reply_markup'][0][0].url, LINK)
        self.sql("UPDATE subscriptions SET status='revoked'")
        await self.g['mygroups_command'](msg,self.ctx)
        self.assertNotIn('reply_markup',msg.effective_message.reply_text.call_args.kwargs)
        self.bot.get_chat_member.assert_not_awaited()

    async def test_legacy_registration_and_overlap(self):
        await self.g['register150_command'](self.admin,self.ctx)
        self.assertEqual(self.g['_registered_chat_scope'](CID),150)
        self.assertTrue((await self.g['_web_register_access_chat'](self.ctx,CID,150))[0])
        self.sql('DELETE FROM access_chats WHERE chat_id=?',CID)
        async def race(*args):
            self.g['_paid300_commit'](CID,'Test','supergroup',self.bot.id,LINK)
            return self.me
        self.bot.get_chat_member.side_effect=race
        ok, _ = await self.g['_web_register_access_chat'](self.ctx,CID,150)
        self.assertFalse(ok)
        self.assertEqual(self.g['_registered_chat_scope'](CID),300)

    async def test_user_pays_after_registration(self):
        await self.register()
        await self.request()
        self.bot.approve_chat_join_request.assert_not_awaited()
        self.pay()
        await self.request()
        self.bot.approve_chat_join_request.assert_awaited_once_with(chat_id=CID,user_id=UID)

    async def test_valid_offset_and_bad_row(self):
        zone=timezone(timedelta(hours=5,minutes=30))
        await self.register()
        self.pay(start='?',end='?')
        self.pay(end=(datetime.now(zone)+timedelta(hours=1)).isoformat())
        self.pay(2,end=(datetime.now(zone)-timedelta(minutes=10)).isoformat())
        await self.request(2)
        await self.request()
        self.bot.approve_chat_join_request.assert_awaited_once_with(chat_id=CID,user_id=UID)

    async def test_concurrent_registration_and_explicit_link_refresh(self):
        await asyncio.gather(self.register(),self.register())
        self.bot.create_chat_invite_link.assert_awaited_once()
        self.invite.invite_link=LINK+'replacement'
        self.ctx.args=[str(CID),'new']
        await self.g['add300_command'](self.admin,self.ctx)
        self.assertEqual(self.g['_paid300_links'](self.bot.id)[0][2],LINK+'replacement')
        self.assertEqual(self.sql('SELECT count(*) FROM paid300_request_links'),[(1,)])

    def special(self, uid=UID, source='sixmonth_new', days=12, tier=300,
                status='active', pid=None, start=None, end=None):
        now=datetime.now(timezone.utc)
        self.sql('INSERT INTO subscriptions(user_id,plan_amount,start_at,end_at,status,source,payment_id) VALUES(?,?,?,?,?,?,?)',
                 uid,tier,(start or now-timedelta(days=4)).isoformat(),
                 (end or now+timedelta(days=days)).isoformat(),status,source,pid)

    async def setup_scope(self, *tokens, cid=CID):
        self.chat.id=cid
        self.ctx.args=[str(cid), *map(str,tokens)]
        await self.g['addgroup_command'](self.admin,self.ctx)
        self.assertEqual(self.g['_registered_chat_scope'](cid),group_rules.parse_scope(tokens))

    async def check_visible(self, uid, yes):
        msg=self.message(uid)
        await self.g['mygroups_command'](msg,self.ctx)
        self.assertEqual('reply_markup' in msg.effective_message.reply_text.call_args.kwargs,yes,uid)

    async def test_owner_commands_and_restart(self):
        for i,scope in enumerate((499,649,100)):
            cmd=f'add{scope}'
            self.assertIn(f'CommandHandler("{cmd}", {cmd}_command)',SRC)
            self.chat.id=CID-i
            self.ctx.args=[str(CID-i)]
            await self.g[cmd+'_command'](self.message(7),self.ctx)
            await self.g[cmd+'_command'](self.message(OWNER,'supergroup'),self.ctx)
            self.assertIsNone(self.g['_registered_chat_scope'](CID-i))
            await self.g[cmd+'_command'](self.admin,self.ctx)
            self.g['upgrade_access_chat_registry_schema']()
            self.assertEqual(self.g['_registered_chat_scope'](CID-i),scope)
        self.bot.send_message.assert_not_awaited()
        self.database.sync.assert_not_called()

    async def test_499_and_649_active_customers_are_separate(self):
        self.special(1,'sixmonth_renewal')
        self.special(2,'web_admin_plan_activate_renew_499')
        self.special(3,'sixmonth_new')
        self.special(4,'web_admin_plan_activate_combo_649')
        self.special(5,'payment',days=180)
        self.special(6,'payment',days=185,tier=150)
        self.special(7,'sixmonth_new',days=180,status='revoked')
        self.special(8,'sixmonth_renewal',days=-1)
        self.special(9,'sixmonth_new',days=1)
        self.sql('INSERT INTO blocked_users VALUES(9)')
        self.special(10,'sixmonth_new',start=datetime.now(timezone.utc)+timedelta(days=1))
        before=self.sql('SELECT * FROM subscriptions')
        for i, (tier,allowed) in enumerate([(499,{1,2}),(649,{3,4}),('100+',{5,6})]):
            await self.setup_scope(tier,cid=CID-i)
            self.bot.approve_chat_join_request.reset_mock()
            for uid in range(1,12):
                await self.request(uid,cid=CID-i)
            approvals=self.bot.approve_chat_join_request.await_args_list
            self.assertEqual({c.kwargs['user_id'] for c in approvals},allowed)
            self.assertEqual(len(approvals),len(allowed))
        self.assertEqual(before,self.sql('SELECT * FROM subscriptions'))

    async def test_100_exact_no_rounding_or_adding(self):
        now=datetime.now(timezone.utc)
        for uid,delta in enumerate((-1,0,1),1):
            self.special(uid,'payment',end=now+timedelta(days=100,microseconds=delta))
        self.special(4,'payment',days=80)
        self.special(4,'payment',days=22,tier=150)
        for uid in range(1,5):
            self.assertEqual(100 in group_rules.entitlements(self.database.connect,uid,now),uid==3)

    async def test_first_class_links_and_100_plus(self):
        self.special(1,days=135,tier=150,source='payment')
        self.special(2,days=40,source='sixmonth_new')
        self.special(3,days=12,source='payment')
        await self.setup_scope(499,649,'100+')
        for uid in range(1,4):
            await self.check_visible(uid,uid!=3)
            link=await self.g['create_plan_invite'](self.ctx,uid,CID,'where300')
            self.assertEqual(link,LINK if uid!=3 else None)
            items=(await self.g['_where_scan_user'](self.ctx,uid))['items']
            self.assertEqual(next(r for r in items if r['chat_id']==CID)['expected'],uid!=3)
        self.bot.create_chat_invite_link.assert_awaited_once()
        self.assertNotIn(CID,self.g['_expected_chat_ids_for_plan'](300))
        self.assertNotIn(CID,self.g['_expected_chat_ids_for_plan'](150))
        self.assertNotIn(CID,[r[2] for r in self.g['_paid_recovery_candidates']()])

    async def test_each_menu_option_uses_any_one_rule(self):
        for scope,alternatives in group_rules.RULES.items():
            self.assertEqual(group_rules.parse_scope(list(alternatives)),scope)
            for flag in (100,150,300,499,649):
                self.assertEqual(group_rules.permits(scope,{flag}), flag in alternatives)
        for args in ([],['150'],['649','650'],['499','499'],['300','649'],['100++'],['-1']):
            with self.assertRaises(ValueError):
                group_rules.parse_scope(args)
        self.assertFalse(group_rules.permits(-99,{100,499,649}))

    async def test_retarget_preserves_link_and_no_implicit_scope_change(self):
        await self.register()
        self.special(1,'payment')
        self.special(2,'sixmonth_new')
        self.special(3,'sixmonth_renewal')
        self.ctx.args=[str(CID),'499','649']
        await self.g['addgroup_command'](self.admin,self.ctx)
        self.assertEqual(self.g['_registered_chat_scope'](CID),300)
        await self.g['setgroup_command'](self.admin,self.ctx)
        self.assertEqual(self.g['_registered_chat_scope'](CID),-1)
        self.bot.create_chat_invite_link.assert_awaited_once()
        self.assertEqual(self.sql('SELECT invite_link FROM paid300_request_links'),[(LINK,)])
        self.assertFalse((await self.g['_web_register_access_chat'](self.ctx,CID,300))[0])
        for uid in (1,2,3):
            await self.check_visible(uid,uid!=1)
            await self.request(uid)
        self.assertEqual(self.bot.approve_chat_join_request.await_count,2)
        self.ctx.args=[str(CID)]
        await self.g['unregistergroup_command'](self.admin,self.ctx)
        await self.check_visible(2,False)
        await self.request(2)
        self.assertEqual(self.bot.approve_chat_join_request.await_count,2)

    async def test_rule_change_does_not_admit_stale_ui_or_inactive_user(self):
        await self.setup_scope(499)
        self.special(UID,source='sixmonth_renewal')
        await self.check_visible(UID,True)
        self.database.sync.side_effect=lambda:self.sql("UPDATE subscriptions SET status='revoked'")
        await self.request()
        self.bot.approve_chat_join_request.assert_not_awaited()
        self.database.sync.assert_called_once_with()
        self.database.sync.side_effect=None
        self.sql("UPDATE subscriptions SET status='active',source='sixmonth_new'")
        ok,_=await self.g['_where_try_approve_pending'](self.ctx,UID,CID)
        self.assertFalse(ok)
        self.bot.approve_chat_join_request.assert_not_awaited()

    async def test_cannot_convert_unmanaged_or_reserved_group(self):
        self.ctx.args=[str(CID),'649']
        await self.g['setgroup_command'](self.admin,self.ctx)
        self.assertIsNone(self.g['_registered_chat_scope'](CID))
        self.sql("INSERT INTO access_chats(chat_id,plan_scope,registered_at) VALUES(?,300,'x')",CID)
        await self.g['setgroup_command'](self.admin,self.ctx)
        self.assertEqual(self.g['_registered_chat_scope'](CID),300)
        for cid in (self.g['GROUP_CHAT_ID'],self.g['PREMIUM_MAIN_CHAT_ID'],-1001123456782,-1001123456783):
            self.ctx.args=[str(cid),'499','649']
            await self.g['setgroup_command'](self.admin,self.ctx)
            await self.g['addgroup_command'](self.admin,self.ctx)
        self.bot.create_chat_invite_link.assert_not_awaited()

    async def test_saved_payment_receipt_must_match(self):
        await self.setup_scope(499)
        for uid,owner,price,state,note in (
            (1,1,499,'applied','sixmonth_renewal'), (2,2,499,'pending','sixmonth_renewal'),
            (3,4,499,'applied','sixmonth_renewal'), (4,4,649,'applied','sixmonth_new'),
            (5,5,499,'applied','direct'), (6,6,499,'applied','sixmonth_new')):
            self.sql('INSERT INTO payments VALUES(?,?,300,?,\'approved\',?,?)',uid,owner,price,state,note)
            self.special(uid,'payment' if uid in (1,5) else 'sixmonth_renewal',pid=uid)
            await self.request(uid)
        self.bot.approve_chat_join_request.assert_awaited_once_with(chat_id=CID,user_id=1)

    async def test_admin_extensions_without_old_payment_leak(self):
        now=datetime.now(timezone.utc)
        for uid in range(1,6):
            self.special(uid,'sixmonth_new',days=1,status='extended' if uid!=2 else 'revoked',
                         start=now-timedelta(days=30),end=now+timedelta(days=-6 if uid==3 else 5))
            self.special(uid,'admin_bulk_extend_3' if uid==1 else 'admin_extend' if uid in (2,3)
                         else 'payment' if uid==4 else 'sixmonth_renewal')
        self.special(6,'sixmonth_new',status='adjusted',start=now-timedelta(days=60))
        self.special(6,'admin_validity_button',start=now-timedelta(days=60))
        for uid in range(1,7):
            flags=group_rules.entitlements(self.database.connect,uid)
            self.assertEqual(649 in flags,uid in (1,6))
            self.assertEqual(499 in flags,uid==5)

    async def test_website_queue_validates_and_routes_selected_scope(self):
        web=BOT.parent/'admin_web.py'
        funcs=[]
        for node in ast.parse(web.read_text(encoding='utf-8')).body:
            if isinstance(node,ast.FunctionDef) and node.name in ('_int','access_group_register'):
                node.decorator_list=[]
                funcs.append(node)
        env=dict(request=NS(form={}),group_rules=group_rules,csrf=Mock(),log=Mock(),flash=Mock(),
                 _queue_local_action=Mock(return_value=1),url_for=Mock(),redirect=Mock())
        exec(compile(ast.Module(body=funcs,type_ignores=[]),str(web),'exec'),env)
        env['request'].form={'chat_id':str(CID),'plan_scope':'-4'}
        env['access_group_register']()
        payload=env['_queue_local_action'].call_args.args[2]
        self.assertEqual(payload,{'chat_id':CID,'plan_scope':-4})
        ok,msg=await self.g['_web_register_access_chat'](self.ctx,**payload)
        self.assertTrue(ok)
        self.assertNotIn(LINK,msg)
        self.assertEqual(self.g['_registered_chat_scope'](CID),-4)
        env['request'].form['plan_scope']='901'
        with self.assertRaises(ValueError): env['access_group_register']()
        self.assertEqual(env['_queue_local_action'].call_count,1)

    async def test_admin_panel_combined_rule_then_id(self):
        class Stop(Exception): pass
        self.ctx.user_data={}
        self.admin.callback_query=NS(answer=AsyncMock(),data='ab_rule_menu')
        self.g.update(_ab_clear_states=Mock(),_ab_cancel_markup=Mock(),_ab_edit=AsyncMock(),
                      ApplicationHandlerStop=Stop)
        funcs=[]
        for n in ast.parse(SRC).body:
            if not isinstance(n,ast.AsyncFunctionDef): continue
            if n.name=='_ab_prompt' or (n.name in ('admin_button_callback','admin_validity_input_guard') and
                    ('ab_rule_' in ast.unparse(n) or "'request_group'" in ast.unparse(n))):
                funcs.append(n)
        exec(compile(ast.Module(body=funcs,type_ignores=[]),str(BOT),'exec'),self.g)
        await self.g['admin_button_callback'](self.admin,self.ctx)
        buttons=self.g['_ab_edit'].call_args.args[2]
        self.assertIn('ab_rule_499_649',[b.callback_data for line in buttons for b in line])
        self.admin.callback_query.data='ab_rule_499_649'
        await self.g['admin_button_callback'](self.admin,self.ctx)
        self.admin.effective_message.text=str(CID)
        self.admin.effective_message.reply_to_message=None
        with self.assertRaises(Stop):
            await self.g['admin_validity_input_guard'](self.admin,self.ctx)
        self.assertEqual(self.g['_registered_chat_scope'](CID),-1)
        self.assertNotIn('ab_input', self.ctx.user_data)

    async def test_100_day_rule_and_existing_member_safety(self):
        await self.setup_scope('100+')
        self.special(1,'payment',tier=150,days=105)
        self.special(2,'payment',tier=300,days=20)
        self.g['_lifetime_is_authorized']=lambda uid,cid:False
        self.g['_MG_BASE_AUDIT']=Mock(return_value=('expired_grace','Grace period'))
        self.assertEqual(self.g['_access_audit_classify'](1,CID,100)[0],'authorized')
        self.assertEqual(self.g['_access_audit_classify'](2,CID,100)[0],'review')
        self.assertTrue(self.g['_mg_other_access'](1,CID))
        self.assertFalse(self.g['_mg_other_access'](2,CID))
        self.sql("UPDATE subscriptions SET status='expired' WHERE user_id=1")
        self.assertEqual(self.g['_access_audit_classify'](1,CID,100)[0],'expired_grace')

    async def test_recheck_when_eligibility_changes_before_approval(self):
        await self.setup_scope(649)
        self.special()
        def expired():
            self.sql("UPDATE subscriptions SET status='expired'")
        self.database.sync.side_effect=expired
        await self.request()
        self.bot.approve_chat_join_request.assert_not_awaited()
        self.sql("UPDATE subscriptions SET status='active'")
        self.database.sync.side_effect=None
        self.sql("INSERT INTO blocked_users VALUES(?)",UID)
        await self.request()
        self.bot.approve_chat_join_request.assert_not_awaited()
        await self.check_visible(UID,False)

    async def test_sixmonth_web_adjustments_and_telegram_payment(self):
        now=datetime.now(timezone.utc)
        for uid,state,change in [(1,'extended','web_validity_adjust'),(2,'adjusted','web_set_validity'),
                                 (3,'adjusted','web_validity_adjust')]:
            self.special(uid,'web_admin_plan_activate_renew_499',status=state,start=now-timedelta(days=18))
            self.special(uid,change,start=now-timedelta(days=18 if state=='adjusted' else 1))
            self.assertIn(499,group_rules.entitlements(self.database.connect,uid))
        self.special(4,'sixmonth_new',pid=105)
        self.sql("INSERT INTO payments VALUES(105,4,300,649,'approved','applied','sixmonth_new')")
        self.assertIn(649,group_rules.entitlements(self.database.connect,4))
        await self.register()
        for uid in range(1,5):
            await self.request(uid)
        self.assertEqual(self.bot.approve_chat_join_request.await_count,4)

    def picker_setup(self):
        class Stop(Exception): pass
        self.ctx.user_data={}
        self.admin.callback_query=NS(answer=AsyncMock(),data='ab_rule_300')
        self.g.update(_ab_clear_states=Mock(),_ab_cancel_markup=Mock(),_ab_edit=AsyncMock(),
                      ApplicationHandlerStop=Stop)
        fake=NS(KeyboardButton=lambda text,**kw:NS(text=text,**kw),
                KeyboardButtonRequestChat=lambda **kw:NS(**kw),
                ReplyKeyboardMarkup=lambda keyboard,**kw:NS(keyboard=keyboard,**kw),
                ReplyKeyboardRemove=lambda:NS(remove_keyboard=True))
        mocktelegram=patch.dict(sys.modules,{'telegram':fake})
        mocktelegram.start()
        self.addCleanup(mocktelegram.stop)
        return Stop

    async def pick(self,token):
        self.admin.callback_query.data='ab_rule_'+token
        await self.g['_paid300_rule_panel'](self.admin,self.ctx)
        keyboard=self.admin.effective_message.reply_text.call_args.kwargs['reply_markup']
        request=keyboard.keyboard[0][0].request_chat
        self.assertTrue(keyboard.one_time_keyboard)
        self.assertFalse(request.chat_is_channel)
        self.assertFalse(request.chat_has_username)
        self.assertTrue(request.bot_is_member)
        self.assertTrue(0<request.request_id<2**31)
        return request.request_id

    async def share(self,token,cid=CID):
        self.admin.effective_message.chat_shared=NS(request_id=token,chat_id=cid)
        with self.assertRaises(self.g['ApplicationHandlerStop']):
            await self.g['_paid300_shared_chat'](self.admin,self.ctx)

    async def test_direct_admin_panel_buttons_all_routes(self):
        self.picker_setup()
        self.g['_LAA_V30_BASE_PANEL']=lambda:NS(inline_keyboard=[[NS(callback_data='old')]])
        rows=self.g['admin_panel_keyboard']()
        actions=[b.callback_data for row in rows for b in row]
        self.assertIn('old',actions)
        self.assertIn('laudit_report',actions)
        self.assertIn('ab_rule_menu',actions)
        self.assertIn('filters.StatusUpdate.CHAT_SHARED, _paid300_shared_chat',SRC)
        cases={'300':300,'499':499,'649':649,'100':100,'499_649':-1,'499_649_100':-4}
        for i,(token,scope) in enumerate(cases.items()):
            self.assertEqual(actions.count('ab_rule_'+token),1)
            self.chat.id=CID-i
            request_id=await self.pick(token)
            await self.share(request_id,self.chat.id)
            self.assertEqual(self.g['_registered_chat_scope'](self.chat.id),scope)
            self.assertNotIn('ab_input',self.ctx.user_data)
            self.assertTrue(self.admin.effective_message.reply_text.call_args.kwargs['reply_markup'].remove_keyboard)
        self.assertEqual(self.bot.create_chat_invite_link.await_count,len(cases))
        self.database.sync.assert_not_called()

    async def test_native_picker_stale_duplicate_and_cancelled(self):
        self.picker_setup()
        first=await self.pick('499')
        second=await self.pick('649')
        await self.share(first)
        self.bot.get_chat.assert_not_awaited()
        self.assertEqual(self.ctx.user_data['ab_input']['group_scope'],649)
        await self.share(second)
        await self.share(second)
        self.bot.create_chat_invite_link.assert_awaited_once()
        self.assertEqual(self.g['_registered_chat_scope'](CID),649)
        third=await self.pick('100')
        await self.g['_paid300_close_picker'](self.admin,self.ctx)
        await self.share(third,CID-1)
        self.assertIsNone(self.g['_registered_chat_scope'](CID-1))
        expired=await self.pick('300')
        self.ctx.user_data['ab_input']['until']=0
        await self.share(expired,CID-2)
        self.assertNotIn('ab_input',self.ctx.user_data)
        self.bot.get_chat.assert_awaited_once()

    async def test_picker_validates_admin_privacy_and_permission(self):
        self.picker_setup()
        req=await self.pick('499_649')
        for msg in [self.message(UID),self.message(OWNER,'supergroup')]:
            msg.effective_message.chat_shared=NS(request_id=req,chat_id=CID)
            msg.callback_query=self.admin.callback_query
            await self.g['_paid300_rule_panel'](msg,self.ctx)
            await self.g['_paid300_shared_chat'](msg,self.ctx)
            msg.effective_message.reply_text.assert_not_awaited()
        self.bot.get_chat.assert_not_awaited()
        self.me.can_invite_users=False
        await self.share(req)
        self.assertIsNone(self.g['_registered_chat_scope'](CID))
        self.bot.create_chat_invite_link.assert_not_awaited()

    async def test_picker_client_error_allows_manual_id(self):
        self.picker_setup()
        self.admin.effective_message.reply_text.side_effect=TelegramFailure('no picker')
        await self.g['_paid300_rule_panel'](self.admin,self.ctx)
        self.g['_ab_edit'].assert_awaited_once()
        state=self.ctx.user_data['ab_input']
        self.assertNotIn('picker_id',state)
        self.admin.effective_message.reply_text.side_effect=None
        await self.g['_paid300_picker_value'](self.admin,self.ctx,state,'foo')
        self.assertIs(self.ctx.user_data['ab_input'],state)
        await self.g['_paid300_picker_value'](self.admin,self.ctx,state,str(CID))
        self.assertEqual(self.g['_registered_chat_scope'](CID),300)


if __name__=='__main__':
    unittest.main()
