import sqlite3, tempfile, unittest, pathlib, sys, types
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace as NS
from database_backend import DatabaseRouter, DatabaseConfig, STATE
from local_cloud_mirror import LocalCloudRowMirror
from left_group_notification import LeftGroupNotification, error_code

class Stop(Exception): pass

class ProductionAdapterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        p=pathlib.Path(tmp.name)/'test.db'
        self.router=DatabaseRouter(DatabaseConfig('turso',p,p.with_name('legacy.db'),url='https://example.invalid',token='dummy',local_first=True),cloud=object())
        self.router._started=True
        with self.router._raw() as c:
            c.executescript(f'CREATE TABLE {STATE}(singleton INTEGER PRIMARY KEY,version INTEGER,revision INTEGER,last_sync TEXT); INSERT INTO {STATE} VALUES(1,0,0,NULL); CREATE TABLE users(user_id INTEGER PRIMARY KEY,can_receive INTEGER); INSERT INTO users VALUES(1,1); CREATE TABLE blocked_users(user_id INTEGER PRIMARY KEY);')
        c.close()
        self.a=LeftGroupNotification(self.router.connect,1,{})
        self.assertTrue(self.a.try_initialize())
        LocalCloudRowMirror(self.router).initialize()
        self.stub=types.ModuleType('telegram.ext'); self.stub.ApplicationHandlerStop=Stop
    async def cmd(self, text, reply_error=None):
        msg=NS(text=text,reply_text=AsyncMock(side_effect=reply_error))
        u=NS(effective_message=msg,effective_user=NS(id=1,is_bot=False),effective_chat=NS(type='private'))
        with patch.dict(sys.modules,{'telegram.ext':self.stub}):
            with self.assertRaises(Stop): await self.a.command(u,None)
        return msg.reply_text.call_args.args[0]
    async def test_production_wrapper_preferences_and_mirror(self):
        self.assertIn('notices: ON',await self.cmd('/groupupdates_on'))
        self.assertEqual(self.a.preference(1),'ON')
        self.assertIn('notices: OFF',await self.cmd('/groupupdates_off'))
        self.assertEqual(self.a.preference(1),'OFF')
        c=self.router._raw()
        self.assertEqual(c.execute("SELECT COUNT(*) FROM _railway_local_row_sync_pending WHERE table_name='left_group_notice_preferences'").fetchone()[0],1)
        c.close()
    async def test_missing_column_and_admin_report(self):
        # Simulate a legacy schema without the required reachability column.
        c=self.router._raw();c.execute('DROP TABLE users');c.execute('CREATE TABLE users(user_id INTEGER PRIMARY KEY)');c.execute('INSERT INTO users VALUES(1)');c.close()
        self.assertIn('DB_COLUMN_MISSING',await self.cmd('/groupupdates_on'))
        self.assertIn('write_preference: DB_COLUMN_MISSING',await self.cmd('/leftgroupstatus'))
        self.assertEqual(self.a.preference(1),'OFF')
    async def test_reply_failure_is_not_database_failure(self):
        class NetworkError(Exception): pass
        await self.cmd('/groupupdates_on',NetworkError('secret'))
        self.assertEqual(self.a.preference(1),'ON')
        self.assertEqual(self.a.last_issue,'reply: TELEGRAM_NETWORKERROR')
    def test_error_code_redaction(self):
        self.assertEqual(error_code(sqlite3.OperationalError('database is locked secret')),'DB_BUSY')
        self.assertEqual(error_code(sqlite3.OperationalError('not authorized secret')),'DB_AUTHORIZATION')
        self.assertEqual(error_code(RuntimeError('secret')),'INTERNAL_ERROR')
