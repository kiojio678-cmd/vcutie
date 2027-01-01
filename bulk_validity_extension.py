"""Admin-confirmed batch validity extensions for ACTIVE ₹150/₹300 subscriptions.

Source-of-truth: subscriptions in Railway local DB when local-first enabled.
The per-user job ledger and subscription grant commit together locally, with
an atomic durable Turso outbox receipt; cloud delivery is asynchronous.
Legacy cloud-first mode still uses the DatabaseRouter distributed journal.
No lifetime entitlement, payment, demo or membership table is modified.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import sqlite3
import uuid

from subscription_service import grant_on_connection, validate


def now_utc():
    return datetime.now(timezone.utc).isoformat()


class BulkExtensionError(RuntimeError):
    pass


class PreviewChanged(BulkExtensionError):
    pass


class BulkValidityExtension:
    def __init__(self, connect, router, admin_id=0):
        self.connect = connect
        self.router = router
        self.admin_id = int(admin_id or 0)

    def initialize(self):
        conn = self.connect()
        try:
            conn.execute('''CREATE TABLE IF NOT EXISTS bulk_validity_jobs (
                job_id TEXT PRIMARY KEY,
                plan_amount INTEGER NOT NULL CHECK(plan_amount IN (150,300)),
                days INTEGER NOT NULL CHECK(days BETWEEN 1 AND 3650),
                status TEXT NOT NULL DEFAULT 'running',
                targets INTEGER NOT NULL,
                done_count INTEGER NOT NULL DEFAULT 0,
                skipped_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                completed_at TEXT,
                admin_id INTEGER NOT NULL,
                notified_at TEXT
            )''')
            conn.execute('''CREATE TABLE IF NOT EXISTS bulk_validity_items (
                job_id TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                original_subscription_id INTEGER NOT NULL,
                original_end_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                result_end_at TEXT,
                reason TEXT NOT NULL DEFAULT '',
                PRIMARY KEY(job_id,user_id)
            )''')
            conn.execute('''CREATE UNIQUE INDEX IF NOT EXISTS idx_bulk_validity_open_plan
                            ON bulk_validity_jobs(plan_amount) WHERE status='running' ''')
            conn.execute('''CREATE INDEX IF NOT EXISTS idx_bulk_validity_pending
                            ON bulk_validity_items(job_id,status,user_id)''')
            conn.execute('''CREATE INDEX IF NOT EXISTS idx_bulk_subs_active_plan
                            ON subscriptions(plan_amount,status,end_at,user_id)''')
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def _validate_plan_days(plan, days):
        return validate(int(plan), int(days))

    @staticmethod
    def _eligible_rows(conn, plan, timestamp):
        """Exactly one active subscription per user and paid tier.

        ₹300 takes precedence: a user with both active tier rows is extended
        only via the ₹300 plan, not twice via ₹150 and ₹300.
        """
        return conn.execute('''
            SELECT s.user_id,s.id,s.end_at
            FROM subscriptions AS s
            WHERE s.status='active' AND s.end_at>?
              AND CAST(s.plan_amount AS INTEGER)=?
              AND s.id=(
                SELECT t.id FROM subscriptions AS t
                WHERE t.user_id=s.user_id AND t.status='active'
                  AND CAST(t.plan_amount AS INTEGER)=? AND t.end_at>?
                ORDER BY t.end_at DESC,t.id DESC LIMIT 1
              )
              AND (?=300 OR NOT EXISTS(
                SELECT 1 FROM subscriptions AS higher
                WHERE higher.user_id=s.user_id AND higher.status='active'
                  AND CAST(higher.plan_amount AS INTEGER)=300 AND higher.end_at>?
              ))
            ORDER BY s.user_id
        ''', (timestamp, plan, plan, timestamp, plan, timestamp)).fetchall()

    @staticmethod
    def _digest(rows):
        return hashlib.sha256(json.dumps(
            [[int(uid), int(sid), str(end)] for uid, sid, end in rows],
            separators=(',', ':'), ensure_ascii=True,
        ).encode('utf-8')).hexdigest()

    def preview(self, plan, days):
        plan, days = self._validate_plan_days(plan, days)
        conn = self.connect()
        try:
            rows = self._eligible_rows(conn, plan, now_utc())
            busy = conn.execute("SELECT job_id FROM bulk_validity_jobs WHERE plan_amount=? AND status='running' LIMIT 1", (plan,)).fetchone()
            return {'plan':plan,'days':days,'count':len(rows),'digest':self._digest(rows),
                    'busy_job':str(busy[0]) if busy else None}
        finally:
            conn.close()

    def start(self, plan, days, expected_count, expected_digest):
        """Persist cohort only AFTER explicit Admin confirmation.

        Re-evaluate membership under SQLite write lock. Any change since the
        preview forces a fresh confirmation rather than silently widening scope.
        """
        plan, days = self._validate_plan_days(plan, days)
        job_id = uuid.uuid4().hex[:16]
        conn = self.connect()
        try:
            conn.execute('BEGIN IMMEDIATE')
            rows = self._eligible_rows(conn, plan, now_utc())
            if len(rows) != int(expected_count) or self._digest(rows) != expected_digest:
                raise PreviewChanged('Active members changed. Preview again to confirm the new target list.')
            if not rows:
                raise BulkExtensionError('No active members in this plan. Nothing was changed.')
            if conn.execute("SELECT 1 FROM bulk_validity_jobs WHERE plan_amount=? AND status='running' LIMIT 1", (plan,)).fetchone():
                raise BulkExtensionError('A bulk extension for this plan is already running.')
            now = now_utc()
            conn.execute('''INSERT INTO bulk_validity_jobs
                (job_id,plan_amount,days,status,targets,created_at,updated_at,admin_id)
                VALUES(?,?,?,'running',?,?,?,?)''',
                (job_id,plan,days,len(rows),now,now,self.admin_id))
            conn.executemany('''INSERT INTO bulk_validity_items
                (job_id,user_id,original_subscription_id,original_end_at)
                VALUES(?,?,?,?)''',
                [(job_id,int(uid),int(sid),str(end)) for uid,sid,end in rows])
            conn.commit()
            return job_id
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def has_running(self):
        conn=self.connect()
        try:
            return bool(conn.execute("SELECT 1 FROM bulk_validity_jobs WHERE status='running' LIMIT 1").fetchone())
        finally:
            conn.close()

    def list_jobs(self, limit=5):
        conn = self.connect()
        try:
            return conn.execute('''SELECT job_id,plan_amount,days,status,targets,
                done_count,skipped_count,created_at,completed_at,notified_at
                FROM bulk_validity_jobs ORDER BY created_at DESC LIMIT ?''', (int(limit),)).fetchall()
        finally:
            conn.close()

    @staticmethod
    def _is_eligible_now(conn, user_id, plan, timestamp):
        if int(plan) == 150 and conn.execute('''SELECT 1 FROM subscriptions
                WHERE user_id=? AND status='active' AND end_at>?
                  AND CAST(plan_amount AS INTEGER)=300 LIMIT 1''',
                (int(user_id),timestamp)).fetchone():
            return False
        return bool(conn.execute('''SELECT 1 FROM subscriptions
               WHERE user_id=? AND status='active' AND end_at>?
                 AND CAST(plan_amount AS INTEGER)=? LIMIT 1''',
                 (int(user_id),timestamp,int(plan))).fetchone())

    def process_batch(self, batch_size=12):
        """One bounded local transaction per user batch.

        Item 'done' and the grant commit in one local DB transaction.
        Local-first mode enqueues Turso delivery atomically; legacy mode confirms
        Turso first. The unique job source keeps replay idempotent.
        """
        batch_size = max(1,min(30,int(batch_size)))
        if not self.has_running(): return None
        getattr(self.router, 'sync_for_write', self.router.sync)()  # queue-aware, legacy router compatible
        conn = self.connect()
        try:
            conn.execute('BEGIN IMMEDIATE')
            job = conn.execute('''SELECT job_id,plan_amount,days,targets,done_count,skipped_count
                FROM bulk_validity_jobs WHERE status='running'
                ORDER BY created_at,job_id LIMIT 1''').fetchone()
            if not job:
                conn.rollback()
                return None
            jid,plan,days,total,done,skipped = job
            items=conn.execute('''SELECT user_id,original_end_at FROM bulk_validity_items
                WHERE job_id=? AND status='pending' ORDER BY user_id LIMIT ?''',
                (jid,batch_size)).fetchall()
            added=omitted=0
            for uid, original_end in items:
                timestamp=now_utc()
                # A previous Turso-confirmed write may outlive a restored
                # Railway snapshot of the job ledger. Never add the same
                # operation's days again: the source tag is a stable receipt.
                prior_job_grant=conn.execute('''SELECT end_at FROM subscriptions
                    WHERE user_id=? AND source=? ORDER BY id DESC LIMIT 1''',
                    (int(uid),f'admin_bulk_extend_{jid}')).fetchone()
                if prior_job_grant:
                    conn.execute('''UPDATE bulk_validity_items SET status='done',result_end_at=?,
                        reason='existing_cloud_grant_reconciled' WHERE job_id=? AND user_id=? AND status='pending' ''',
                        (str(prior_job_grant[0]),jid,int(uid)))
                    if not conn.execute('''SELECT 1 FROM validity_extension_history
                            WHERE user_id=? AND source=? LIMIT 1''',
                            (int(uid),f'admin_bulk_extend:{jid}')).fetchone():
                        conn.execute('''INSERT INTO validity_extension_history (
                                user_id,plan_amount,days_added,previous_expiry,resulting_expiry,
                                source,admin_id,created_at) VALUES(?,?,?,?,?,?,?,?)''',
                                (int(uid),plan,days,original_end,str(prior_job_grant[0]),
                                 f'admin_bulk_extend:{jid}',self.admin_id,timestamp))
                    added+=1
                    continue
                if not self._is_eligible_now(conn,uid,plan,timestamp):
                    conn.execute("UPDATE bulk_validity_items SET status='skipped',reason='not_current_active_plan' WHERE job_id=? AND user_id=? AND status='pending'",(jid,uid))
                    omitted+=1
                    continue
                latest=conn.execute('''SELECT end_at FROM subscriptions WHERE user_id=? AND status='active'
                        AND end_at>? AND CAST(plan_amount AS INTEGER)=?
                        ORDER BY end_at DESC,id DESC LIMIT 1''',
                        (uid,timestamp,plan)).fetchone()
                before=latest[0]
                new_end=grant_on_connection(conn,int(uid),int(plan),int(days),payment_id=None,
                     source=f'admin_bulk_extend_{jid}',admin_id=self.admin_id,
                     extend=True,replace_other=False)
                stamp=now_utc()
                conn.execute('''INSERT INTO validity_extension_history(
                        user_id,plan_amount,days_added,previous_expiry,resulting_expiry,
                        source,admin_id,created_at) VALUES(?,?,?,?,?,?,?,?)''',
                        (int(uid),plan,days,before,new_end.isoformat(),f'admin_bulk_extend:{jid}',self.admin_id,stamp))
                conn.execute('''UPDATE bulk_validity_items SET status='done',result_end_at=?,reason=''
                        WHERE job_id=? AND user_id=? AND status='pending' ''',
                        (new_end.isoformat(),jid,int(uid)))
                added+=1
            done += added
            skipped += omitted
            remaining = conn.execute("SELECT COUNT(*) FROM bulk_validity_items WHERE job_id=? AND status='pending'",(jid,)).fetchone()[0]
            finished=remaining == 0
            stamp=now_utc()
            conn.execute('''UPDATE bulk_validity_jobs SET done_count=?,skipped_count=?,
                status=?,updated_at=?,completed_at=? WHERE job_id=? AND status='running' ''',
                (done,skipped,'done' if finished else 'running',stamp,stamp if finished else None,jid))
            conn.commit()
            return {'job_id':jid,'plan':plan,'days':days,'targets':total,'done':done,
                    'skipped':skipped,'remaining':remaining,'finished':finished,'batch_added':added}
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def pending_notifications(self):
        conn=self.connect()
        try:
            return conn.execute("SELECT job_id,plan_amount,days,targets,done_count,skipped_count FROM bulk_validity_jobs WHERE status='done' AND notified_at IS NULL ORDER BY completed_at LIMIT 5").fetchall()
        finally:
            conn.close()

    def set_notified(self, job_id):
        conn=self.connect()
        try:
            conn.execute("UPDATE bulk_validity_jobs SET notified_at=? WHERE job_id=? AND status='done' AND notified_at IS NULL",(now_utc(),str(job_id)))
            conn.commit()
        finally:
            conn.close()
