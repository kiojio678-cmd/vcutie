"""Local-first business-row backup mirror for Turso (NOT an all-cloud primary).

Changes are recorded via SQLite triggers in the SAME LOCAL transaction as the
business write. Delivery is asynchronous, bounded and idempotent. Every mirrored
row lives in the Turso `_railway_local_row_mirror` table as JSON; the historical
Turso users/payments/demos tables are *not* used as writable primaries.

Why a separate table: legacy cloud tables may be stale, have divergent migrations
or incompatible constraints. Mutating those directly would risk corrupting the
paired local installation or undoing late payments during a remote read.
"""
from __future__ import annotations
import json
import hashlib
import logging
import re
import sqlite3
from datetime import datetime, timezone

LOG=logging.getLogger(__name__)
QUEUE='_railway_local_row_sync_pending'
META='_railway_local_row_sync_meta'
REMOTE='_railway_local_row_mirror'
TRIGGER_PREFIX='railway_row_mirror_'

# Explicit allowlist: no env/credentials, internal bookkeeping, session, or
# unbounded Telegram-message payloads are uploaded to this business mirror.
BUSINESS_TABLES=(
    'membership_preview_content',
    'users','payments','demos','subscriptions','user_member_index',
    'renewal_history','validity_adjustments','validity_extension_history',
    'money_transactions','money_cases','group_members',
    'lifetime_entitlements','lifetime_product_demos',
    'lifetime_permanent_members','lifetime_perm_scan',
    'backup_member_audit','backup_gate_new','backup_gate_legacy',
    'left_group_notice_preferences','left_group_notice_events','left_group_notice_delivery',
    'backup_gate_channel_members','admin_marathi_demos',
    'bulk_validity_jobs','bulk_validity_items',
    'blocked_users','customer_meta','manual_access_grants','special_group_manual_grants',
    'group_member_events','member_lifecycle','access_chats',
    'backup_join_admin_switch','lifetime_payments',
    'lifetime_purchase_intents','join_request_leads',
    'join_request_inbox','join_request_followup_events',
    'admin_logs','momson_bonus_grants',
)
_IDENT=re.compile(r'^[A-Za-z][A-Za-z0-9_]*$')


def identifier(s):
    if not _IDENT.fullmatch(s):
        raise ValueError('Unsafe SQLite identifier')
    return '"'+s+'"'


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def _key_expression(prefix, keys):
    return 'json_array('+','.join(f'{prefix}.{identifier(k)}' for k in keys)+')'


def _row_expression(prefix, cols):
    params=[]
    for column in cols:
        ref=f'{prefix}.{identifier(column)}'
        params.append("'"+column+"'")
        # JSON1 cannot encode binary directly. Preserve a recoverable hex form.
        params.append(f"CASE WHEN typeof({ref})='blob' THEN 'hex:'||hex({ref}) ELSE {ref} END")
    return 'json_object('+','.join(params)+')'


def _upsert_statement(table, ref, keys, cols, *, is_deleted):
    key=_key_expression(ref,keys)
    data='NULL' if is_deleted else _row_expression(ref,cols)
    now="strftime('%Y-%m-%dT%H:%M:%fZ','now')"
    return f'''INSERT INTO {QUEUE}(table_name,row_key,row_json,is_deleted,version,changed_at)
      VALUES('{table}',{key},{data},{int(is_deleted)},1,{now})
      ON CONFLICT(table_name,row_key) DO UPDATE SET
        row_json=excluded.row_json,is_deleted=excluded.is_deleted,
        version={QUEUE}.version+1,changed_at=excluded.changed_at'''


class LocalCloudRowMirror:
    def __init__(self, router):
        self.router=router
        self._initialized=False

    def initialize(self):
        """Idempotent source table discovery; call AFTER app schemas migrate too."""
        c=self.router._raw()
        try:
            c.execute('BEGIN IMMEDIATE')
            c.execute(f'''CREATE TABLE IF NOT EXISTS {QUEUE} (
                table_name TEXT NOT NULL, row_key TEXT NOT NULL,
                row_json TEXT, is_deleted INTEGER NOT NULL,
                version INTEGER NOT NULL, changed_at TEXT NOT NULL,
                PRIMARY KEY(table_name,row_key))''')
            c.execute(f'''CREATE TABLE IF NOT EXISTS {META} (
                table_name TEXT PRIMARY KEY, seeded_at TEXT NOT NULL, schema_hash TEXT NOT NULL DEFAULT '')''')
            tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            active=[]
            for table in BUSINESS_TABLES:
                if table not in tables:continue
                pragma=c.execute(f'PRAGMA table_info({identifier(table)})').fetchall()
                cols=[str(row[1]) for row in pragma if _IDENT.fullmatch(str(row[1]))]
                keys=[str(row[1]) for row in sorted(pragma,key=lambda row:row[5]) if row[5]>0]
                if not keys or len(cols)!=len(pragma):
                    LOG.info('Row mirror skips table without safe primary key: %s',table)
                    continue
                for op,ref,is_deleted in (('insert','NEW',False),('update','NEW',False),('delete','OLD',True)):
                    tname=TRIGGER_PREFIX+table+'_'+op
                    c.execute(f'DROP TRIGGER IF EXISTS {identifier(tname)}')
                    body=_upsert_statement(table,ref,keys,cols,is_deleted=is_deleted)
                    c.execute(f'CREATE TRIGGER {identifier(tname)} AFTER {op.upper()} ON {identifier(table)} BEGIN {body}; END')
                active.append(table)
                schema_hash=hashlib.sha256(json.dumps(
                    [[row[1],row[2],row[5]] for row in pragma],
                    separators=(',',':')).encode('utf-8')).hexdigest()
                seeded=c.execute(f'SELECT schema_hash FROM {META} WHERE table_name=?',
                                 (table,)).fetchone()
                if not seeded or seeded[0]!=schema_hash:
                    # On ADD COLUMN, queue a fresh version of every old row.
                    # A tombstone for a deleted source row remains untouched.
                    c.execute(f'''INSERT INTO {QUEUE}(table_name,row_key,row_json,is_deleted,version,changed_at)
                         SELECT ?,{_key_expression('t',keys)},{_row_expression('t',cols)},0,1,?
                         FROM {identifier(table)} AS t WHERE 1
                         ON CONFLICT(table_name,row_key) DO UPDATE SET
                           row_json=excluded.row_json,is_deleted=0,
                           version={QUEUE}.version+1,changed_at=excluded.changed_at''',
                              (table,utcnow()))
                    c.execute(f'''INSERT INTO {META}(table_name,seeded_at,schema_hash)
                        VALUES(?,?,?) ON CONFLICT(table_name) DO UPDATE SET
                        seeded_at=excluded.seeded_at,schema_hash=excluded.schema_hash''',
                              (table,utcnow(),schema_hash))
            c.commit()
            self._initialized=True
            LOG.info('Local-first Turso business-row mirror active: %d source tables',len(active))
            return active
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()

    def pending_count(self):
        if not self._initialized:return 0
        c=self.router._raw()
        try:return int(c.execute(f'SELECT COUNT(*) FROM {QUEUE}').fetchone()[0])
        finally:c.close()

    def sync_batch(self, limit=40):
        """No remote HTTP call inside the SQLite write lock.

        A concurrent update increases the queued row's version. The ACK only
        removes matching versions, so that newer update is never lost.
        """
        if not self._initialized:return 0
        limit=max(1,min(100,int(limit)))
        c=self.router._raw()
        try:
            rows=c.execute(f'''SELECT table_name,row_key,row_json,is_deleted,version,changed_at
                 FROM {QUEUE} ORDER BY changed_at,table_name,row_key LIMIT ?''',(limit,)).fetchall()
            owner=c.execute('SELECT installation_id FROM _railway_local_state WHERE singleton=1').fetchone()[0]
        finally:c.close()
        if not rows:return 0
        cloud=self.router.cloud
        commands=[(f'''CREATE TABLE IF NOT EXISTS {REMOTE} (
            installation_id TEXT NOT NULL,table_name TEXT NOT NULL,row_key TEXT NOT NULL,
            row_json TEXT,is_deleted INTEGER NOT NULL,changed_at TEXT NOT NULL,
            PRIMARY KEY(installation_id,table_name,row_key))''',())]
        for table,key,data,deleted,version,changed_at in rows:
            commands.append((f'''INSERT INTO {REMOTE}
                  (installation_id,table_name,row_key,row_json,is_deleted,changed_at)
                  VALUES(?,?,?,?,?,?) ON CONFLICT(installation_id,table_name,row_key)
                  DO UPDATE SET row_json=excluded.row_json,is_deleted=excluded.is_deleted,
                                changed_at=excluded.changed_at''',
               (owner,table,key,data,int(deleted),changed_at)))
        # The remote batch either commits all snapshots or none of them.
        cloud.atomic(commands)
        c=self.router._raw()
        try:
            c.execute('BEGIN IMMEDIATE')
            c.executemany(f'DELETE FROM {QUEUE} WHERE table_name=? AND row_key=? AND version=?',
                          [(table,key,version) for table,key,_,_,version,_ in rows])
            c.commit()
        finally:
            c.rollback();c.close()
        return len(rows)
