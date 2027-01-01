"""Offline tests for the derived one-row member report; NEVER uses a live token."""
import csv
import io
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from user_member_index import MemberIndex, COLUMNS

B=-1004419682776
I=-1004427802629
BBC=-1004305251087
ALBUM=-1004242344769
D=-1001234567870
P=-1001234567871


class MemberIndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=Path(self.tmp.name)/'test.db'
        self.conn=lambda: sqlite3.connect(self.db)
        c=self.conn()
        c.executescript('''
            PRAGMA journal_mode=WAL;
            CREATE TABLE users (user_id INTEGER PRIMARY KEY,username TEXT,first_name TEXT,last_name TEXT,
                               language TEXT,can_receive INTEGER,last_seen TEXT,demo_count INTEGER,demo_requested INTEGER DEFAULT 0);
            CREATE TABLE demos (id INTEGER PRIMARY KEY,user_id INTEGER,demo_kind TEXT,joined_at TEXT,
                                remove_at TEXT,removed INTEGER);
            CREATE TABLE admin_marathi_demos (id INTEGER PRIMARY KEY,user_id INTEGER,status TEXT,remove_at TEXT,joined_at TEXT);
            CREATE TABLE subscriptions (id INTEGER PRIMARY KEY,user_id INTEGER,plan_amount REAL,end_at TEXT,status TEXT);
            CREATE TABLE lifetime_entitlements (user_id INTEGER,product_code TEXT,status TEXT,
                                                 PRIMARY KEY(user_id,product_code));
            CREATE TABLE lifetime_product_demos (chat_id INTEGER,user_id INTEGER,state TEXT,ends_at TEXT,
                                                PRIMARY KEY(chat_id,user_id));
            CREATE TABLE lifetime_permanent_members (chat_id INTEGER,user_id INTEGER,PRIMARY KEY(chat_id,user_id));
            CREATE TABLE lifetime_perm_scan (chat_id INTEGER,user_id INTEGER,state TEXT,PRIMARY KEY(chat_id,user_id));
            CREATE TABLE group_members (chat_id INTEGER, user_id INTEGER,plan_key TEXT,status TEXT,
                                         PRIMARY KEY(chat_id,user_id));
            CREATE TABLE backup_member_audit (chat_id INTEGER,user_id INTEGER,member_state TEXT,checked_at TEXT,
                                              PRIMARY KEY(chat_id,user_id));
            CREATE TABLE backup_gate_legacy (user_id INTEGER PRIMARY KEY);
            CREATE TABLE backup_gate_new (user_id INTEGER PRIMARY KEY,state TEXT);
            CREATE TABLE backup_gate_channel_members (user_id INTEGER PRIMARY KEY,present INTEGER);
        ''')
        now=datetime.now(timezone.utc)
        self.future=(now+timedelta(days=2)).isoformat()
        self.past=(now-timedelta(hours=2)).isoformat()
        c.executemany('INSERT INTO users VALUES(?,?,?, ?,?,?,?,?,?)',
                      [(i,f'user{i}','First','Last','mr',1,self.past,0,0) for i in range(1,1018)])
        c.execute('INSERT INTO demos VALUES(1,1,?,?,?,?)',('main',self.past,self.future,0))
        c.execute('INSERT INTO demos VALUES(2,1,?,?,?,?)',('main',self.past,self.past,1))
        c.execute('INSERT INTO demos VALUES(3,1,?,?,?,?)',('join_request_bonus',self.past,self.past,1))
        c.execute('INSERT INTO subscriptions VALUES(1,1,150,?,?)',(self.future,'active'))
        c.execute('INSERT INTO lifetime_entitlements VALUES(?,?,?)',(1,'bbc','active'))
        c.execute('INSERT INTO lifetime_product_demos VALUES(?,?,?,?)',(BBC,1,'completed',self.past))
        c.execute('INSERT INTO lifetime_product_demos VALUES(?,?,?,?)',(ALBUM,2,'invited',self.future))
        c.execute('INSERT INTO lifetime_permanent_members VALUES(?,?)',(BBC,1))
        c.execute('INSERT INTO lifetime_perm_scan VALUES(?,?,?)',(BBC,1,'member'))
        c.execute('INSERT INTO group_members VALUES(?,?,?,?)',(D,1,'150','active'))
        c.execute('INSERT INTO backup_member_audit VALUES(?,?,?,?)',(B,1,'member',self.past))
        c.execute('INSERT INTO backup_member_audit VALUES(?,?,?,?)',(I,1,'absent',self.past))
        c.execute('INSERT INTO backup_member_audit VALUES(?,?,?,?)',(I,2,'unknown',self.past))
        c.execute('INSERT INTO backup_gate_new VALUES(?,?)',(3,'verified'))
        c.execute('INSERT INTO backup_gate_channel_members VALUES(?,?)',(3,1))
        # One event-only ID is in the output, never invent an extra one for each demo.
        c.execute('INSERT INTO backup_member_audit VALUES(?,?,?,?)',(B,9999,'member',self.past))
        c.commit();c.close()
        self.index=MemberIndex(self.conn,backup_id=B,indian_id=I,bbc_id=BBC,album_id=ALBUM,
                               day_group_id=D,paid_group_id=P)
        self.index.initialize()

    def tearDown(self):
        self.tmp.cleanup()

    def test_one_user_one_row_and_correct_separation(self):
        n=self.index.refresh_all_pending()
        self.assertEqual(n,1018)
        result=self.index.refresh_user(1)
        self.assertEqual(result['marathi_150_demo'],'active')
        self.assertEqual(result['marathi_demo_sessions'],2)
        self.assertEqual(result['bbc_demo'],'used')
        self.assertEqual(result['album_275_demo'],'not_used')
        self.assertEqual(result['regular_paid_plan'],'150')
        self.assertEqual(result['regular_paid_status'],'active')
        self.assertEqual(result['bbc_lifetime_paid'],1)
        self.assertEqual(result['album_lifetime_paid'],0)
        self.assertEqual(result['bbc_permanent'],1)
        self.assertEqual(result['marathi_150_group'],'recorded_active')
        self.assertEqual(result['bbc_group'],'member')
        self.assertEqual(result['backup_channel'],'member')
        self.assertEqual(result['indian_masala'],'absent')
        self.assertEqual(self.index.refresh_user(2)['album_275_demo'],'invited')
        self.assertEqual(self.index.refresh_user(3)['backup_channel'],'observed_join')
        self.assertEqual(self.index.refresh_user(2)['indian_masala'],'unknown')
        self.assertIsNone(self.index.refresh_user(999999))
        blob=self.index.csv_bytes(refresh=True)
        self.assertTrue(blob.startswith(b'\xef\xbb\xbf'))
        records=list(csv.DictReader(io.StringIO(blob.decode('utf-8-sig'))))
        self.assertEqual(len(records),1018)
        self.assertEqual(len({x['user_id'] for x in records}),len(records))
        self.assertEqual(list(records[0]),list(COLUMNS))
        self.assertIn('9999',{x['user_id'] for x in records})

    def test_dirty_triggers_incremental_and_transactional(self):
        self.index.refresh_all_pending()
        c=self.conn()
        c.execute("UPDATE users SET username='newname' WHERE user_id=1")
        c.execute('INSERT INTO lifetime_entitlements VALUES(?,?,?)',(2,'album','active'))
        c.execute('UPDATE backup_member_audit SET member_state=? WHERE chat_id=? AND user_id=?',('absent',B,1))
        c.commit()
        dirty={r[0] for r in c.execute('SELECT user_id FROM user_member_dirty')}
        self.assertEqual(dirty,{1,2})
        self.assertEqual(self.index.refresh_dirty(limit=1),1)
        self.assertEqual(self.index.refresh_dirty(limit=50),1)
        self.assertEqual(self.index.refresh_dirty(limit=50),0)
        self.assertEqual(self.index.refresh_user(1)['username'],'newname')
        self.assertEqual(self.index.refresh_user(1)['backup_channel'],'absent')
        self.assertEqual(self.index.refresh_user(2)['album_lifetime_paid'],1)
        # Existing source tables are not modified by export/sync.
        self.assertEqual(c.execute('SELECT COUNT(*) FROM subscriptions').fetchone()[0],1)
        self.assertEqual(c.execute('SELECT COUNT(*) FROM demos').fetchone()[0],3)
        c.close()

    def test_repeated_initialize_and_changed_channel_ids(self):
        self.index.refresh_all_pending()
        self.index.initialize()
        self.assertEqual(self.index.stats()['pending'],0)
        alt=MemberIndex(self.conn,backup_id=-10088,indian_id=I,bbc_id=BBC,album_id=ALBUM,
                        day_group_id=D,paid_group_id=P)
        alt.initialize()
        self.assertEqual(alt.stats()['pending'],1018)
        self.assertEqual(alt.refresh_user(1)['backup_channel'],'unchecked')

    def test_deleted_data_does_not_delete_historical_identity(self):
        self.index.refresh_all_pending()
        c=self.conn()
        c.execute('DELETE FROM group_members WHERE user_id=1')
        c.commit();c.close()
        self.assertEqual(self.index.refresh_user(1)['marathi_150_group'],'unchecked')
        self.assertEqual(self.index.stats()['rows'],1018)

    def test_marathi_requested_without_demo_invite(self):
        c=sqlite3.connect(self.db)
        c.execute('UPDATE users SET demo_requested=1 WHERE user_id=?',(10,))
        c.commit();c.close()
        row=self.index.refresh_user(10)
        self.assertEqual(row['marathi_150_demo'],'requested')

    def test_export_spreadsheet_formula_is_not_executable(self):
        c=sqlite3.connect(self.db)
        c.execute('UPDATE users SET username=? WHERE user_id=1',('=HYPERLINK("https://example.org","x")',))
        c.commit();c.close()
        content=self.index.csv_bytes().decode('utf-8-sig')
        rows=list(csv.DictReader(io.StringIO(content)))
        self.assertTrue(rows[0]['username'].startswith("'=HYPERLINK"))

    def test_sqlite_primary_key_fast_lookup_plan(self):
        self.index.refresh_all_pending()
        c=self.conn()
        plan=c.execute('EXPLAIN QUERY PLAN SELECT * FROM user_member_index WHERE user_id=?',(1,)).fetchall()
        self.assertTrue(any('INTEGER PRIMARY KEY' in row[-1] for row in plan))
        c.close()


if __name__=='__main__':
    unittest.main()

class AdapterCompatibilityTests(MemberIndexTests):
    """Run through actual Railway's LocalConnection validity adapter, no Turso calls."""

    def setUp(self):
        super().setUp()
        from database_backend import DatabaseRouter, DatabaseConfig
        local=self.conn()
        local.execute('''CREATE TABLE _railway_local_state (
            singleton INTEGER PRIMARY KEY, version INTEGER, revision INTEGER,
            last_sync TEXT, installation_id TEXT, source_sha256 TEXT)''')
        local.execute("INSERT INTO _railway_local_state VALUES(1,0,0,'','test','digest')")
        local.commit();local.close()
        cfg=DatabaseConfig('turso',self.db,Path(self.tmp.name)/'legacy.db','libsql://offline','not-a-token')
        self.router=DatabaseRouter(cfg,cloud=object())
        self.router._started=True
        self.conn=self.router.connect
        self.index=MemberIndex(self.conn,backup_id=B,indian_id=I,bbc_id=BBC,album_id=ALBUM,
                               day_group_id=D,paid_group_id=P)
        self.index.initialize()

class SubscriptionAdapterIsolationTest(AdapterCompatibilityTests):
    def setUp(self):
        super().setUp()
        from database_backend import DONE
        c=sqlite3.connect(self.db)
        for col,ddl in [
            ('payment_id','INTEGER'),('start_at','TEXT'),('source','TEXT'),
            ('created_by','INTEGER')]:
            c.execute(f'ALTER TABLE subscriptions ADD COLUMN {col} {ddl}')
        c.execute(f'CREATE TABLE IF NOT EXISTS {DONE}(op_id TEXT PRIMARY KEY,committed_at TEXT)')
        c.commit();c.close()
        class FakeCloud:
            def __init__(self): self.push_calls=[]
            def push(self,intent):
                self.push_calls.append(intent)
                return 1
        self.router.cloud=FakeCloud()

    def test_local_insert_through_validity_adapter(self):
        self.index.refresh_all_pending()
        conn=self.conn()
        try:
            conn.execute('INSERT INTO subscriptions(id,user_id,plan_amount,end_at,status) VALUES(?,?,?,?,?)',
                         (9,5,300,self.future,'active'))
            conn.commit()
        finally: conn.close()
        self.assertEqual(len(self.router.cloud.push_calls),1)
        self.assertEqual(len(self.router.cloud.push_calls[0]['upserts']),1)
        self.assertEqual(self.index.refresh_user(5)['regular_paid_plan'],'300')
        self.assertEqual(self.index.refresh_user(5)['regular_paid_status'],'active')
