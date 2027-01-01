"""Read-only Telegram membership auditor for existing bot user IDs.

Sources: Railway local user and subscription IDs, plus delivered chat_member events.
Telegram's Bot API does not enumerate a channel's complete member list.
Audit checks never grant paid access, message users, remove anyone, or alter
subscriptions. Local records are included in normal Railway restore bundles.
An optional *separate, namespaced* Turso cache stores non-authoritative audit
observations without touching the paired subscriptions/validity tables.
"""
from __future__ import annotations

import asyncio
import csv
import gzip
import io
import json
import logging
import os
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

LOG = logging.getLogger(__name__)
UTC = timezone.utc
_MIRROR_TABLE = "_backup_membership_audit_v1"


def _utcnow():
    return datetime.now(UTC).isoformat()


def _truth(v):
    return str(v).strip().lower() in {"1", "yes", "true", "on"}


def _range_int(value, default, lower, upper):
    try:
        return min(upper, max(lower, int(value)))
    except (ValueError, TypeError):
        return default


def _status(member):
    raw = getattr(member, "status", "")
    status = str(getattr(raw, "value", raw)).lower()
    if status in {"member", "administrator", "creator", "owner"}:
        return "member"
    if status == "restricted":
        return "member" if bool(getattr(member, "is_member", False)) else "absent"
    if status in {"left", "kicked", "banned"}:
        return "absent"
    return "unknown"


@dataclass(frozen=True)
class AuditConfig:
    backup_id: int
    indian_id: int = 0
    enabled: bool = False
    tick_seconds: int = 180
    day_batch: int = 10
    night_batch: int = 35
    idle_seconds: int = 30
    night_start: int = 2
    night_end: int = 5
    day_min_age: int = 4 * 3600
    night_min_age: int = 8 * 3600
    mirror: bool = False
    mirror_batch: int = 50
    snapshot: bool = True
    retention: int = 14
    data_dir: str = "/data"

    @classmethod
    def from_env(cls, *, backup_id, data_dir):
        e = os.getenv
        return cls(
            backup_id=int(backup_id or 0),
            indian_id=int(e("INDIAN_MASALA_CHAT_ID", "0") or 0),
            enabled=_truth(e("BACKUP_AUDIT_ENABLED", "1")),
            tick_seconds=_range_int(e("BACKUP_AUDIT_INTERVAL_SECONDS", "180"), 180, 120, 1800),
            day_batch=_range_int(e("BACKUP_AUDIT_DAY_BATCH", "10"), 10, 1, 35),
            night_batch=_range_int(e("BACKUP_AUDIT_NIGHT_BATCH", "35"), 35, 1, 55),
            idle_seconds=_range_int(e("BACKUP_AUDIT_IDLE_SECONDS", "30"), 30, 0, 180),
            night_start=_range_int(e("BACKUP_AUDIT_NIGHT_START_HOUR", "2"), 2, 0, 23),
            night_end=_range_int(e("BACKUP_AUDIT_NIGHT_END_HOUR", "5"), 5, 0, 24),
            day_min_age=_range_int(e("BACKUP_AUDIT_DAY_RECHECK_HOURS", "4"), 4, 1, 168) * 3600,
            night_min_age=_range_int(e("BACKUP_AUDIT_NIGHT_RECHECK_HOURS", "8"), 8, 1, 168) * 3600,
            mirror=_truth(e("BACKUP_AUDIT_TURSO_MIRROR", "1")),
            mirror_batch=_range_int(e("BACKUP_AUDIT_TURSO_BATCH", "50"), 50, 1, 60),
            snapshot=_truth(e("BACKUP_AUDIT_NIGHT_BACKUP", "1")),
            retention=_range_int(e("BACKUP_AUDIT_KEEP_SNAPSHOTS", "14"), 14, 2, 60),
            data_dir=str(data_dir),
        )


class BackupMembershipAudit:
    """Local membership evidence and incremental auditing of known bot users."""

    def __init__(self, connect, cloud, config: AuditConfig):
        self.connect = connect
        self.cloud = cloud
        self.config = config
        self._tick_lock = asyncio.Lock()
        self._cloud_lock = asyncio.Lock()
        self._mirror_initialized = False
        self._mirror_disabled = False
        self._last_issue = ""
        self._scan_count = 0
        self._last_run_at = ""
        self._last_completed_at = ""
        self._has_gate_table = False
        self._has_legacy_table = False
        self._permission_cache = {}

    def targets(self):
        result = {}
        if self.config.backup_id < 0:
            result["backup"] = self.config.backup_id
        if self.config.indian_id < 0 and self.config.indian_id != self.config.backup_id:
            result["indian_masala"] = self.config.indian_id
        return result

    def initialize(self):
        conn = self.connect()
        try:
            conn.execute('''CREATE TABLE IF NOT EXISTS backup_member_audit (
                chat_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                member_state TEXT NOT NULL DEFAULT 'unknown',
                checked_at TEXT NOT NULL,
                check_source TEXT NOT NULL DEFAULT 'poll',
                cloud_synced_at TEXT,
                PRIMARY KEY (chat_id,user_id)
            )''')
            conn.execute('''CREATE INDEX IF NOT EXISTS ix_backup_member_audit_dirty
                ON backup_member_audit(cloud_synced_at,checked_at)''')
            conn.execute('''CREATE TABLE IF NOT EXISTS backup_member_audit_meta (
                key TEXT PRIMARY KEY, value TEXT NOT NULL)''')
            conn.commit()
            self._has_gate_table = bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='backup_gate_new'").fetchone())
            self._has_legacy_table = bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='backup_gate_legacy'").fetchone())
        finally:
            conn.close()

    def _known_sql(self):
        sql = """SELECT user_id FROM users WHERE user_id>0
                 UNION SELECT user_id FROM subscriptions WHERE user_id>0
                 UNION SELECT user_id FROM lifetime_entitlements WHERE user_id>0"""
        if self._has_gate_table:
            sql += " UNION SELECT user_id FROM backup_gate_new WHERE user_id>0"
        if self._has_legacy_table:
            sql += " UNION SELECT user_id FROM backup_gate_legacy WHERE user_id>0"
        return sql

    def _paid_sql(self):
        return '''EXISTS(SELECT 1 FROM subscriptions s WHERE s.user_id=x.user_id
                    AND s.status='active' AND s.end_at>?) OR
                  EXISTS(SELECT 1 FROM lifetime_entitlements l
                    WHERE l.user_id=x.user_id AND l.status='active')'''

    def _known_count(self, conn):
        return int(conn.execute(f'SELECT COUNT(*) FROM ({self._known_sql()})').fetchone()[0])

    def choose_batch(self, chat_id: int, *, count, min_age):
        """Least-recently-checked first, with bounded stale age. No full-table scan via API."""
        oldest = (datetime.now(UTC) - timedelta(seconds=int(min_age))).isoformat()
        conn = self.connect()
        try:
            ids = conn.execute(f'''
                SELECT x.user_id FROM ({self._known_sql()}) x
                LEFT JOIN backup_member_audit a ON a.chat_id=? AND a.user_id=x.user_id
                WHERE a.checked_at IS NULL OR a.checked_at <= ?
                ORDER BY CASE WHEN a.checked_at IS NULL THEN 0 ELSE 1 END,
                         a.checked_at ASC, x.user_id ASC LIMIT ?
            ''', (int(chat_id), oldest, int(count))).fetchall()
            return [int(row[0]) for row in ids]
        finally:
            conn.close()

    def record(self, chat_id, uid, state, *, source="poll", stamp=None):
        if int(uid) <= 0 or int(chat_id) >= 0:
            return
        state = str(state).lower()
        if state not in {"member", "absent", "unknown"}:
            state = "unknown"
        stamp = stamp or _utcnow()
        conn = self.connect()
        try:
            conn.execute('''INSERT INTO backup_member_audit
                (chat_id,user_id,member_state,checked_at,check_source,cloud_synced_at)
                VALUES (?,?,?,?,?,NULL)
                ON CONFLICT(chat_id,user_id) DO UPDATE SET
                    member_state=excluded.member_state,
                    checked_at=excluded.checked_at,
                    check_source=excluded.check_source,
                    cloud_synced_at=NULL
            ''', (int(chat_id), int(uid), state, stamp, source))
            conn.commit()
        finally:
            conn.close()

    def record_event(self, cm):
        """Observed join/leave, not invented enumeration. Never store invite URLs."""
        chat = getattr(cm, "chat", None)
        member = getattr(cm, "new_chat_member", None)
        uid = int(getattr(getattr(member, "user", None), "id", 0) or 0)
        chat_id = int(getattr(chat, "id", 0) or 0)
        if uid > 0 and chat_id in self.targets().values():
            state = _status(member)
            if state != "unknown":
                self.record(chat_id, uid, state, source="join_event")

    def _in_night(self, now=None):
        hour = (now or datetime.now(ZoneInfo('Asia/Kolkata'))).hour
        a, b = self.config.night_start, self.config.night_end
        return (a <= hour < b) if a < b else (hour >= a or hour < b)

    async def _channel_ready(self, bot, chat_id):
        """Never hammer a channel where this bot lacks administrator access."""
        bot_id = int(getattr(bot, 'id', 0) or 0)
        if not bot_id:
            return True  # Test doubles; live PTB bot always provides its own ID.
        cached=self._permission_cache.get(chat_id)
        now=time.monotonic()
        if cached and cached[0]>now:
            return cached[1]
        try:
            own_member=await bot.get_chat_member(chat_id=chat_id,user_id=bot_id)
            # Membership alone is not sufficient to inspect other users.
            raw=getattr(own_member,'status','')
            raw=str(getattr(raw,'value',raw)).lower()
            good = raw in {'administrator','creator','owner'}
        except Exception as exc:
            self._last_issue=f'channel {chat_id}: admin access unavailable ({type(exc).__name__})'
            good=False
        self._permission_cache[chat_id]=(now+(600 if good else 1800),good)
        if not good:
            self._last_issue=f'channel {chat_id}: bot must be an administrator to audit membership'
        return good

    async def check_once(self, bot, *, deep=None):
        if not self.config.enabled or not self.targets() or self._tick_lock.locked():
            return 0
        async with self._tick_lock:
            night = self._in_night() if deep is None else bool(deep)
            per_channel = self.config.night_batch if night else self.config.day_batch
            min_age = self.config.night_min_age if night else self.config.day_min_age
            checked = 0
            for label, chat_id in self.targets().items():
                if not await self._channel_ready(bot,chat_id):
                    continue
                for uid in self.choose_batch(chat_id, count=per_channel, min_age=min_age):
                    try:
                        member = await bot.get_chat_member(chat_id=chat_id, user_id=uid)
                        self.record(chat_id, uid, _status(member), source="night" if night else "poll")
                        checked += 1
                    except Exception as exc:
                        # RetryAfter is rate limiting, not evidence of 'not joined'.
                        if type(exc).__name__ == 'RetryAfter':
                            self._last_issue = f'{label}: Telegram rate limit; next cycle delayed'
                            delay = min(120, max(1, int(getattr(exc, 'retry_after', 30))))
                            await asyncio.sleep(delay)
                            self._last_run_at = _utcnow()
                            return checked
                        self.record(chat_id, uid, 'unknown', source='error')
                        self._last_issue = f'{label}: {type(exc).__name__}'
                        checked += 1
                    # Avoid high-volume Bot API calls competing with live customers.
                    await asyncio.sleep(0.12)
            self._scan_count += checked
            self._last_run_at = _utcnow()
            return checked

    def metrics(self):
        conn = self.connect()
        try:
            known = self._known_count(conn)
            now = _utcnow()
            answer = {"known": known, "paid": 0, "channels": {}, "last_run_at": self._last_run_at,
                      "checked_calls": self._scan_count, "issue": self._last_issue}
            answer["paid"] = int(conn.execute(f'''
                SELECT COUNT(*) FROM ({self._known_sql()}) x WHERE {self._paid_sql()}
            ''', (now,)).fetchone()[0])
            for name, chat_id in self.targets().items():
                rows = conn.execute(f'''
                    SELECT
                        COALESCE(SUM(CASE WHEN a.member_state='member' THEN 1 ELSE 0 END),0),
                        COALESCE(SUM(CASE WHEN a.member_state='absent' THEN 1 ELSE 0 END),0),
                        COALESCE(SUM(CASE WHEN a.member_state='unknown' THEN 1 ELSE 0 END),0),
                        COALESCE(SUM(CASE WHEN a.user_id IS NULL THEN 1 ELSE 0 END),0),
                        COALESCE(SUM(CASE WHEN ({self._paid_sql()}) AND a.member_state='member' THEN 1 ELSE 0 END),0),
                        COALESCE(SUM(CASE WHEN ({self._paid_sql()}) AND a.member_state='absent' THEN 1 ELSE 0 END),0),
                        COALESCE(SUM(CASE WHEN ({self._paid_sql()}) AND (a.user_id IS NULL OR a.member_state='unknown') THEN 1 ELSE 0 END),0)
                    FROM ({self._known_sql()}) x
                    LEFT JOIN backup_member_audit a ON a.chat_id=? AND a.user_id=x.user_id
                ''', (now, now, now, int(chat_id))).fetchone()
                answer['channels'][name] = dict(zip(('member','absent','unknown','unchecked',
                    'paid_member','paid_absent','paid_unknown'), map(int, rows)))
                # Includes member updates from channel users absent from this bot DB.
                # Telegram cannot enumerate historical subscribers by Bot API.
                answer['channels'][name]['observed_total'] = int(conn.execute('''SELECT COUNT(*) FROM backup_member_audit WHERE chat_id=? AND member_state='member' ''',(int(chat_id),)).fetchone()[0])
            return answer
        finally:
            conn.close()

    def paid_missing(self, limit=25):
        if self.config.backup_id >= 0:
            return []
        conn = self.connect()
        try:
            now = _utcnow()
            rows = conn.execute(f'''
                SELECT x.user_id, COALESCE(u.username,''),COALESCE(a.member_state,'unchecked')
                FROM ({self._known_sql()}) x
                LEFT JOIN users u ON u.user_id=x.user_id
                LEFT JOIN backup_member_audit a ON a.chat_id=? AND a.user_id=x.user_id
                WHERE ({self._paid_sql()}) AND (a.member_state IS NULL OR a.member_state!='member')
                ORDER BY CASE a.member_state WHEN 'absent' THEN 0 WHEN 'unknown' THEN 1 ELSE 2 END,
                         x.user_id LIMIT ?
            ''', (int(self.config.backup_id), now, int(limit))).fetchall()
            return [(int(r[0]), str(r[1]), str(r[2])) for r in rows]
        finally:
            conn.close()

    def csv_bytes(self):
        conn = self.connect()
        try:
            now = _utcnow()
            known = conn.execute(f'''
                SELECT x.user_id,COALESCE(u.username,''),
                CASE WHEN {self._paid_sql()} THEN 'paid' ELSE 'other' END AS plan
                FROM ({self._known_sql()}) x
                LEFT JOIN users u ON u.user_id=x.user_id
                ORDER BY x.user_id
            ''', (now,)).fetchall()
            memberships = {(int(r[0]),int(r[1])): (str(r[2]),str(r[3])) for r in conn.execute('''
                SELECT chat_id,user_id,member_state,checked_at FROM backup_member_audit''').fetchall()}
            output=io.StringIO(newline='')
            writer=csv.writer(output)
            cols=['user_id','username','active_paid','backup_member','backup_checked_utc',
                  'indian_member','indian_checked_utc']
            cols.append('data_source')
            writer.writerow(cols)
            known_ids = set()
            for uid, username, plan in known:
                uid=int(uid)
                known_ids.add(uid)
                bak = memberships.get((self.config.backup_id,uid),('unchecked',''))
                indian = memberships.get((self.config.indian_id,uid),('unchecked','')) if self.config.indian_id < 0 else ('not_configured','')
                writer.writerow([uid,username,plan,bak[0],bak[1],indian[0],indian[1],'bot_user'])
            # Also report new join events where the channel member never used
            # this bot. These are observations, NOT an enumerated member list.
            observed_ids = sorted({uid for _,uid in memberships} - known_ids)
            for uid in observed_ids:
                bak = memberships.get((self.config.backup_id,uid),('unchecked',''))
                indian = memberships.get((self.config.indian_id,uid),('unchecked','')) if self.config.indian_id < 0 else ('not_configured','')
                writer.writerow([uid,'','unknown',bak[0],bak[1],indian[0],indian[1],'join_event_only'])
            return ('\ufeff'+output.getvalue()).encode('utf-8')
        finally:
            conn.close()

    def _dirty_rows(self):
        conn = self.connect()
        try:
            return [tuple(r) for r in conn.execute('''
                SELECT chat_id,user_id,member_state,checked_at,check_source
                FROM backup_member_audit WHERE cloud_synced_at IS NULL
                ORDER BY checked_at ASC LIMIT ?''',(self.config.mirror_batch,)).fetchall()]
        finally:
            conn.close()

    def _mirror_commit(self, rows):
        if not rows:
            return 0
        # Only these dedicated audit tables are touched. No subscription / owner writes.
        if not self._mirror_initialized:
            self.cloud.query(f'''CREATE TABLE IF NOT EXISTS {_MIRROR_TABLE} (
                chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
                member_state TEXT NOT NULL, checked_at TEXT NOT NULL,
                check_source TEXT NOT NULL,
                PRIMARY KEY(chat_id,user_id))''')
            self._mirror_initialized = True
        statements=[(f'''INSERT INTO {_MIRROR_TABLE}
                (chat_id,user_id,member_state,checked_at,check_source) VALUES(?,?,?,?,?)
                ON CONFLICT(chat_id,user_id) DO UPDATE SET
                    member_state=excluded.member_state,checked_at=excluded.checked_at,
                    check_source=excluded.check_source
                WHERE excluded.checked_at >= {_MIRROR_TABLE}.checked_at''', row) for row in rows]
        self.cloud.atomic(statements)
        conn=self.connect()
        try:
            stamp = _utcnow()
            for chat_id, uid, state, checked, source in rows:
                conn.execute('''UPDATE backup_member_audit SET cloud_synced_at=?
                    WHERE chat_id=? AND user_id=? AND checked_at=? AND member_state=?''',
                    (stamp,int(chat_id),int(uid),checked,state))
            conn.commit()
        finally:
            conn.close()
        return len(rows)

    async def mirror_once(self):
        if not (self.config.enabled and self.config.mirror and self.cloud) or self._cloud_lock.locked():
            return 0
        async with self._cloud_lock:
            rows = self._dirty_rows()
            if not rows:
                return 0
            try:
                return await asyncio.to_thread(self._mirror_commit,rows)
            except Exception as exc:
                # Noncritical analytics must NEVER stop Turso validity or the bot.
                self._last_issue = f'Turso audit mirror: {type(exc).__name__}'
                LOG.warning('Turso non-authoritative membership mirror failed: %s',type(exc).__name__)
                return 0

    def make_night_snapshot(self):
        """Export current Turso entitlements & local observations to durable volume.

        NOT a complete Turso DB export. Existing full local bundle is separate.
        """
        if not self.cloud:
            raise RuntimeError('Turso unavailable')
        version, rows = self.cloud.snapshot()   # read-only consistent validity snapshot
        from turso_validity import COLUMNS
        folder=Path(self.config.data_dir).resolve() / 'database_backups'
        folder.mkdir(parents=True,exist_ok=True)
        stamp=datetime.now(ZoneInfo('Asia/Kolkata')).strftime('%Y-%m-%d_%H-%M-%S')
        path=folder / f'turso_validity_membership_{stamp}.json.gz'
        tmp=path.with_suffix(path.suffix+'.part')
        obj={
            'kind':'audit_and_turso_validity_snapshot',
            'note':'NOT a full Turso database backup. Railway local bundle required to restore full history.',
            'created_at_utc':_utcnow(),
            'validity_version':int(version),
            'subscription_columns':list(COLUMNS),
            'subscriptions': [list(row) for row in rows],
            'membership_csv_utf8':self.csv_bytes().decode('utf-8-sig'),
        }
        try:
            with gzip.open(tmp,'wt',encoding='utf-8') as f:
                json.dump(obj,f,ensure_ascii=False,default=str,separators=(',',':'))
            os.chmod(tmp,0o600)
            os.replace(tmp,path)
            old=sorted(folder.glob('turso_validity_membership_*.json.gz'),key=lambda x:x.stat().st_mtime,reverse=True)
            for obsolete in old[self.config.retention:]:
                obsolete.unlink()
            return path
        finally:
            if tmp.exists():
                tmp.unlink()

    async def night_archive_job(self, context, *, send_local_backup):
        if not (self.config.enabled and self.config.snapshot):
            return
        try:
            # Cloud snapshot is read-only: never import it over live paired Turso.
            path=await asyncio.to_thread(self.make_night_snapshot)
            if context.bot and path.exists():
                with path.open('rb') as stream:
                    await context.bot.send_document(chat_id=context.application.bot_data['audit_admin_id'],
                        document=stream, filename=path.name,
                        caption='📁 Membership + Turso validity snapshot (not full Turso export).')
        except Exception as exc:
            self._last_issue = f'Night archive: {type(exc).__name__}'
            LOG.exception('Membership audit/Turso validity nightly snapshot failed')
        try:
            await send_local_backup(context,'Night Backup Channel audit and full Railway local DB')
        except Exception:
            LOG.exception('Full local restore bundle after night audit failed')
