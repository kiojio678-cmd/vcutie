"""Offline integration tests: actual module and SQLite; fake Telegram only."""
import asyncio
import csv
import io
import os
import sqlite3
import sys
import tempfile
import time
import types
import unittest
from datetime import timedelta
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
from channel_membership_admin import ChannelAudit, now_utc, add_missing_broadcast_targets, NOTICE_COMMAND_PATTERN, safe_error

class Stop(Exception): pass
class Button:
    def __init__(self,text,callback_data=None): self.text=text; self.callback_data=callback_data
class Markup:
    def __init__(self,rows): self.inline_keyboard=rows
class ForceReply:
    def __init__(self,**kw): self.kw=kw

class AuditTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'test.sqlite3'
        self.connect=lambda:sqlite3.connect(str(self.path),timeout=10)
        with closing(self.connect()) as c, c:
            c.execute('CREATE TABLE users(user_id INTEGER PRIMARY KEY,can_receive INTEGER,first_name TEXT,last_name TEXT,username TEXT)')
            c.executemany('INSERT INTO users VALUES(?,?,?,?,?)',[(n,int(n!=7),'=test' if n==1 else 'Test','','sample') for n in range(1,9)])
            c.execute('CREATE TABLE blocked_users(user_id INTEGER PRIMARY KEY)')
            c.execute('INSERT INTO blocked_users VALUES(8)')
        self.env=patch.dict(os.environ,{'BACKUP_AUDIT_ENABLED':'1','BACKUP_AUDIT_DAY_RECHECK_HOURS':'6','CHANNEL_NOTICE_BATCH_LIMIT':'50'})
        self.env.start(); self.addCleanup(self.env.stop)
        self.a=ChannelAudit(self.connect,-1001,-1002,99); self.a.initialize()
        for uid,main,backup in [(1,'absent','member'),(2,'member','absent'),(3,'absent','absent'),(4,'unknown','absent'),(5,'absent','absent'),(6,'absent','absent'),(7,'absent','absent'),(8,'absent','absent')]:
            t=(now_utc()-timedelta(hours=10)).isoformat() if uid==5 else None
            self.a.record(-1001,uid,main,'test',t); self.a.record(-1002,uid,backup,'test',t)
            if uid!=6: self.a.set_preference(uid,True)
        telegram=types.ModuleType('telegram'); telegram.InlineKeyboardButton=Button; telegram.InlineKeyboardMarkup=Markup; telegram.ForceReply=ForceReply
        ext=types.ModuleType('telegram.ext'); ext.ApplicationHandlerStop=Stop
        self.fake=patch.dict(sys.modules,{'telegram':telegram,'telegram.ext':ext}); self.fake.start(); self.addCleanup(self.fake.stop)
    def test_eligibility_breakdown(self):
        self.assertEqual(self.a.eligibility_breakdown('main'), dict(fresh=5,eligible=2,unreachable=1,blocked=1,not_opted_in=1,opted_out=0,cooldown=0))
        self.a.set_preference(6,False)
        self.assertTrue(self.a.reserve_notice(1,'main'))
        self.assertEqual(self.a.eligibility_breakdown('main'), dict(fresh=5,eligible=1,unreachable=1,blocked=1,not_opted_in=0,opted_out=1,cooldown=1))
    async def test_plain_preference_command_and_private_self_only(self):
        m=NS(text=' /channelnotices_on ',reply_text=AsyncMock())
        u=NS(effective_chat=NS(type='private'),effective_user=NS(id=6,is_bot=False),effective_message=m)
        with self.assertRaises(Stop): await self.a.preference(u,NS())
        self.assertEqual(self.a.preference_status(6),'ON')
        self.assertIn(6,self.a.candidates('main'))
        self.assertEqual(self.a.preference_status(99),'Not selected (OFF)')
        self.assertIn('ON',m.reply_text.call_args.args[0])
        m.text='/channelnotices_off'
        with self.assertRaises(Stop): await self.a.preference(u,NS())
        self.assertEqual(self.a.preference_status(6),'OFF')
        self.assertNotIn(6,self.a.candidates('main'))
        u.effective_chat.type='group'; m.text='/channelnotices_on'
        with self.assertRaises(Stop): await self.a.preference(u,NS())
        self.assertEqual(self.a.preference_status(6),'OFF')
    async def test_self_preference_buttons(self):
        q=NS(data='cma_notice_on',answer=AsyncMock(),message=NS(reply_text=AsyncMock()))
        u=NS(effective_chat=NS(type='private'),effective_user=NS(id=6,is_bot=False),callback_query=q)
        with self.assertRaises(Stop): await self.a.preference_callback(u,NS())
        self.assertIn(6,self.a.candidates('main'))
        q.data='cma_notice_off'
        with self.assertRaises(Stop): await self.a.preference_callback(u,NS())
        self.assertNotIn(6,self.a.candidates('main'))
    def test_plain_command_match_and_safe_error(self):
        import re
        for t in ('/channelnotices',' /channelnotices_on ', '/CHANNELNOTICES_OFF'):
            self.assertIsNotNone(re.search(NOTICE_COMMAND_PATTERN,t))
        for t in ('hello /channelnotices_on','/channelnotices_on all','/channelnotices_onX'):
            self.assertIsNone(re.search(NOTICE_COMMAND_PATTERN,t))
        self.assertIn('User not found',safe_error(RuntimeError('User not found')))
        self.assertNotIn('12345678:',safe_error(RuntimeError('https://api.telegram.org/bot12345678:abcdabcdabcdabcdabcd/getMe')))
    async def test_zero_recipients_explained(self):
        self.a.set_preference(1,False); self.a.set_preference(3,False)
        m=NS(reply_text=AsyncMock())
        await self.a.start_compose(m,NS(user_data={}), 'main')
        self.assertIn('No consent recorded: 1',m.reply_text.call_args.args[0])
        self.assertIn('Eligible for opted-in broadcast: 0',m.reply_text.call_args.args[0])
    def test_missing_lists(self):
        self.assertEqual([u for u,_,_ in self.a.missing_rows('main')],[1,3,6,7,8])
        self.assertEqual([u for u,_,_ in self.a.missing_rows('backup')],[2,3,4,6,7,8])
        self.assertEqual([u for u,_,_ in self.a.missing_rows('both')],[3,6,7,8])
        self.assertEqual(self.a.candidates('main'),[1,3])
        self.assertEqual(self.a.candidates('both'),[3])
    def test_csv_selected_and_formula_safe(self):
        rows=list(csv.DictReader(io.StringIO(self.a.missing_csv('main').decode('utf-8-sig'))))
        self.assertEqual([int(r['user_id']) for r in rows],[1,3,6,7,8]);self.assertEqual(rows[0]['first_name'],"'=test")
        self.assertEqual([r['eligible_for_reminder_now'] for r in rows],['1','1','0','0','0'])
    def test_message_validation(self):
        self.assertIn('/channelnotices_off', self.a.custom_text('Please check membership.'))
        for text in ('',' '*2,'a'*3001,'\U0001f600'*1501):
            with self.assertRaises(ValueError): self.a.custom_text(text)
    def test_menu(self):
        keys=[b.callback_data for row in self.a.keyboard().inline_keyboard for b in row]
        self.assertTrue({'cma_list_main','cma_list_backup','cma_list_both'}<=set(keys))
        keys=[b.callback_data for row in self.a.missing_keyboard('both').inline_keyboard for b in row]
        self.assertIn('cma_compose_both',keys);self.assertIn('cma_missingcsv_both',keys)
    def test_direct_broadcast_buttons_preserve_existing_and_are_idempotent(self):
        original=Markup([[Button('Expired','ab_b_expired')], [Button('Paid','ab_b_paid300')], [Button('Home','ab_home')]])
        def keys(k): return [b.callback_data for row in k.inline_keyboard for b in row]
        changed=add_missing_broadcast_targets(original)
        self.assertEqual(keys(original),['ab_b_expired','ab_b_paid300','ab_home'])
        self.assertEqual(keys(changed),['ab_b_expired','ab_b_paid300','cma_compose_main','cma_compose_backup','cma_compose_both','ab_home'])
        self.assertEqual(keys(add_missing_broadcast_targets(changed)),keys(changed))

    def test_native_menu_hooks_only_immediate_broadcast(self):
        # Execute the exact v32 definitions from the real startup source using
        # stub keyboards; importing the main bot would start unrelated DB setup.
        import ast
        source=Path(__file__).resolve().parents[1]/'final_demo_bot_group_v9_final_railway.py'
        tree=ast.parse(source.read_text())
        body=tree.body
        broadcast=[x for x in body if isinstance(x,ast.FunctionDef) and x.name=='admin_broadcast_keyboard'][-1]
        targets=[x for x in body if isinstance(x,ast.FunctionDef) and x.name=='_ab_broadcast_targets'][-1]
        base=lambda prefix='ab_b_': Markup([[Button('Expired',prefix+'expired')],[Button('Home','ab_home')]])
        ns={'_CMA_BROADCAST_BASE':base,'_cma_add_button':lambda k:k,'_cma_broadcast_shortcuts':add_missing_broadcast_targets,'_CMA_TARGETS_BASE':base}
        exec(compile(ast.Module(body=[broadcast,targets],type_ignores=[]),str(source),'exec'),ns)
        def keys(k): return {b.callback_data for row in k.inline_keyboard for b in row}
        expected={'cma_compose_main','cma_compose_backup','cma_compose_both'}
        self.assertTrue(expected<=keys(ns['admin_broadcast_keyboard']()))
        self.assertTrue(expected<=keys(ns['_ab_broadcast_targets']()))
        for prefix in ('ab_s_','ab_m_'):
            self.assertFalse(expected & keys(ns['_ab_broadcast_targets'](prefix)))

    async def test_direct_callback_opens_correct_composer_and_clears_old_editor(self):
        def clear(ctx): ctx.user_data.pop('ab_input',None)
        self.a.clear_admin_editor=clear
        for target in ('main','backup','both'):
            msg=NS(reply_text=AsyncMock(return_value=NS(message_id=111)))
            q=NS(data='cma_compose_'+target,answer=AsyncMock(),message=msg)
            u=NS(effective_user=NS(id=99),effective_chat=NS(type='private'),callback_query=q)
            ctx=NS(user_data={'ab_input':{'action':'broadcast_exact'},'cma_preview':('old',)})
            with self.assertRaises(Stop): await self.a.callback(u,ctx)
            self.assertNotIn('ab_input',ctx.user_data)
            self.assertNotIn('cma_preview',ctx.user_data)
            self.assertEqual(ctx.user_data['cma_compose'][0],target)
            msg.reply_text.assert_awaited_once()

    async def test_navigation_cancels_membership_draft_not_other_workflows(self):
        ctx=NS(user_data={'cma_preview':('old',),'cma_compose':('main',111,0),'unrelated':'keep'})
        u=NS(effective_user=NS(id=99),effective_chat=NS(type='private'),callback_query=NS(data='cma_send_'+'a'*16))
        await self.a.leave_compose_on_navigation(u,ctx)
        self.assertIn('cma_preview',ctx.user_data)
        u.callback_query.data='admnav_broadcast'
        await self.a.leave_compose_on_navigation(u,ctx)
        self.assertEqual(ctx.user_data,{'unrelated':'keep'})

    async def test_live_recheck_joined_skipped_and_cooldown(self):
        bot=NS(id=100,send_message=AsyncMock(),get_chat_member=AsyncMock())
        async def live(chat_id,user_id):
            return NS(status='administrator' if user_id==100 else ('member' if user_id==1 else 'left'))
        bot.get_chat_member.side_effect=live
        text=self.a.custom_text('Your custom reminder')
        result=await self.a.send_notices(bot,'main',[1,3,6,7,8],text)
        self.assertEqual(result,(1,0,4)); self.assertEqual(bot.send_message.call_args.kwargs['chat_id'],3);self.assertEqual(bot.send_message.call_args.kwargs['text'],text)
        self.assertNotIn(3,self.a.candidates('main'))
        self.assertEqual(await self.a.send_notices(bot,'main',[3],text),(0,0,1))
    async def test_unknown_api_failure_not_absent(self):
        async def live(chat_id,user_id):
            if user_id==100: return NS(status='administrator')
            raise RuntimeError('network')
        bot=NS(id=100,send_message=AsyncMock(),get_chat_member=AsyncMock(side_effect=live))
        self.assertEqual(await self.a.send_notices(bot,'both',[3],self.a.custom_text('Reminder')),(0,0,1));bot.send_message.assert_not_called()
    async def test_disabled_and_revoked_consent(self):
        self.a.set_preference(3,False)
        self.assertEqual(self.a.candidates('both'),[])
        self.a.enabled=False
        bot=NS(send_message=AsyncMock());self.assertEqual(await self.a.send_notices(bot,'main',[1]),(0,0,1));bot.send_message.assert_not_called()
    async def test_compose_requires_exact_admin_reply_and_preview(self):
        context=NS(user_data={})
        msg=NS(reply_text=AsyncMock(return_value=NS(message_id=111)))
        await self.a.start_compose(msg,context,'both')
        self.assertEqual(context.user_data['cma_compose'][1],111)
        m=NS(text='Reminder text',reply_to_message=NS(message_id=112),reply_text=AsyncMock())
        u=NS(effective_user=NS(id=99),effective_chat=NS(type='private'),effective_message=m)
        await self.a.compose_reply(u,context);m.reply_text.assert_not_called()
        m.reply_to_message.message_id=111;u.effective_user.id=12
        await self.a.compose_reply(u,context);m.reply_text.assert_not_called()
        u.effective_user.id=99
        with self.assertRaises(Stop): await self.a.compose_reply(u,context)
        data=context.user_data['cma_preview'];self.assertEqual(data[1:3],('both',[3]));self.assertIn('Reminder text',data[4]);self.assertNotIn('cma_compose',context.user_data)
    async def test_confirm_once(self):
        token='ab'*8; text=self.a.custom_text('Test notice'); tasks=[]
        context=NS(user_data={'cma_preview':(token,'main',[1],time.monotonic()+100,text)},bot=NS(),application=NS(create_task=lambda c,**kw:tasks.append(asyncio.create_task(c))))
        q=NS(data='cma_send_'+token,answer=AsyncMock(),edit_message_text=AsyncMock(),message=NS(reply_text=AsyncMock()))
        u=NS(effective_user=NS(id=99),effective_chat=NS(type='private'),callback_query=q)
        with patch.object(self.a,'send_notices',new=AsyncMock(return_value=(1,0,0))) as send:
            with self.assertRaises(Stop): await self.a.callback(u,context)
            await asyncio.gather(*tasks);send.assert_awaited_once_with(context.bot,'main',[1],text)
            with self.assertRaises(Stop): await self.a.callback(u,context)
            self.assertEqual(send.await_count,1)
    async def test_nonadmin_cannot_confirm(self):
        q=NS(data='cma_send_'+'ab'*8,answer=AsyncMock())
        u=NS(effective_user=NS(id=12),effective_chat=NS(type='private'),callback_query=q)
        with self.assertRaises(Stop): await self.a.callback(u,NS(user_data={}))
        q.answer.assert_awaited_once()

if __name__=='__main__': unittest.main()
