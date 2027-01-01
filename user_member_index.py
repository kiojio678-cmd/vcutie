"""Indexed one-row-per-user *reporting cache* for the Railway-local SQLite DB.

This is a DERIVED, non-authoritative read model. Original payments, demo history,
Telegram observations, and Turso subscriptions keep their existing schemas and
access logic. Lightweight SQLite triggers mark just the changed user ID dirty;
a bounded refresh job computes those rows. No Telegram API calls/cloud writes.
The index must NEVER be used to grant access or remove a member.
"""
from __future__ import annotations

import csv
import io
import logging
import re
from datetime import datetime, timezone

LOG = logging.getLogger(__name__)
UTC = timezone.utc

# One row per Telegram user ID. These columns may be selected directly with
# SELECT ... FROM user_member_index WHERE user_id=? (indexed PRIMARY KEY).
COLUMNS = (
    'user_id', 'username', 'first_name', 'last_name', 'language', 'can_receive',
    'source', 'last_seen', 'marathi_150_demo', 'marathi_demo_sessions',
    'bbc_demo', 'album_275_demo', 'regular_paid_plan', 'regular_paid_status',
    'regular_paid_until', 'bbc_lifetime_paid', 'album_lifetime_paid',
    'marathi_150_group', 'marathi_300_group', 'bbc_group', 'album_275_group',
    'bbc_permanent', 'album_permanent', 'backup_channel', 'indian_masala',
    'backup_checked_at', 'indian_checked_at', 'member_of', 'refreshed_at',
)

# Never push a materialized row over the authoritative subscription records.
# Trigger on changes to canonical tables, but no reverse writes from the index.
WATCH_TABLES = (
    'users', 'demos', 'admin_marathi_demos', 'subscriptions',
    'lifetime_entitlements', 'lifetime_product_demos',
    'lifetime_permanent_members', 'lifetime_perm_scan', 'group_members',
    'backup_member_audit', 'backup_gate_new', 'backup_gate_legacy',
    'backup_gate_channel_members',
)


# Old SQLite triggers with INSERT OR IGNORE inherit the outer UPSERT conflict
# policy, possibly aborting a user/payment update when a dirty ID already exists.
# The queue is derived/reporting-only; never delete any business/source rows.
_SAFE_DIRTY_TRIGGER = re.compile(
    r"on\s+conflict\s*\(\s*user_id\s*\)\s*do\s+nothing", re.IGNORECASE)


def unsafe_member_dirty_triggers(c):
    """Read-only list of legacy triggers that can abort parent UPSERT statements."""
    triggers = c.execute(
        "SELECT name,sql FROM sqlite_master WHERE type='trigger' "
        "AND lower(sql) LIKE '%user_member_dirty%'").fetchall()
    return [str(name) for name,sql in triggers
            if not _SAFE_DIRTY_TRIGGER.search(str(sql or ''))]


def repair_unsafe_member_dirty_triggers(c):
    """Remove unsafe derived-cache triggers, preserving users/payments/validity.

    DatabaseRouter calls this *before its first Turso sync*, so an older
    Railway volume cannot crash before the index reinitializes its safe
    triggers. Also works while derived index reporting is disabled.
    """
    unsafe = unsafe_member_dirty_triggers(c)
    if not unsafe:
        return []
    for name in unsafe:
        quoted = '"' + name.replace('"', '""') + '"'
        c.execute('DROP TRIGGER IF EXISTS ' + quoted)
    tables = {r[0] for r in c.execute(
        "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if {'user_member_dirty', 'user_member_index'} <= tables:
        c.execute("INSERT INTO user_member_dirty(user_id) "
                  "SELECT user_id FROM user_member_index WHERE user_id>0 "
                  "ON CONFLICT(user_id) DO NOTHING")
    LOG.warning('Derived index trigger repair: %d unsafe trigger(s) removed; '
                'source records unchanged: %s', len(unsafe), ', '.join(unsafe[:32]))
    return unsafe


def utcnow():
    return datetime.now(UTC).isoformat()


def _date(value):
    if not value:
        return None
    try:
        v = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return v.replace(tzinfo=UTC) if v.tzinfo is None else v.astimezone(UTC)
    except (TypeError, ValueError):
        return None


def _latest_demo(rows, *, utc_now):
    # Keep failed Telegram removals distinguishable from a completed trial.
    priority = {'not_used': 0, 'requested': 1, 'invited': 2, 'used': 3,
                'expired_pending_cleanup': 4, 'active': 5}
    states = ['not_used']
    for state, end_at in rows:
        s = str(state or '').lower()
        if s == 'active' and _date(end_at) and _date(end_at) <= utc_now:
            states.append('expired_pending_cleanup')
        elif s == 'requested':
            states.append('requested')
        elif s in {'active', 'invited', 'pending'}:
            states.append('invited' if s in {'invited', 'pending'} else 'active')
        elif s in {'completed', 'permanent', 'terminated'}:
            states.append('used')
    return max(states, key=lambda s: priority.get(s, 0))


class MemberIndex:
    """Fast local reporting index with transactional dirty tracking."""

    def __init__(self, connect, *, backup_id=0, indian_id=0,
                 bbc_id=0, album_id=0, day_group_id=0, paid_group_id=0):
        self.connect = connect
        self.chat_ids = {
            'backup': int(backup_id or 0),
            'indian': int(indian_id or 0),
            'bbc': int(bbc_id or 0),
            'album': int(album_id or 0),
            '150': int(day_group_id or 0),
            '300': int(paid_group_id or 0),
        }
        self.existing_tables = set()
        self._last_issue = ''
        self._demos_has_kind = False

    @staticmethod
    def _table_names(c):
        return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}

    def initialize(self):
        c = self.connect()
        try:
            c.execute('''CREATE TABLE IF NOT EXISTS user_member_index (
                user_id INTEGER PRIMARY KEY,
                username TEXT NOT NULL DEFAULT '',
                first_name TEXT NOT NULL DEFAULT '',
                last_name TEXT NOT NULL DEFAULT '',
                language TEXT NOT NULL DEFAULT '',
                can_receive INTEGER,
                source TEXT NOT NULL DEFAULT 'known_only',
                last_seen TEXT NOT NULL DEFAULT '',
                marathi_150_demo TEXT NOT NULL DEFAULT 'not_used',
                marathi_demo_sessions INTEGER NOT NULL DEFAULT 0,
                bbc_demo TEXT NOT NULL DEFAULT 'not_used',
                album_275_demo TEXT NOT NULL DEFAULT 'not_used',
                regular_paid_plan TEXT NOT NULL DEFAULT '',
                regular_paid_status TEXT NOT NULL DEFAULT 'none',
                regular_paid_until TEXT NOT NULL DEFAULT '',
                bbc_lifetime_paid INTEGER NOT NULL DEFAULT 0,
                album_lifetime_paid INTEGER NOT NULL DEFAULT 0,
                marathi_150_group TEXT NOT NULL DEFAULT 'unchecked',
                marathi_300_group TEXT NOT NULL DEFAULT 'unchecked',
                bbc_group TEXT NOT NULL DEFAULT 'unchecked',
                album_275_group TEXT NOT NULL DEFAULT 'unchecked',
                bbc_permanent INTEGER NOT NULL DEFAULT 0,
                album_permanent INTEGER NOT NULL DEFAULT 0,
                backup_channel TEXT NOT NULL DEFAULT 'unchecked',
                indian_masala TEXT NOT NULL DEFAULT 'unchecked',
                backup_checked_at TEXT NOT NULL DEFAULT '',
                indian_checked_at TEXT NOT NULL DEFAULT '',
                member_of TEXT NOT NULL DEFAULT '',
                refreshed_at TEXT NOT NULL DEFAULT ''
            )''')
            c.execute('''CREATE TABLE IF NOT EXISTS user_member_index_meta (
                key TEXT PRIMARY KEY,value TEXT NOT NULL)''')
            c.execute('''CREATE TABLE IF NOT EXISTS user_member_dirty (
                user_id INTEGER PRIMARY KEY CHECK(user_id>0)
            )''')
            repair_unsafe_member_dirty_triggers(c)  # local-tool/migration fallback
            c.execute('CREATE INDEX IF NOT EXISTS ix_user_member_index_backup ON user_member_index(backup_channel,user_id)')
            c.execute('CREATE INDEX IF NOT EXISTS ix_user_member_index_plan ON user_member_index(regular_paid_status,regular_paid_plan,user_id)')
            tables = self._table_names(c)
            self.existing_tables = tables
            self._demos_has_kind = ('demos' in tables and
                    'demo_kind' in {r[1] for r in c.execute('PRAGMA table_info(demos)').fetchall()})
            if 'demos' in tables:
                c.execute('CREATE INDEX IF NOT EXISTS ix_member_src_demos_user ON demos(user_id,joined_at)')
            if 'subscriptions' in tables:
                c.execute('CREATE INDEX IF NOT EXISTS ix_member_src_sub_user_status ON subscriptions(user_id,status,end_at)')
            if 'group_members' in tables:
                c.execute('CREATE INDEX IF NOT EXISTS ix_member_src_group_user_plan ON group_members(user_id,plan_key,status)')
            if 'lifetime_perm_scan' in tables:
                c.execute('CREATE INDEX IF NOT EXISTS ix_member_src_life_scan_user ON lifetime_perm_scan(user_id,chat_id)')
            if 'backup_member_audit' in tables:
                c.execute('CREATE INDEX IF NOT EXISTS ix_member_src_audit_user ON backup_member_audit(user_id,chat_id)')
            for table in WATCH_TABLES:
                if table not in tables:
                    continue
                cols = {r[1] for r in c.execute(f'PRAGMA table_info({table})').fetchall()}
                if 'user_id' not in cols:
                    continue
                # New or changed user IDs are queued, not immediately projected.
                # This adds <= two indexed inserts per source write.
                for action, ref in (('insert', 'NEW'), ('update', 'NEW'), ('delete', 'OLD')):
                    # Replace triggers from older ZIPs; SQLite propagates the
                    # outer statement's conflict policy into OR IGNORE triggers,
                    # causing IntegrityError on repeated updates for one user.
                    c.execute(f'DROP TRIGGER IF EXISTS member_index_{table}_{action}')
                    c.execute(f'''CREATE TRIGGER member_index_{table}_{action}
                        AFTER {action.upper()} ON {table} BEGIN
                        INSERT INTO user_member_dirty(user_id)
                            SELECT {ref}.user_id WHERE {ref}.user_id>0
                            ON CONFLICT(user_id) DO NOTHING;
                        END''')
                # A rare re-assignment must mark both IDs, not just the new one.
                if 'user_id' in cols:
                    c.execute(f'DROP TRIGGER IF EXISTS member_index_{table}_change_user')
                    c.execute(f'''CREATE TRIGGER member_index_{table}_change_user
                        AFTER UPDATE OF user_id ON {table}
                        WHEN OLD.user_id != NEW.user_id BEGIN
                        INSERT INTO user_member_dirty(user_id)
                            SELECT OLD.user_id WHERE OLD.user_id>0
                            ON CONFLICT(user_id) DO NOTHING;
                        END''')
                # Initial snapshot includes users who only appear in membership logs.
                c.execute(f'''INSERT OR IGNORE INTO user_member_dirty(user_id)
                    SELECT DISTINCT user_id FROM {table} WHERE user_id>0
                      AND user_id NOT IN (SELECT user_id FROM user_member_index)''')
            # Schema/config changes invalidate derived rows, never source records.
            sig = 'v2:' + ','.join(f'{k}={v}' for k,v in sorted(self.chat_ids.items()))
            prev = c.execute("SELECT value FROM user_member_index_meta WHERE key='config'").fetchone()
            if not prev or prev[0] != sig:
                for table in WATCH_TABLES:
                    if table in tables and 'user_id' in {r[1] for r in c.execute(f'PRAGMA table_info({table})')}:
                        c.execute(f'''INSERT OR IGNORE INTO user_member_dirty(user_id)
                            SELECT DISTINCT user_id FROM {table} WHERE user_id>0''')
                c.execute("INSERT INTO user_member_index_meta(key,value) VALUES('config',?)"
                          " ON CONFLICT(key) DO UPDATE SET value=excluded.value",(sig,))
            c.commit()
        finally:
            c.close()

    def mark_all_dirty(self):
        c = self.connect()
        try:
            tables = self._table_names(c)
            n = 0
            for table in WATCH_TABLES:
                if table in tables and 'user_id' in {r[1] for r in c.execute(f'PRAGMA table_info({table})').fetchall()}:
                    c.execute(f'''INSERT OR IGNORE INTO user_member_dirty(user_id)
                        SELECT DISTINCT user_id FROM {table} WHERE user_id>0''')
            c.commit()
            n = int(c.execute('SELECT COUNT(*) FROM user_member_dirty').fetchone()[0])
            return n
        finally:
            c.close()

    def _one(self, c, sql, params):
        return c.execute(sql, tuple(params)).fetchone()

    def _all(self, c, sql, params):
        return c.execute(sql, tuple(params)).fetchall()

    def _render(self, c, uid, stamp):
        """Project one ID from local source tables; never write source tables."""
        tables = self.existing_tables
        now = _date(stamp)
        values = dict.fromkeys(COLUMNS, '')
        values.update(user_id=uid, username='', first_name='', last_name='', language='',
                      can_receive=None, source='known_only', last_seen='',
                      marathi_150_demo='not_used', marathi_demo_sessions=0,
                      bbc_demo='not_used', album_275_demo='not_used',
                      regular_paid_status='none', bbc_lifetime_paid=0,
                      album_lifetime_paid=0, marathi_150_group='unchecked',
                      marathi_300_group='unchecked', bbc_group='unchecked',
                      album_275_group='unchecked', bbc_permanent=0,
                      album_permanent=0, backup_channel='unchecked',
                      indian_masala='unchecked', member_of='', refreshed_at=stamp)
        if 'users' in tables:
            r = self._one(c, '''SELECT username,first_name,last_name,language,can_receive,last_seen,
                               demo_count,demo_requested FROM users WHERE user_id=?''', (uid,))
            if r:
                values.update(username=r[0] or '', first_name=r[1] or '', last_name=r[2] or '',
                              language=r[3] or '', can_receive=r[4], last_seen=r[5] or '',
                              source='bot_user')
                if int(r[6] or 0):
                    values['marathi_150_demo'] = 'used'
                elif int(r[7] or 0):
                    values['marathi_150_demo'] = 'requested'
        demo_states = []
        if 'demos' in tables:
            kind = "AND COALESCE(demo_kind,'main')='main'" if self._demos_has_kind else ''
            rows = self._all(c, f'''SELECT joined_at,remove_at,removed FROM demos
                   WHERE user_id=? {kind} ORDER BY id DESC''', (uid,))
            values['marathi_demo_sessions'] = sum(bool(r[0]) for r in rows)
            for joined, remove_at, removed in rows:
                if joined:
                    if removed:
                        demo_states.append(('used',None))
                    else:
                        demo_states.append(('active' if _date(remove_at) and _date(remove_at)>now
                                            else 'used', None))
                else:
                    demo_states.append(('invited',None))
        if 'admin_marathi_demos' in tables:
            admin_demos = self._all(c, '''SELECT status,remove_at,joined_at FROM admin_marathi_demos
                                             WHERE user_id=?''',(uid,))
            for state, remove_at, joined in admin_demos:
                if state in {'pending'}:
                    demo_states.append(('invited',None))
                elif state == 'active':
                    demo_states.append(('active',remove_at))
                elif joined:
                    demo_states.append(('used',None))
            values['marathi_demo_sessions'] += sum(bool(row[2]) for row in admin_demos)
        if values['marathi_150_demo'] in {'used','requested'}:
            demo_states.append((values['marathi_150_demo'], None))
        if demo_states:
            values['marathi_150_demo'] = _latest_demo(demo_states,utc_now=now)
        if 'lifetime_product_demos' in tables:
            for product, field in (('bbc','bbc_demo'),('album','album_275_demo')):
                cid = self.chat_ids[product]
                if cid < 0:
                    r = self._one(c, 'SELECT state,ends_at FROM lifetime_product_demos WHERE chat_id=? AND user_id=?', (cid,uid))
                    if r:
                        values[field] = _latest_demo([r], utc_now=now)
        if 'subscriptions' in tables:
            rows = self._all(c, '''SELECT plan_amount,end_at,status FROM subscriptions
                      WHERE user_id=? ORDER BY end_at DESC''', (uid,))
            active = [(r[0],r[1]) for r in rows if str(r[2])=='active' and
                      _date(r[1]) and _date(r[1])>now]
            if active:
                plans = sorted({str(int(float(x))) for x,_ in active if x is not None},key=int)
                values['regular_paid_plan'] = ','.join(plans)
                values['regular_paid_status'] = 'active'
                values['regular_paid_until'] = max((end for _,end in active),key=lambda x:_date(x))
            elif rows:
                values['regular_paid_status'] = 'inactive'
                values['regular_paid_until'] = max((r[1] for r in rows if _date(r[1])),default='',key=lambda x:_date(x))
        if 'lifetime_entitlements' in tables:
            r = self._all(c, '''SELECT product_code,status FROM lifetime_entitlements WHERE user_id=?''',(uid,))
            bought = {str(code) for code,status in r if str(status)=='active'}
            values['bbc_lifetime_paid'] = int('bbc' in bought)
            values['album_lifetime_paid'] = int('album' in bought)
        if 'group_members' in tables:
            for plan,field in (('150','marathi_150_group'),('300','marathi_300_group')):
                rows = self._all(c, '''SELECT status FROM group_members
                                        WHERE user_id=? AND plan_key=?''',(uid,plan))
                states = {str(r[0]).lower() for r in rows}
                # Recorded state is not live proof; do not label it 'member'.
                if 'active' in states:
                    values[field] = 'recorded_active'
                elif states:
                    values[field] = 'recorded_left'
        if 'lifetime_permanent_members' in tables:
            for key,field in (('bbc','bbc_permanent'),('album','album_permanent')):
                cid = self.chat_ids[key]
                if cid < 0:
                    values[field] = int(bool(self._one(c, '''SELECT 1 FROM lifetime_permanent_members
                            WHERE chat_id=? AND user_id=?''',(cid,uid))))
        if 'lifetime_perm_scan' in tables:
            for key,field in (('bbc','bbc_group'),('album','album_275_group')):
                cid=self.chat_ids[key]
                if cid<0:
                    row=self._one(c, '''SELECT state FROM lifetime_perm_scan
                          WHERE chat_id=? AND user_id=?''',(cid,uid))
                    if row and str(row[0]) in {'member','absent','unknown'}:
                        values[field]=str(row[0])
        if 'backup_gate_new' in tables:
            row=self._one(c, "SELECT state FROM backup_gate_new WHERE user_id=?",(uid,))
            if row and str(row[0])=='verified':
                values['backup_channel']='verified_at_signup'
        if 'backup_gate_channel_members' in tables:
            row=self._one(c, "SELECT present FROM backup_gate_channel_members WHERE user_id=?",(uid,))
            if row:
                values['backup_channel']='observed_join' if row[0] else 'observed_left'
        if 'backup_member_audit' in tables:
            for key,field,datefield in (('backup','backup_channel','backup_checked_at'),
                                        ('indian','indian_masala','indian_checked_at')):
                cid = self.chat_ids[key]
                if cid<0:
                    row=self._one(c, '''SELECT member_state,checked_at FROM backup_member_audit
                                           WHERE chat_id=? AND user_id=?''',(cid,uid))
                    if row:
                        values[field] = str(row[0]) if str(row[0]) in {'member','absent','unknown'} else 'unknown'
                        values[datefield] = str(row[1] or '')
        if self.chat_ids['indian'] >= 0:
            values['indian_masala']='not_configured'
        labels=[]
        if values['marathi_150_group']=='recorded_active': labels.append('Marathi_150_recorded')
        if values['marathi_300_group']=='recorded_active': labels.append('Marathi_300_recorded')
        if values['bbc_group']=='member': labels.append('BBC_verified')
        if values['album_275_group']=='member': labels.append('Album_275_verified')
        if values['backup_channel']=='member': labels.append('Backup_verified')
        if values['indian_masala']=='member': labels.append('Indian_Masala_verified')
        values['member_of'] = ','.join(labels)
        return values

    def refresh_dirty(self, *, limit=50):
        """Bounded read-model updates. A transaction prevents lost dirty events."""
        limit = max(1,min(500,int(limit)))
        c = self.connect()
        try:
            c.execute('BEGIN IMMEDIATE')
            rows = c.execute('SELECT user_id FROM user_member_dirty ORDER BY user_id LIMIT ?', (limit,)).fetchall()
            if not rows:
                c.commit()
                return 0
            sql = (f"INSERT INTO user_member_index ({','.join(COLUMNS)})"
                   f" VALUES ({','.join('?' for _ in COLUMNS)})"
                   " ON CONFLICT(user_id) DO UPDATE SET " + ",".join(
                       f'{column}=excluded.{column}' for column in COLUMNS if column!='user_id'))
            stamp=utcnow()
            for row in rows:
                uid = int(row[0])
                v=self._render(c,uid,stamp)
                c.execute(sql,tuple(v[k] for k in COLUMNS))
                c.execute('DELETE FROM user_member_dirty WHERE user_id=?',(uid,))
            c.commit()
            return len(rows)
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()

    def refresh_all_pending(self, *, batch=100, max_rows=200000):
        total=0
        while total<max_rows:
            n=self.refresh_dirty(limit=min(batch,max_rows-total))
            if not n:break
            total+=n
        return total

    def refresh_user(self, uid):
        uid=int(uid)
        if uid <= 0:
            return None
        c=self.connect()
        try:
            known = any(self._one(c,f'SELECT 1 FROM {t} WHERE user_id=? LIMIT 1',(uid,))
                        for t in WATCH_TABLES if t in self.existing_tables)
            if not known:
                return None
            c.execute('INSERT OR IGNORE INTO user_member_dirty VALUES(?)',(uid,))
            c.commit()
        finally:
            c.close()
        # Repair this ID first even if many others are waiting for initial scan.
        c=self.connect()
        try:
            c.execute('BEGIN IMMEDIATE')
            stamp=utcnow()
            v=self._render(c,uid,stamp)
            sql=(f"INSERT INTO user_member_index ({','.join(COLUMNS)}) VALUES ({','.join('?' for _ in COLUMNS)})"
                 " ON CONFLICT(user_id) DO UPDATE SET " + ",".join(
                     f'{k}=excluded.{k}' for k in COLUMNS if k!='user_id'))
            c.execute(sql,tuple(v[k] for k in COLUMNS))
            c.execute('DELETE FROM user_member_dirty WHERE user_id=?',(uid,))
            c.commit()
            return v
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()

    def stats(self):
        c=self.connect()
        try:
            return {
                'rows':int(c.execute('SELECT COUNT(*) FROM user_member_index').fetchone()[0]),
                'pending':int(c.execute('SELECT COUNT(*) FROM user_member_dirty').fetchone()[0]),
                'active_paid':int(c.execute("SELECT COUNT(*) FROM user_member_index WHERE regular_paid_status='active'").fetchone()[0]),
                'backup_member':int(c.execute("SELECT COUNT(*) FROM user_member_index WHERE backup_channel='member'").fetchone()[0]),
            }
        finally:
            c.close()

    def stale_expiring(self):
        """Invalidate active plans whose UTC expiry passed without another write."""
        c=self.connect()
        try:
            now = datetime.now(UTC)
            rows=c.execute('''SELECT user_id,regular_paid_until FROM user_member_index
                           WHERE regular_paid_status='active' AND regular_paid_until<>'' ''').fetchall()
            expired={int(uid) for uid,end in rows if _date(end) and _date(end)<=now}
            if 'lifetime_product_demos' in self.existing_tables:
                # Timer passing is not a database write: refresh reporting state
                # from 'active' to 'expired_pending_cleanup' even if cleanup waits.
                for uid,product,ends in c.execute('''SELECT d.user_id,d.chat_id,d.ends_at
                        FROM lifetime_product_demos d
                        JOIN user_member_index i ON i.user_id=d.user_id
                        WHERE d.state='active' AND (i.bbc_demo='active' OR i.album_275_demo='active')''').fetchall():
                    if _date(ends) and _date(ends)<=now:
                        expired.add(int(uid))
            if 'demos' in self.existing_tables:
                for uid,ends in c.execute('''SELECT d.user_id,d.remove_at
                        FROM demos d JOIN user_member_index i ON i.user_id=d.user_id
                        WHERE d.joined_at IS NOT NULL AND d.removed=0
                        AND i.marathi_150_demo='active' ''').fetchall():
                    if _date(ends) and _date(ends)<=now:
                        expired.add(int(uid))
            if expired:
                c.executemany('INSERT OR IGNORE INTO user_member_dirty(user_id) VALUES(?)',
                              [(uid,) for uid in sorted(expired)])
                c.commit()
            return len(expired)
        finally:
            c.close()

    def csv_bytes(self, *, refresh=True):
        if refresh:
            self.stale_expiring()
            self.refresh_all_pending()
        c=self.connect()
        try:
            rows = c.execute(f"SELECT {','.join(COLUMNS)} FROM user_member_index ORDER BY user_id").fetchall()
            buf=io.StringIO(newline='')
            wr=csv.writer(buf)
            wr.writerow(COLUMNS)
            # Telegram display names are untrusted spreadsheet input. Prevent
            # formula evaluation when an admin opens the CSV in Excel/Sheets.
            for row in rows:
                wr.writerow([("'" + v if isinstance(v,str) and
                              (v.lstrip(' \t\r\n').startswith(('=','+','-','@')) or v.startswith(('\t','\r','\n'))) else v)
                             for v in row])
            return ('\ufeff'+buf.getvalue()).encode('utf-8')
        finally:
            c.close()
