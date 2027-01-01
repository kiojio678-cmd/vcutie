import asyncio
import sqlite3
import tempfile
import unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch
import lifetime_access_audit as audit_module
from lifetime_access_audit import LifetimeAccessAudit
from lifetime_demo_protection import LifetimeDemoProtection

UTC=timezone.utc
A=-1001111111111; B=-1002222222222; C=-1003333333333; D=-1004444444444; R=-1003978521885

def ago(seconds): return (datetime.now(UTC)-timedelta(seconds=seconds)).isoformat()
def mem(uid=12,status='member',bot=False,**kw): return NS(status=status,user=NS(id=uid,is_bot=bot),**kw)

class BadRequest(Exception):
    pass


class Forbidden(Exception):
    pass


class Guard(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'test.sqlite'
        self.settings={};self.manual=set();self.paused=False;self.regular=('no_record','none')
        self.groups={'a':A,'b':B,'c':C,'d':D}
        self.manager=LifetimeDemoProtection(self.db,None,{'a':A,'b':B})
        self.manager.initialize()
        c=self.db()
        c.executescript('''CREATE TABLE users(user_id INTEGER);
         CREATE TABLE group_members(user_id INTEGER);
         CREATE TABLE lifetime_entitlements(user_id INTEGER,product_code TEXT,status TEXT);
         CREATE TABLE lifetime_payments(user_id INTEGER,plan_code TEXT,status TEXT,created_at TEXT);
         CREATE TABLE manual_access_grants(user_id INTEGER,chat_id INTEGER,active INTEGER);
         CREATE TABLE manual_group_validity(user_id INTEGER);''');c.commit();c.close()
        self.api={'db':self.db,'LIFETIME_PRODUCT_CHAT':self.groups,'LIFETIME_PLAN_CONFIG':{'plan_a':{'products':('a',)}},
         '_validity100_ids':lambda:set(),'_access_chat_rows':lambda active:[(R,300,'Regular excluded')],
         '_env_paid_reserved_ids':lambda:set(self.groups.values()),'_env_paid_chat_config':lambda:({},{}),
         'LIFETIME_DEMO_MANAGER':self.manager,'_mg_active':lambda u,c:(u,c) in self.manual,
         '_access_audit_classify':lambda *x:self.regular,'ADMIN_CHAT_ID':1,
         'get_setting':lambda k,d:self.settings.get(k,d),'_access_audit_auto_remove_enabled':lambda:True,
         'is_maintenance':lambda:self.paused,'DATABASE':NS(sync=lambda:None)}
        self.guard=LifetimeAccessAudit(self.api);self.guard.initialize()
        self.manager.strict_access_check=self.guard.protection
        self.bot=NS(id=99,ban_chat_member=AsyncMock(),unban_chat_member=AsyncMock())
        self.bot.get_chat_member=AsyncMock(side_effect=lambda c,u:mem(u,'administrator',can_restrict_members=True) if u==99 else mem(u))
    def db(self): return sqlite3.connect(self.path)
    def sql(self,s,args=()):
        c=self.db();r=c.execute(s,args);rows=r.fetchall();c.commit();c.close();return rows
    def event(self,uid=12,cid=A,old='left',new='member',seconds=45):
        return NS(chat=NS(id=cid),old_chat_member=mem(uid,old),new_chat_member=mem(uid,new),date=datetime.now(UTC)-timedelta(seconds=seconds))
    def witnessed(self,uid=12,cid=A):
        self.sql('UPDATE lifetime_audit_chats SET cutover=? WHERE chat_id=?',(ago(3600),cid));self.guard.record_event(self.event(uid,cid))
    async def check(self,uid=12,cid=A,**kw): return await self.guard.check(self.bot,cid,uid,self.guard.targets()[cid],**kw)
    def grant(self,uid=12,product='a',status='active'):self.sql('INSERT INTO lifetime_entitlements VALUES(?,?,?)',(uid,product,status))
    async def test_all_configured_groups_and_excluded_regular(self):
        self.assertEqual(set(self.guard.targets()),{A,B,C,D,R})
    async def test_exact_entitlement_and_wrong_product(self):
        self.grant();self.witnessed();await self.check();self.bot.ban_chat_member.assert_not_awaited();self.assertEqual(self.guard.row(A,12)[2],'paid')
        self.witnessed(cid=B);await self.check(cid=B);self.bot.ban_chat_member.assert_awaited_once_with(B,12)
    async def test_unauthorized_new_member_removed_and_can_rejoin(self):
        self.witnessed();await self.check();self.bot.ban_chat_member.assert_awaited_once_with(A,12);self.bot.unban_chat_member.assert_awaited_once_with(A,12,only_if_banned=True)
        self.assertEqual(self.guard.row(A,12)[2],'removed')
        self.guard.record_event(self.event(old='member',new='left',seconds=0));self.assertIn('Removed: 1',self.guard.report())
    async def test_historical_unknown_report_only(self):
        await self.check();self.bot.ban_chat_member.assert_not_awaited();self.assertEqual(self.guard.row(A,12)[2],'review')
    async def test_legacy_protected_but_revocation_wins(self):
        self.witnessed();self.sql('INSERT INTO lifetime_permanent_members VALUES(?,?,?,?,?,NULL)',(A,12,ago(7200),ago(7200),'legacy'))
        await self.check();self.bot.ban_chat_member.assert_not_awaited();self.assertTrue(self.manager.is_protected(A,12))
        self.grant(status='revoked');await self.check();self.bot.ban_chat_member.assert_awaited_once()
    async def test_manual_temporary_access_not_promoted(self):
        self.witnessed();self.manual.add((12,A));await self.check();self.bot.ban_chat_member.assert_not_awaited();self.assertTrue(self.manager.is_protected(A,12));self.assertFalse(self.manager.protect(A,12,'scan'))
        self.manual.clear();await self.check();self.bot.ban_chat_member.assert_awaited_once()
    async def test_existing_manual_grant(self):
        self.witnessed();self.sql('INSERT INTO manual_access_grants VALUES(?,?,1)',(12,A));await self.check();self.bot.ban_chat_member.assert_not_awaited()
    async def test_demo_active_and_expired(self):
        self.witnessed();self.sql('INSERT INTO lifetime_product_demos(chat_id,user_id,state,invite_link,requested_at,invite_expires_at,ends_at) VALUES(?,?,?,?,?,?,?)',(A,12,'active','link',ago(60),ago(-600),ago(-100)))
        await self.check();self.bot.ban_chat_member.assert_not_awaited()
        self.sql('UPDATE lifetime_product_demos SET ends_at=?',(ago(1),));await self.check();self.bot.ban_chat_member.assert_awaited_once()
    async def test_unverified_member_not_promoted(self):
        self.witnessed();self.assertFalse(self.manager.protect(A,12,'grandfathered_member_scan'));self.assertFalse(self.manager.is_protected(A,12));self.assertEqual(self.sql('SELECT * FROM lifetime_permanent_members'),[])
    async def test_approved_payment_missing_entitlement_is_review(self):
        self.witnessed();self.sql('INSERT INTO lifetime_payments VALUES(?,?,?,?)',(12,'plan_a','approved',ago(100)));await self.check();self.bot.ban_chat_member.assert_not_awaited();self.assertEqual(self.guard.row(A,12)[2],'review')
    async def test_switch_maintenance_readonly(self):
        self.witnessed();self.paused=True;await self.check();self.paused=False;self.settings['lifetime_audit_auto_remove']='0';await self.check();self.settings.clear();await self.check(allow_remove=False);self.bot.ban_chat_member.assert_not_awaited();await self.check();self.bot.ban_chat_member.assert_awaited_once()
    async def test_no_permission_or_admin_or_api_failure(self):
        self.witnessed();self.bot.get_chat_member.side_effect=lambda c,u:mem(u,'administrator') if u==99 else mem(u);await self.check();self.bot.ban_chat_member.assert_not_awaited()
        self.bot.get_chat_member.side_effect=lambda c,u:mem(u,'administrator',can_restrict_members=True);await self.check();self.bot.ban_chat_member.assert_not_awaited()
        self.bot.get_chat_member.side_effect=RuntimeError('api unavailable');await self.check();self.bot.ban_chat_member.assert_not_awaited();self.assertEqual(self.guard.row(A,12)[2],'review')
    async def test_payment_between_checks(self):
        self.witnessed();old=self.guard.classify;calls=[]
        def classify(*args):
            calls.append(1)
            if len(calls)==2:self.grant()
            return old(*args)
        self.guard.classify=classify;await self.check();self.bot.ban_chat_member.assert_not_awaited();self.assertEqual(self.guard.row(A,12)[2],'paid')
    async def test_regular_scope_grace_and_sync_failure(self):
        self.witnessed(cid=R);self.regular=('expired_grace','36h');await self.check(cid=R);self.bot.ban_chat_member.assert_not_awaited()
        self.regular=('wrong_plan','not eligible');self.api['DATABASE'].sync=lambda: (_ for _ in ()).throw(RuntimeError('unavailable'));await self.check(cid=R);self.bot.ban_chat_member.assert_not_awaited()
        self.api['DATABASE'].sync=lambda:None;await self.check(cid=R);self.bot.ban_chat_member.assert_awaited_once_with(R,12)
    async def test_conflict_and_group_change(self):
        self.api['MAIN_CHANNEL_ID']=A;self.assertNotIn(A,self.guard.targets());self.api.pop('MAIN_CHANNEL_ID');self.groups['e']=A;self.assertNotIn(A,self.guard.targets());self.groups.pop('e');self.assertIn(A,self.guard.targets())
    async def test_restart_cutover_and_missing_events(self):
        self.witnessed();cutoff=self.guard.cutoff(A);second=LifetimeAccessAudit(self.api);second.initialize();self.assertEqual(second.cutoff(A),cutoff);self.assertEqual(second.row(A,12)[2],'pending')
        self.guard.record_event(self.event(uid=15,seconds=7200));await self.check(uid=15);self.bot.ban_chat_member.assert_not_awaited()
    async def test_known_scan_and_report(self):
        self.sql('INSERT INTO users VALUES(12)');self.assertIn(12,self.guard.candidates(A));self.assertIn('Known users',self.guard.report())
    async def test_no_automatic_removal_if_just_joined(self):
        self.sql('UPDATE lifetime_audit_chats SET cutover=? WHERE chat_id=?',(ago(3600),A));self.guard.record_event(self.event(seconds=2));await self.check();self.bot.ban_chat_member.assert_not_awaited()

    def audit_detail(self, uid=12, cid=A):
        return self.sql(
            'SELECT detail FROM lifetime_audit_members WHERE chat_id=? AND user_id=?',
            (cid, uid)
        )[0][0]

    async def test_id_errors_grouped_per_chat_and_kept_in_review(self):
        for uid in (12,13,14,15):
            self.sql('INSERT INTO users VALUES(?)', (uid,))
        def lookup(cid, uid):
            if uid == self.bot.id:
                return mem(uid,'administrator',can_restrict_members=True)
            if cid == A and uid in (12,13):
                raise BadRequest('Participant_id_invalid')
            if cid == A and uid == 14:
                raise BadRequest('Bad Request: user not found')
            return mem(uid,'left')
        self.bot.get_chat_member.side_effect=lookup
        with patch('lifetime_access_audit.asyncio.sleep',new=AsyncMock()), \
                self.assertLogs('lifetime_access_audit',level='INFO') as logs:
            self.assertTrue(await self.guard.run(self.bot))
        self.assertEqual(len(logs.records),1)
        self.assertEqual(logs.records[0].levelname,'INFO')
        self.assertIn('participant_id_invalid=2',logs.output[0])
        self.assertIn('user_not_found=1',logs.output[0])
        for uid in (12,13,14):
            self.assertEqual(self.guard.row(A,uid)[2],'review')
            self.assertIsNone(self.guard.row(B,uid))
        self.assertIsNone(self.guard.row(A,15))
        self.assertIn('participant_id_invalid',self.guard.report())
        self.bot.ban_chat_member.assert_not_awaited()
        self.bot.unban_chat_member.assert_not_awaited()

    async def test_historical_retry_survives_restart_and_is_per_chat(self):
        self.sql('INSERT INTO users VALUES(12)')
        self.bot.get_chat_member.side_effect=BadRequest('USER_ID_INVALID')
        await self.check()
        restarted=LifetimeAccessAudit(self.api)
        restarted.initialize()
        self.assertNotIn(12,restarted.candidates(A))
        self.assertIn(12,restarted.candidates(B))
        self.sql('UPDATE lifetime_audit_members SET checked_at=? WHERE user_id=?',(ago(3601),12))
        self.assertIn(12,restarted.candidates(A))
        self.grant()
        self.bot.get_chat_member.side_effect=None
        self.bot.get_chat_member.return_value=mem()
        await restarted.check(self.bot,A,12,restarted.targets()[A])
        self.assertEqual(restarted.row(A,12)[2],'paid')
        self.assertNotIn('BadRequest', self.audit_detail())
        self.bot.ban_chat_member.assert_not_awaited()

    async def test_delayed_id_does_not_consume_next_slot(self):
        for uid in (12,13,14):
            self.sql('INSERT INTO users VALUES(?)',(uid,))
        self.bot.get_chat_member.side_effect=BadRequest('Member not found')
        await self.check()
        self.assertEqual(self.guard.candidates(A,limit=2),[13])
        self.assertEqual(self.guard.candidates(A,limit=2),[14])

    async def test_new_event_overrides_cooldown_and_remains_eligible(self):
        self.sql('INSERT INTO users VALUES(12)')
        self.bot.get_chat_member.side_effect=BadRequest('USER_NOT_PARTICIPANT')
        await self.check()
        self.assertNotIn(12,self.guard.candidates(A))
        self.witnessed()
        self.assertIn(12,self.guard.candidates(A))
        with self.assertLogs('lifetime_access_audit',level='WARNING') as logs:
            await self.check()
        self.assertIn('USER_NOT_PARTICIPANT',logs.output[0])
        self.assertEqual(self.guard.row(A,12)[2],'review')
        self.assertIn(12,self.guard.candidates(A))
        self.bot.ban_chat_member.assert_not_awaited()

    async def test_event_during_failed_historical_lookup_is_not_overwritten(self):
        def race(cid,uid):
            self.witnessed(uid,cid)
            raise BadRequest('Participant_id_invalid')
        self.bot.get_chat_member.side_effect=race
        await self.check()
        self.assertEqual(self.guard.row(A,12)[2],'pending')
        self.assertIn(12,self.guard.candidates(A))
        self.bot.ban_chat_member.assert_not_awaited()

    async def test_other_bad_requests_are_visible_without_id_delay(self):
        self.sql('INSERT INTO users VALUES(12)')
        for error in (BadRequest('Chat not found'),Forbidden('Bot was kicked'),
                      BadRequest('Not enough rights to restrict/unrestrict chat member'),
                      BadRequest('Unexpected Telegram response')):
            self.bot.get_chat_member.side_effect=error
            with self.assertLogs('lifetime_access_audit',level='WARNING') as logs:
                await self.check()
            self.assertIn(str(error),logs.output[0])
            self.assertIn('step=getChatMember(user)',logs.output[0])
            self.assertIn(str(error),self.guard.report())
            self.assertEqual(self.guard.row(A,12)[2],'review')
            self.sql('UPDATE lifetime_audit_chats SET scan_cursor=0 WHERE chat_id=?',(A,))
            self.assertIn(12,self.guard.candidates(A))
        self.bot.ban_chat_member.assert_not_awaited()

    async def test_no_tokens_urls_or_raw_db_text_in_report_or_logs(self):
        token='123456789:example_SECRET_abcdefghij0123456789'
        detail=f'Bad ID\nhttps://api.telegram.org/bot{token}/getChatMember {token} token=secretValue ' + 'x'*350
        self.bot.get_chat_member.side_effect=BadRequest(detail)
        with self.assertLogs('lifetime_access_audit',level='WARNING') as logs:
            await self.check()
        for value in (self.guard.report(),self.audit_detail(),logs.output[0],self.guard.last_error):
            self.assertIn('Bad ID',value)
            for secret in (token,'secretValue','api.telegram.org','x'*121):
                self.assertNotIn(secret,value)
        self.assertNotIn('\n',self.audit_detail())
        self.bot.get_chat_member.side_effect=RuntimeError('private DB error')
        with self.assertLogs('lifetime_access_audit',level='WARNING') as logs:
            await self.check()
        self.assertNotIn('private DB error',logs.output[0]+self.guard.report()+self.audit_detail())

    async def test_bot_preflight_failure_is_not_a_user_status(self):
        self.sql('INSERT INTO users VALUES(12)')
        self.bot.get_chat_member.side_effect=BadRequest('Chat not found')
        with self.assertLogs('lifetime_access_audit',level='WARNING') as logs:
            await self.guard.run(self.bot)
        self.assertIn('step=getChatMember(bot)',logs.output[0])
        self.assertIn('Chat not found',self.guard.report())
        self.assertIsNone(self.guard.row(A,12))
        self.bot.ban_chat_member.assert_not_awaited()

    async def test_failed_live_recheck_does_not_ban(self):
        self.witnessed()
        self.bot.get_chat_member.side_effect=[
            mem(),mem(99,'administrator',can_restrict_members=True),BadRequest('User not found')]
        with self.assertLogs('lifetime_access_audit',level='WARNING') as logs:
            await self.check()
        self.assertIn('step=getChatMember(user recheck)',logs.output[0])
        self.assertEqual(self.guard.row(A,12)[2],'review')
        self.bot.ban_chat_member.assert_not_awaited()
        self.bot.unban_chat_member.assert_not_awaited()

    async def test_ban_and_unban_failures_are_distinct(self):
        self.witnessed()
        self.bot.ban_chat_member.side_effect=BadRequest('User not found')
        with self.assertLogs('lifetime_access_audit',level='WARNING') as logs:
            await self.check()
        self.assertIn('step=banChatMember',logs.output[0])
        self.assertEqual(self.guard.row(A,12)[2],'review')
        self.bot.unban_chat_member.assert_not_awaited()
        self.bot.ban_chat_member.side_effect=None
        self.bot.unban_chat_member.side_effect=BadRequest('Insufficient privileges')
        with self.assertLogs('lifetime_access_audit',level='WARNING') as logs:
            await self.check()
        self.assertIn('step=unbanChatMember',logs.output[0])
        self.assertEqual(self.guard.row(A,12)[2],'removed')
        self.assertIn('unban needs Admin review',self.guard.report())


    def use_schedule_db(self):
        self.sql('CREATE TABLE IF NOT EXISTS bot_settings (key TEXT PRIMARY KEY,value TEXT NOT NULL)')
        def setting(key, default):
            rows=self.sql('SELECT value FROM bot_settings WHERE key=?',(key,))
            return rows[0][0] if rows else self.settings.get(key,default)
        self.api['get_setting']=setting
        self.t0=datetime(2026,12,14,3,0,tzinfo=audit_module.IST)
        clock=patch('lifetime_access_audit.now_ist',return_value=self.t0)
        self.clock=clock.start()
        self.addCleanup(clock.stop)
        delay=patch('lifetime_access_audit.asyncio.sleep',new=AsyncMock())
        delay.start()
        self.addCleanup(delay.stop)

    def schedule(self):
        app=NS(bot_data={},job_queue=Mock(),add_handler=Mock())
        ext=NS(ChatMemberHandler=Mock(), CommandHandler=Mock(),CallbackQueryHandler=Mock(),
               ApplicationHandlerStop=RuntimeError)
        telegram=NS(InlineKeyboardButton=Mock(),InlineKeyboardMarkup=Mock(),ext=ext)
        with patch.dict('sys.modules',{'telegram':telegram,'telegram.ext':ext}):
            audit_module.install_lifetime_access_audit(app,self.api)
            audit_module.install_lifetime_access_audit(app,self.api)
        return app.job_queue

    async def test_schedule_ist_no_restart_before_slot(self):
        self.use_schedule_db()
        self.clock.return_value=self.t0-timedelta(seconds=1)
        jobs=self.schedule()
        jobs.run_daily.assert_called_once()
        jobs.run_once.assert_not_called()
        jobs.run_repeating.assert_called_once()
        when=jobs.run_daily.call_args.kwargs['time']
        self.assertEqual(when.strftime('%H:%M'),'03:00')
        self.assertEqual(when.tzinfo.key,'Asia/Kolkata')
        self.assertEqual(jobs.run_repeating.call_args.kwargs['name'],'extra_paid_access_audit')
        self.assertEqual(jobs.run_repeating.call_args.kwargs['interval'],60)
        self.assertFalse(await self.guard.run(self.bot,family='lifetime'))
        self.bot.get_chat_member.assert_not_awaited()
        self.clock.return_value=self.t0
        await jobs.run_daily.call_args.args[0](NS(bot=self.bot))
        self.assertEqual({c.args[0] for c in self.bot.get_chat_member.await_args_list},{A,B,C,D})
        self.assertIn('2026-12-14 03:00',self.guard.report())

    async def test_late_start_daily_duplicate_callbacks_and_restart(self):
        self.use_schedule_db()
        self.clock.return_value=self.t0+timedelta(hours=8)
        jobs=self.schedule()
        jobs.run_once.assert_called_once()
        ctx=NS(bot=self.bot)
        await jobs.run_once.call_args.args[0](ctx)
        self.assertEqual(self.bot.get_chat_member.await_count,4)
        await jobs.run_daily.call_args.args[0](ctx)
        jobs2=self.schedule()
        jobs2.run_once.assert_not_called()
        await jobs2.run_daily.call_args.args[0](ctx)
        self.assertEqual(self.bot.get_chat_member.await_count,4)
        self.clock.return_value=self.t0+timedelta(days=1)
        await jobs2.run_daily.call_args.args[0](ctx)
        self.assertEqual(self.bot.get_chat_member.await_count,8)
        self.assertIn('2026-12-15 03:00',self.guard.report())

    async def test_only_extra_paid_in_every_minute_job(self):
        self.use_schedule_db()
        self.sql('INSERT INTO users VALUES(12)')
        self.witnessed()
        jobs=self.schedule()
        with self.assertLogs('lifetime_access_audit',level='INFO') as result:
            def lookup(cid,uid):
                if uid==99: return mem(uid,'administrator')
                raise BadRequest('User not found')
            self.bot.get_chat_member.side_effect=lookup
            await jobs.run_repeating.call_args.args[0](NS(bot=self.bot))
        self.assertIn('family=regular',result.output[0])
        self.assertEqual([c.args[0] for c in self.bot.get_chat_member.await_args_list],[R,R])
        self.assertEqual(self.guard.row(A,12)[2],'pending')
        self.assertEqual(self.sql('SELECT scan_cursor FROM lifetime_audit_chats WHERE chat_id=?',(A,)),[(0,)])
        self.assertEqual(self.sql('SELECT * FROM bot_settings'),[])
        self.bot.ban_chat_member.assert_not_awaited()

    async def test_manual_read_only_does_not_consume_daily_or_authorize(self):
        self.use_schedule_db()
        self.witnessed()
        self.assertTrue(await self.guard.run(self.bot,allow_remove=False,limit=20))
        self.bot.ban_chat_member.assert_not_awaited()
        self.assertEqual(self.sql('SELECT * FROM bot_settings'),[])
        self.assertTrue(await self.guard.run(self.bot,family='lifetime'))
        self.bot.ban_chat_member.assert_awaited_once_with(A,12)
        self.assertFalse(await self.guard.run(self.bot,family='lifetime'))

    async def test_daily_covers_more_than_ten_joins_without_scanning_all_known_users(self):
        self.use_schedule_db()
        for uid in range(101,116):
            self.witnessed(uid)
            self.grant(uid)
        for uid in range(21,31):
            self.sql('INSERT INTO users VALUES(?)',(uid,))
        with self.assertLogs('lifetime_access_audit',level='INFO') as logs:
            await self.guard.run(self.bot,family='lifetime')
        self.assertIn('membership_checks=35',logs.output[-1])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM lifetime_audit_members WHERE chat_id=? AND state='paid'",(A,)),[(15,)])
        self.assertEqual([c.args[1] for c in self.bot.get_chat_member.await_args_list if c.args[0]==B],[99,21,22,23,24,25])
        self.bot.ban_chat_member.assert_not_awaited()

    async def test_parallel_claim_and_event_after_scan(self):
        self.use_schedule_db()
        second=LifetimeAccessAudit(self.api)
        second.initialize()
        result=await asyncio.gather(self.guard.run(self.bot,family='lifetime'),second.run(self.bot,family='lifetime'))
        self.assertEqual(sum(result),1)
        self.assertEqual(self.bot.get_chat_member.await_count,4)
        self.witnessed()
        self.assertFalse(await self.guard.run(self.bot,family='lifetime'))
        self.assertEqual(self.guard.row(A,12)[2],'pending')
        self.bot.ban_chat_member.assert_not_awaited()
        self.clock.return_value=self.t0+timedelta(days=1)
        await self.guard.run(self.bot,family='lifetime')
        self.bot.ban_chat_member.assert_awaited_once_with(A,12)

    async def test_daily_waits_for_busy_scan_not_skipped(self):
        self.use_schedule_db()
        async with self.guard.lock:
            job=asyncio.create_task(self.guard.run(self.bot,family='lifetime'))
            await asyncio.wait([job],timeout=0.01)
            self.assertFalse(job.done())
            self.assertFalse(await self.guard.run(self.bot,family='regular'))
        self.assertTrue(await asyncio.wait_for(job,timeout=2))
        self.assertEqual(self.bot.get_chat_member.await_count,4)

    async def test_maintenance_and_auto_off_respected_by_daily_worker(self):
        self.use_schedule_db()
        self.witnessed()
        self.paused=True
        await self.guard.run(self.bot,family='lifetime')
        self.bot.ban_chat_member.assert_not_awaited()
        self.paused=False
        self.clock.return_value=self.t0+timedelta(days=1)
        self.settings['lifetime_audit_auto_remove']='0'
        await self.guard.run(self.bot,family='lifetime')
        self.bot.ban_chat_member.assert_not_awaited()


if __name__=='__main__':unittest.main()
