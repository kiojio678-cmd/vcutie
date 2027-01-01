"""V34: old DB migration, complete scan population, retry safety and mirror."""
import asyncio
import csv
import io
import json
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
from channel_membership_admin import ChannelAudit, now_utc
from local_cloud_mirror import LocalCloudRowMirror

MAIN, BACKUP = -1001, -1002

class NetworkError(Exception): pass
class BadRequest(Exception): pass
class RetryAfter(Exception):
    retry_after=30

class AuditV34Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'legacy.sqlite3'
        self.connect=lambda:sqlite3.connect(str(self.path),timeout=10)
        self.a=ChannelAudit(self.connect,MAIN,BACKUP,99)
        self.a.enabled=True
        self.a.batch=20
        self.a.fresh_hours=6
        # Exact old schema with a preexisting member/notice preference.
        with closing(self.connect()) as c, c:
            c.execute('CREATE TABLE users(user_id INTEGER PRIMARY KEY, can_receive INTEGER)')
            c.execute('INSERT INTO users VALUES(1,1)')
            c.execute('CREATE TABLE subscriptions(user_id INTEGER PRIMARY KEY, expiry TEXT)')
            c.execute("INSERT INTO subscriptions VALUES(1,'2030-01-01')")
            c.execute('''CREATE TABLE backup_member_audit (
                chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
                member_state TEXT NOT NULL DEFAULT 'unknown', checked_at TEXT NOT NULL,
                check_source TEXT NOT NULL DEFAULT 'poll', cloud_synced_at TEXT,
                PRIMARY KEY(chat_id,user_id))''')
            c.execute('INSERT INTO backup_member_audit VALUES(?,?,?,?,?,NULL)',(MAIN,1,'member',now_utc().isoformat(),'poll'))
            c.execute('''CREATE TABLE channel_notice_preferences(
                user_id INTEGER PRIMARY KEY, enabled INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL, last_attempt_at TEXT)''')
            c.execute('INSERT INTO channel_notice_preferences VALUES(?,?,?,NULL)',(1,0,now_utc().isoformat()))
        self.a.initialize()

    def row(self,cid,uid):
        with closing(self.connect()) as c:
            return c.execute('SELECT member_state,last_error,failure_count,next_retry_at FROM backup_member_audit WHERE chat_id=? AND user_id=?',(cid,uid)).fetchone()

    def test_additive_idempotent_migration_preserves_existing_data(self):
        self.a.initialize()
        self.assertEqual(self.row(MAIN,1),('member',None,0,None))
        with closing(self.connect()) as c:
            self.assertEqual(c.execute('SELECT * FROM subscriptions').fetchall(),[(1,'2030-01-01')])
            self.assertEqual(c.execute('SELECT * FROM users').fetchall(),[(1,1)])
            self.assertEqual(c.execute('SELECT enabled FROM channel_notice_preferences WHERE user_id=1').fetchone()[0],0)
            self.assertEqual(len(c.execute('PRAGMA table_info(backup_member_audit)').fetchall()),9)

    async def test_event_only_ids_scanned_in_other_channel(self):
        self.a.record(MAIN,2,'member','join_leave_event')
        self.a.record(BACKUP,3,'member','join_leave_event')
        with closing(self.connect()) as c,c:
            c.execute('INSERT INTO backup_member_audit(chat_id,user_id,member_state,checked_at,check_source) VALUES(?,?,?,?,?)',(-9999,4,'member',now_utc().isoformat(),'poll'))
        self.assertEqual(self.a.batch_ids(MAIN),[3])
        self.assertEqual(self.a.batch_ids(BACKUP),[1,2])
        self.assertIn('Known/observed user IDs: 3',self.a.report())
        async def lookup(chat_id,user_id):
            return NS(status='administrator' if user_id==99 else 'left')
        bot=NS(id=99,get_chat_member=AsyncMock(side_effect=lookup))
        with patch('channel_membership_admin.asyncio.sleep',new=AsyncMock()):
            n,detail=await self.a.scan_result(bot)
        self.assertEqual(n,3)
        self.assertIn('MAIN: joined 0, not joined 1',detail)
        self.assertEqual(self.a.report().count('Unchecked: 0'),2)
        self.assertEqual(self.row(MAIN,3)[0],'absent')
        self.assertEqual(self.row(BACKUP,2)[0],'absent')
        self.assertNotIn(2,self.a.candidates('both')) # observation is not consent

    def test_unchecked_then_unknown_due_then_stale(self):
        self.a.record(MAIN,2,'unknown','error',error_kind='BadRequest')
        self.a.record(MAIN,3,'member','poll',(now_utc()-timedelta(hours=10)).isoformat())
        self.a.record(BACKUP,4,'member','join_leave_event')
        self.assertEqual(self.a.batch_ids(MAIN),[4,3])
        with closing(self.connect()) as c,c:
            c.execute('UPDATE backup_member_audit SET next_retry_at=NULL WHERE chat_id=? AND user_id=2',(MAIN,))
        self.assertEqual(self.a.batch_ids(MAIN),[4,2,3])

    async def test_transient_retry_success_and_reset(self):
        self.a.record(BACKUP,1,'unknown','error',error_kind='NetworkError')
        self.assertEqual(self.row(BACKUP,1)[2],1)
        bot=NS(get_chat_member=AsyncMock(side_effect=[NetworkError('temporary read failure'),NS(status='member')]))
        with patch('channel_membership_admin.asyncio.sleep',new=AsyncMock()):
            self.assertEqual(await self.a.check(bot,BACKUP,1),'member')
        self.assertEqual(bot.get_chat_member.await_count,2)
        self.assertEqual(self.row(BACKUP,1),('member',None,0,None))

    async def test_invalid_participant_stays_unknown_and_backoff(self):
        bot=NS(get_chat_member=AsyncMock(side_effect=BadRequest('Participant_id_invalid')))
        self.assertEqual(await self.a.check(bot,BACKUP,1),'unknown')
        self.assertEqual(bot.get_chat_member.await_count,1)
        state,err,n,next_at=self.row(BACKUP,1)
        self.assertEqual((state,err,n),('unknown','Participant_id_invalid',1))
        self.assertGreater(next_at,now_utc().isoformat())
        self.assertNotIn(1,self.a.batch_ids(BACKUP))
        self.assertEqual(self.a.missing_rows('backup'),[])
        # The persisted category is visible in the audit CSV.
        row=next(csv.DictReader(io.StringIO(self.a.csv_bytes().decode('utf-8-sig'))))
        self.assertEqual(row['backup_last_error'],'Participant_id_invalid')
        self.assertEqual(row['backup_failure_count'],'1')

    async def test_rate_limit_does_not_write_unverified_row(self):
        bot=NS(get_chat_member=AsyncMock(side_effect=RetryAfter()))
        self.assertEqual(await self.a.check(bot,BACKUP,1),'unknown')
        self.assertIsNone(self.row(BACKUP,1))
        self.assertEqual(bot.get_chat_member.await_count,1)
        n,detail=await self.a.scan_result(bot)
        self.assertEqual(n,0)
        self.assertIn('rate limit',detail)

    async def test_busy_reason(self):
        async with self.a.lock:
            n,detail=await self.a.scan_result(NS())
        self.assertEqual(n,0)
        self.assertIn('already running',detail)

    def test_mirror_reseeds_existing_rows_after_schema_change(self):
        # Reproduce pre-migration schema and mirror registration in a separate DB.
        path=Path(self.tmp.name)/'mirror.sqlite3'
        connect=lambda:sqlite3.connect(str(path),timeout=10)
        with closing(connect()) as c,c:
            c.execute('''CREATE TABLE backup_member_audit(chat_id INTEGER NOT NULL,
                       user_id INTEGER NOT NULL,member_state TEXT NOT NULL,
                       checked_at TEXT NOT NULL,check_source TEXT NOT NULL,
                       cloud_synced_at TEXT,PRIMARY KEY(chat_id,user_id))''')
            c.execute('INSERT INTO backup_member_audit VALUES(?,?,?,?,?,NULL)',(MAIN,12,'member',now_utc().isoformat(),'poll'))
        mirror=LocalCloudRowMirror(NS(_raw=connect))
        mirror.initialize()
        a=ChannelAudit(connect,MAIN,BACKUP,99)
        a.initialize()
        mirror.initialize() # same startup rescan as V32
        with closing(connect()) as c:
            data=json.loads(c.execute("SELECT row_json FROM _railway_local_row_sync_pending WHERE table_name='backup_member_audit'").fetchone()[0])
        self.assertEqual(data['member_state'],'member')
        self.assertEqual(data['failure_count'],0)
        self.assertIn('last_error',data)
        self.assertIn('next_retry_at',data)
        a.record(MAIN,12,'unknown','error',error_kind='NetworkError')
        with closing(connect()) as c:
            data=json.loads(c.execute("SELECT row_json FROM _railway_local_row_sync_pending WHERE table_name='backup_member_audit'").fetchone()[0])
        self.assertEqual(data['last_error'],'NetworkError')
        self.assertEqual(data['failure_count'],1)

if __name__=='__main__': unittest.main()
