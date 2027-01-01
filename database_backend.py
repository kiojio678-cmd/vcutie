"""Railway-local SQLite with durable optional local-first Turso validity outbox.

* All ordinary writes are local. With LOCAL_FIRST_VALIDITY_ENABLED=1, paid
  validity also commits locally first, with its outbox in the SAME transaction.
* A bounded background job pushes paid validity to Turso, in durable order.
* A cloud acknowledgement and local outbox deletion can be retried exactly once
  through the operation receipt, even across process crashes and lost ACKs.
* Legacy cloud-first mode remains supported for existing tests/migration.
* Use ONE writable Railway volume, ONE bot instance and the SAME local DB for web.
"""
from __future__ import annotations
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import importlib
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import threading
import time
import uuid

from db_cursor import ResultCursor
from turso_validity import (
    COLUMNS, COL_SQL, META, OPS, OWNER, DatabaseConfigurationError,
    TursoValidity, ValidityUnavailable, ValidityConflict, CloudStatementError,
    encode, decode,
)

LOG = logging.getLogger(__name__)
STATE = '_railway_local_state'
DONE = '_railway_local_commits'
OUTBOX = '_railway_local_validity_outbox'

class ValidityPending(sqlite3.OperationalError):
    """A durable entitlement operation needs reconciliation; never re-approve blindly."""


def flag(value):
    return str(value).strip().lower() in ('1', 'true', 'yes', 'on')


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def source_hash(url):
    return hashlib.sha256(url.encode()).hexdigest()


def sql_head(sql):
    text = sql.lstrip()
    while text:
        if text.startswith('--'): text = text.partition('\n')[2].lstrip()
        elif text.startswith('/*') and '*/' in text: text = text.partition('*/')[2].lstrip()
        else: break
    return text


@dataclass(frozen=True)
class DatabaseConfig:
    backend: str
    local_file: Path
    legacy_file: Path
    url: str = ''
    token: str = ''
    sync_interval: int = 30
    max_replica_age: int = 120
    allow_empty: bool = False
    local_first: bool = False
    push_batch: int = 25
    cloud_row_mirror: bool = False

    @classmethod
    def from_env(cls, data_dir):
        # Admin web and bot resolve storage identically, not web's /app folder.
        root = Path(os.getenv('BOT_DATA_DIR') or os.getenv('RAILWAY_VOLUME_MOUNT_PATH') or data_dir).resolve()
        backend = os.getenv('DATABASE_BACKEND', 'turso').strip().lower()
        if backend not in ('turso', 'railway_local'):
            raise DatabaseConfigurationError('Use DATABASE_BACKEND=turso. This build has no offline-authority fallback.')
        url = os.getenv('TURSO_DATABASE_URL', os.getenv('LIBSQL_URL', '')).strip()
        token = os.getenv('TURSO_AUTH_TOKEN', os.getenv('LIBSQL_AUTH_TOKEN', '')).strip()
        if not url or not token:
            raise DatabaseConfigurationError('TURSO_DATABASE_URL and TURSO_AUTH_TOKEN are required.')
        if token.startswith(('Bearer ', '"', "'")) or '\n' in token or '\r' in token:
            raise DatabaseConfigurationError('Paste the raw read/write database token, without Bearer or surrounding quotes.')
        local = Path(os.getenv('RAILWAY_LOCAL_DB', str(root / 'railway_local.db'))).resolve()
        old_replica = Path(os.getenv('TURSO_REPLICA_PATH', str(root / 'users_turso_replica.db'))).resolve()
        if local in (old_replica, root / 'users.db'):
            raise DatabaseConfigurationError('Use a NEW RAILWAY_LOCAL_DB; never write over users.db or an embedded replica.')
        interval = int(os.getenv('TURSO_SYNC_INTERVAL', '30'))
        age = int(os.getenv('TURSO_MAX_REPLICA_AGE', '120'))
        if interval < 5 or age < interval:
            raise DatabaseConfigurationError('Sync interval must be >=5; max age must be >= interval.')
        if os.getenv('RAILWAY_ENVIRONMENT_ID') and flag(os.getenv('REQUIRE_PERSISTENT_VOLUME', '1')):
            mount = os.getenv('RAILWAY_VOLUME_MOUNT_PATH', '')
            if not mount or not local.is_relative_to(Path(mount).resolve()):
                raise DatabaseConfigurationError('Attach a Railway volume and place RAILWAY_LOCAL_DB inside it. Local payment/demo data must be persistent.')
        push_batch = int(os.getenv('LOCAL_FIRST_TURSO_BATCH', '25'))
        if not 1 <= push_batch <= 100:
            raise DatabaseConfigurationError('LOCAL_FIRST_TURSO_BATCH must be 1..100.')
        return cls('turso', local, root / 'users.db', url, token, interval, age,
                   flag(os.getenv('TURSO_ALLOW_EMPTY_DATABASE', '0')),
                   flag(os.getenv('LOCAL_FIRST_VALIDITY_ENABLED', '1')), push_batch,
                   flag(os.getenv('LOCAL_FIRST_ROW_MIRROR_ENABLED', '1')))


@contextmanager
def file_lock(path):
    """Cross-process startup lock. Railway is Linux; Windows is supported for dev."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as handle:
        if os.name == 'nt':
            import msvcrt
            if handle.tell() == 0: handle.write(b'0'); handle.flush()
            handle.seek(0); msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == 'nt':
                handle.seek(0); msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


class DatabaseRouter:
    def __init__(self, config, *, cloud=None, seed_exporter=None):
        self.config = config
        self.cloud = cloud or TursoValidity(config.url, config.token)
        self.seed_exporter = seed_exporter
        self._started = False
        self._start_lock = threading.RLock()
        self._sync_lock = threading.RLock()
        self._last_error = None
        self.row_mirror = None
        self.journal_file = config.local_file.with_name(config.local_file.name + '.validity-journal.db')
        self.identity_file = config.local_file.with_name(config.local_file.name + '.identity.json')

    @property
    def is_turso(self):
        # Compatibility with the bot's strict-startup and restore protection.
        return True

    def _raw(self, timeout=15.0):
        # Allow short concurrent writes (web, bot updates, reminders) to finish.
        # Background cloud-sync reads may still request their explicit 1s timeout.
        conn = sqlite3.connect(str(self.config.local_file), timeout=timeout,
                               isolation_level=None, cached_statements=0)
        conn.execute('PRAGMA synchronous=FULL')
        return conn

    def _journal(self):
        conn = sqlite3.connect(str(self.journal_file), timeout=5, isolation_level=None)
        conn.execute('PRAGMA synchronous=FULL')
        conn.execute('CREATE TABLE IF NOT EXISTS pending(singleton INTEGER PRIMARY KEY CHECK(singleton=1), body TEXT NOT NULL)')
        conn.execute('CREATE TABLE IF NOT EXISTS failures(op_id TEXT PRIMARY KEY, message TEXT NOT NULL, created_at TEXT NOT NULL)')
        try: os.chmod(self.journal_file, 0o600)
        except OSError: pass
        return conn

    def _pending(self):
        conn = self._journal()
        try:
            row = conn.execute('SELECT body FROM pending WHERE singleton=1').fetchone()
            return json.loads(row[0]) if row else None
        finally: conn.close()

    def _save_intent(self, intent):
        conn = self._journal()
        try:
            conn.execute('INSERT INTO pending(singleton,body) VALUES(1,?)',
                         (json.dumps(intent, separators=(',', ':'), allow_nan=False),))
        finally: conn.close()

    def _clear_intent(self, intent, failure=None):
        conn = self._journal()
        try:
            conn.execute('BEGIN IMMEDIATE')
            if failure:
                conn.execute('INSERT OR REPLACE INTO failures VALUES(?,?,?)',
                             (intent['op_id'], str(failure)[:400], utcnow()))
            conn.execute('DELETE FROM pending WHERE singleton=1')
            conn.commit()
        finally: conn.close()

    def _write_identity(self, installation_id, phase):
        data = {'installation_id': installation_id,
                'source_sha256': source_hash(self.config.url), 'phase': phase}
        tmp = self.identity_file.with_suffix('.tmp')
        with tmp.open('w') as out:
            json.dump(data, out); out.flush(); os.fsync(out.fileno())
        os.replace(tmp, self.identity_file)

    def _export_seed(self, destination):
        if self.seed_exporter:
            return self.seed_exporter(destination)
        # The native SDK is used ONLY for initial full-data import. Its replica
        # is never the active writable local database and is never kept syncing.
        driver = importlib.import_module('libsql')
        seed = destination.with_name(destination.name + '.download')
        for p in seed.parent.glob(seed.name + '*'):
            if p.is_file(): p.unlink()
        remote = None
        try:
            remote = driver.connect(str(seed), sync_url=self.config.url,
                                    auth_token=self.config.token, offline=False)
            remote.sync()
            source = sqlite3.connect(seed.as_uri() + '?mode=ro', uri=True)
            dest = sqlite3.connect(str(destination))
            try: source.backup(dest)
            finally: dest.close(); source.close()
        except Exception as exc:
            raise ValidityUnavailable('Initial Turso import failed (%s). Local data was not replaced.' % type(exc).__name__) from None
        finally:
            if remote is not None:
                try: remote.close()
                except Exception: pass
            for p in seed.parent.glob(seed.name + '*'):
                if p.is_file(): p.unlink()

    def _initialize_new_local(self, installation_id):
        target = self.config.local_file
        partial = target.with_name(target.name + '.importing')
        if partial.exists(): partial.unlink()
        LOG.info('First installation: importing Turso into NEW Railway local database')
        self._export_seed(partial)
        conn = sqlite3.connect(str(partial))
        try:
            if conn.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise DatabaseConfigurationError('Imported database integrity check failed.')
            user_cols = {r[1] for r in conn.execute('PRAGMA table_info(users)')}
            if 'user_id' not in user_cols:
                raise DatabaseConfigurationError('Imported users.user_id is missing.')
            if not self.config.allow_empty and conn.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 0:
                raise DatabaseConfigurationError('Imported database has no users; confirm the correct Turso database.')
            if conn.execute("SELECT 1 FROM sqlite_master WHERE name=?", (STATE,)).fetchone():
                raise DatabaseConfigurationError('Cloud contains a local installation snapshot. Use the documented restore flow instead.')
            # Cloud version triggers must not run on local cache updates.
            for action in ('insert', 'update', 'delete'):
                conn.execute(f'DROP TRIGGER IF EXISTS _railway_validity_{action}')
            for table in (META, OPS, OWNER, '_railway_sync_state'):
                conn.execute(f'DROP TABLE IF EXISTS {table}')
            conn.execute(f'CREATE TABLE {STATE}(singleton INTEGER PRIMARY KEY CHECK(singleton=1), version INTEGER NOT NULL, revision INTEGER NOT NULL, last_sync TEXT, installation_id TEXT NOT NULL, source_sha256 TEXT NOT NULL)')
            conn.execute(f'INSERT INTO {STATE} VALUES(1,-1,0,NULL,?,?)',
                         (installation_id, source_hash(self.config.url)))
            conn.execute(f'CREATE TABLE {DONE}(op_id TEXT PRIMARY KEY, committed_at TEXT NOT NULL)')
            conn.commit()
        finally: conn.close()
        if target.exists():
            raise DatabaseConfigurationError('Local file appeared during import; refusing overwrite.')
        os.replace(partial, target)
        try: os.chmod(target, 0o600)
        except OSError: pass
        LOG.info('One-time import complete; later restarts preserve Railway payments and demos')

    def start(self):
        with self._start_lock:
            if self._started: return
            self.config.local_file.parent.mkdir(parents=True, exist_ok=True)
            with file_lock(self.config.local_file.with_suffix('.startup.lock')):
                cloud_available = True
                try:
                    self.cloud.configure()
                except ValidityUnavailable as exc:
                    # A proven prior installation may keep running during a
                    # cloud outage. NEVER seed a missing Railway volume offline.
                    if not (self.config.local_first and self.config.local_file.exists()
                            and self.identity_file.exists()):
                        raise
                    LOG.warning('LOCAL FIRST: Turso unavailable at restart (%s). '
                                'Existing Railway volume remains writable; sync will retry.',
                                type(exc).__name__)
                    cloud_available = False
                identity = None
                if self.identity_file.exists():
                    try: identity = json.loads(self.identity_file.read_text())
                    except Exception: raise DatabaseConfigurationError('Unreadable local identity marker; restore it from backup.') from None
                    if identity.get('source_sha256') != source_hash(self.config.url):
                        raise DatabaseConfigurationError('Turso URL changed. Existing local payment/demo data will not be overwritten.')
                if self.config.local_file.exists():
                    conn = self._raw()
                    try:
                        row = conn.execute(f'SELECT installation_id,source_sha256 FROM {STATE} WHERE singleton=1').fetchone()
                        if not row or row[1] != source_hash(self.config.url):
                            raise DatabaseConfigurationError('Local database identity does not match Turso.')
                        installation_id = row[0]
                    except sqlite3.Error:
                        raise DatabaseConfigurationError('Unmanaged local file. Set a new RAILWAY_LOCAL_DB; do not overwrite it.') from None
                    finally: conn.close()
                else:
                    if identity and identity.get('phase') == 'ready':
                        raise DatabaseConfigurationError('The Railway local database is missing. Restore the volume backup, not the old cloud seed.')
                    owner = self.cloud.owner()
                    if owner and (not identity or owner != identity.get('installation_id')):
                        raise DatabaseConfigurationError('Turso is already paired. Restore the original Railway volume; a new seed would lose local history.')
                    installation_id = identity['installation_id'] if identity else uuid.uuid4().hex
                    self._write_identity(installation_id, 'seeding')
                    self._initialize_new_local(installation_id)
                if cloud_available:
                    self.cloud.claim(installation_id)
                elif not identity or identity.get('phase') != 'ready' or identity.get('installation_id') != installation_id:
                    raise DatabaseConfigurationError('Offline startup requires a verified ready identity file from the same Railway volume.')
                conn = self._raw()
                try:
                    conn.execute('PRAGMA journal_mode=WAL')
                    # Repair persistent-volume legacy triggers BEFORE sync()
                    # writes subscriptions (late MemberIndex.init is too late).
                    conn.execute('BEGIN IMMEDIATE')
                    from user_member_index import repair_unsafe_member_dirty_triggers
                    repaired = repair_unsafe_member_dirty_triggers(conn)
                    # An outbox row and a local validity update always commit
                    # together; this table remains on the persistent volume.
                    conn.execute(f'''CREATE TABLE IF NOT EXISTS {OUTBOX} (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        op_id TEXT NOT NULL UNIQUE,
                        body TEXT NOT NULL,
                        created_at TEXT NOT NULL)''')
                    conn.commit()
                    LOG.info('MEMBER_DIRTY_HOTFIX_V3 active: unsafe_triggers_removed=%s',
                             len(repaired))
                except Exception:
                    conn.rollback()
                    raise
                finally:
                    conn.close()
                self._write_identity(installation_id, 'ready')
                if self.config.cloud_row_mirror:
                    from local_cloud_mirror import LocalCloudRowMirror
                    self.row_mirror = LocalCloudRowMirror(self)
                    self.row_mirror.initialize()
                self.sync_startup_safe()
                self._started = True
            LOG.info('Database ready: Railway local reads/writes; paid validity %s, Turso eventual sync; local=%s',
                     'LOCAL FIRST' if self.config.local_first else 'CLOUD FIRST', self.config.local_file.name)

    def sync_startup_safe(self):
        try:
            return self.sync()
        except ValidityUnavailable as exc:
            if not self.config.local_first:
                raise
            LOG.warning('LOCAL FIRST: Cloud sync deferred (%s). Pending local validity is retained.',
                        type(exc).__name__)
            return False

    def strict_startup_check(self):
        if not self._started: self.start()
        self.sync_startup_safe()
        conn = self._raw()
        try:
            if conn.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise sqlite3.DatabaseError('Railway local integrity check failed.')
        finally: conn.close()
        LOG.info('Railway local integrity passed; Turso sync %s',
                 'deferred' if self._last_error else 'completed')

    def connect(self, *, primary=False):
        if not self._started: self.start()
        # primary=True is intentionally local too. Fresh access actions call
        # sync() explicitly; ordinary admin/user queries must not hit the cloud.
        return LocalConnection(self)

    def _state(self, conn):
        row = conn.execute(f'SELECT version,revision,last_sync FROM {STATE} WHERE singleton=1').fetchone()
        if not row: raise DatabaseConfigurationError('Local state is missing.')
        return row

    def _check_writable(self, conn):
        pending = self._pending()
        if not pending: return
        if conn.execute(f'SELECT 1 FROM {DONE} WHERE op_id=?', (pending['op_id'],)).fetchone():
            self._clear_intent(pending)
            return
        raise ValidityPending('A validity operation is being reconciled. Do not repeat payment approval; run /dbsync or wait for the next sync.')

    def _recover(self):
        pending = self._pending()
        if not pending: return
        conn = self._raw(timeout=1)
        try:
            conn.execute('BEGIN IMMEDIATE')
            # Re-read only after acquiring the shared local writer lock.
            pending = self._pending()
            if not pending: conn.rollback(); return
            if conn.execute(f'SELECT 1 FROM {DONE} WHERE op_id=?', (pending['op_id'],)).fetchone():
                conn.rollback(); self._clear_intent(pending); return
            if self._state(conn)[1] != pending['local_revision']:
                raise DatabaseConfigurationError('Recovery revision mismatch. Restore/reconcile the local journal; no automatic overwrite was attempted.')
            try:
                cloud_version = self.cloud.push(pending)
            except (ValidityConflict, CloudStatementError) as exc:
                conn.rollback(); self._clear_intent(pending, exc)
                LOG.warning('Pending validity action rejected safely: %s', type(exc).__name__)
                return
            for item in pending['statements']:
                conn.execute(item['sql'], tuple(decode(x) for x in item['args'])).fetchall()
            actual = {r[0]: list(r) for r in conn.execute(f'SELECT {COL_SQL} FROM subscriptions')}
            for rid in pending['deleted']:
                if rid in actual: raise DatabaseConfigurationError('Journal replay verification failed for deletion.')
            for row in pending['upserts']:
                if actual.get(row[0]) != row: raise DatabaseConfigurationError('Journal replay verification failed for entitlement.')
            conn.execute(f'UPDATE {STATE} SET version=?,revision=revision+1,last_sync=? WHERE singleton=1', (cloud_version, utcnow()))
            conn.execute(f'INSERT INTO {DONE} VALUES(?,?)', (pending['op_id'], utcnow()))
            conn.commit()
            self._clear_intent(pending)
            LOG.info('Interrupted validity operation reconciled: %s', pending['op_id'])
        finally:
            conn.rollback(); conn.close()

    def _pending_outbox_count(self):
        conn = self._raw()
        try:
            return int(conn.execute(f'SELECT COUNT(*) FROM {OUTBOX}').fetchone()[0])
        finally:
            conn.close()

    def rescan_mirror_tables(self):
        """Pick up additional user/business tables created by bot migrations."""
        if self.row_mirror is not None:
            return self.row_mirror.initialize()
        return []

    def sync_business_mirror(self):
        if self.row_mirror is None:
            return 0
        # The bot and web are separate processes. Serialize outbound batches
        # so that a stale, slower HTTP batch cannot replace a newer snapshot.
        with file_lock(self.config.local_file.with_suffix('.row-sync.lock')):
            return self.row_mirror.sync_batch(
                int(os.getenv('LOCAL_FIRST_MIRROR_BATCH', '40')))

    def sync_for_write(self):
        """Business write path: never wait on network in local-first mode.

        All access/payment application code must call this rather than sync()
        before a write so a cloud outage cannot stall an immediate local commit.
        """
        if not self.config.local_first:
            return self.sync()

    def _push_local_outbox(self):
        """FIFO delivery, idempotent cloud receipts, no remote calls holding
        a local SQLite writer lock. A failed delivery NEVER removes pending rows.
        """
        delivered = 0
        for _ in range(self.config.push_batch):
            conn = self._raw()
            try:
                row = conn.execute(f'SELECT id,op_id,body FROM {OUTBOX} ORDER BY id LIMIT 1').fetchone()
                if not row:
                    return delivered, False
                expected_version = int(self._state(conn)[0])
            finally:
                conn.close()
            row_id, op_id, body_json = row
            intent = json.loads(body_json)
            if intent['op_id'] != op_id:
                raise DatabaseConfigurationError('Local validity outbox operation ID mismatch.')
            # The expected version is the last cloud-ACKED version, NOT the
            # version when the local row was enqueued. Prior queued operations
            # can have changed cloud version in the meantime.
            intent['expected_version'] = expected_version
            remote_version = self.cloud.push(intent)
            conn = self._raw()
            try:
                conn.execute('BEGIN IMMEDIATE')
                front = conn.execute(f'SELECT id,op_id FROM {OUTBOX} ORDER BY id LIMIT 1').fetchone()
                if not front or front != (row_id, op_id):
                    raise DatabaseConfigurationError('Local validity outbox changed during delivery.')
                # A concurrent local writer may add newer outbox entries, but
                # only this sync worker advances the acknowledged cloud version.
                if self._state(conn)[0] != expected_version:
                    raise DatabaseConfigurationError('Local cloud ACK version changed during delivery.')
                conn.execute(f'UPDATE {STATE} SET version=?,last_sync=? WHERE singleton=1',
                             (remote_version, utcnow()))
                conn.execute(f'INSERT OR IGNORE INTO {DONE} VALUES(?,?)',
                             (op_id, utcnow()))
                conn.execute(f'DELETE FROM {OUTBOX} WHERE id=?', (row_id,))
                conn.commit()
                delivered += 1
            finally:
                conn.rollback()
                conn.close()
        return delivered, bool(self._pending_outbox_count())

    def flush_pending_validity(self):
        """Push a bounded local-first outbox batch; never pull a full snapshot.

        Uses the same cross-process lock and idempotent receipts as full sync.
        Full version/snapshot reconciliation remains on scheduled or manual sync.
        """
        if not self.config.local_first:
            return self.sync()
        with self._sync_lock:
            with file_lock(self.config.local_file.with_suffix('.turso-sync.lock')):
                try:
                    self._recover()
                    result=self._push_local_outbox()
                    self._last_error=None
                    return result
                except Exception as exc:
                    self._last_error=type(exc).__name__
                    raise

    def sync(self):
        """Push queued local subscriptions to cloud, then safely pull cloud.

        A dedicated file lock coordinates the bot and web processes. This is
        distinct from SQLite's write lock, so local writes remain immediate.
        """
        with self._sync_lock:
            with file_lock(self.config.local_file.with_suffix('.turso-sync.lock')):
                return self._sync_locked()

    def _sync_locked(self):
        """Do not pull remote data while any local outbox grant is queued."""
        try:
            # Recover any legacy cloud-first journal before processing the
            # new outbox. This supports deploying on the original volume.
            self._recover()
            # Never allow a downgrade to legacy cloud-first while unsent local
            # grants exist. That would let a remote snapshot erase paid access.
            if not self.config.local_first and self._pending_outbox_count():
                raise DatabaseConfigurationError(
                    'Local-first Turso operations are pending. Keep '
                    'LOCAL_FIRST_VALIDITY_ENABLED=1 until /dbstatus shows zero; '
                    'otherwise a cloud pull could erase unreplicated validity.')
            pending = False
            if self.config.local_first:
                _, pending = self._push_local_outbox()
                if pending:
                    # Remote snapshots may not overwrite unsynced local rows.
                    # The next scheduled sync will push another bounded batch.
                    self._last_error = None
                    return
            cloud_version = self.cloud.version()
            conn = self._raw(timeout=1)
            try: local_version = self._state(conn)[0]
            finally: conn.close()
            rows = None
            if cloud_version != local_version:
                cloud_version, rows = self.cloud.snapshot()
            conn = self._raw(timeout=1)
            try:
                conn.execute('BEGIN IMMEDIATE')
                self._check_writable(conn)
                current = self._state(conn)[0]
                # During the remote snapshot a new local write could have
                # committed. Do not destroy that new local entitlement.
                if self.config.local_first and conn.execute(
                        f'SELECT 1 FROM {OUTBOX} LIMIT 1').fetchone():
                    conn.rollback()
                    return
                if cloud_version < current:
                    conn.rollback(); return
                if rows is not None and cloud_version > current:
                    conn.execute('DELETE FROM subscriptions')
                    conn.executemany(f'INSERT INTO subscriptions({COL_SQL}) VALUES({",".join("?" for _ in COLUMNS)})', rows)
                    conn.execute(f'UPDATE {STATE} SET revision=revision+1 WHERE singleton=1')
                conn.execute(f'UPDATE {STATE} SET version=?,last_sync=? WHERE singleton=1', (cloud_version, utcnow()))
                conn.commit()
            finally:
                conn.rollback()
                conn.close()
            self._last_error = None
        except Exception as exc:
            self._last_error = type(exc).__name__
            raise

    def status(self):
        if not self._started: self.start()
        conn = self._raw()
        try: version, _, last = self._state(conn)
        finally: conn.close()
        pending = self._pending()
        pending_count = self._pending_outbox_count()
        mirror_pending = self.row_mirror.pending_count() if self.row_mirror else 0
        return {'backend': 'railway_local + turso_validity',
                'last_sync_utc': last, 'last_sync_error': self._last_error,
                'local_first_enabled': self.config.local_first,
                'pending_turso_ops': pending_count,
                'pending_turso_rows': mirror_pending,
                'sync_interval_seconds': self.config.sync_interval,
                'replica_file': self.config.local_file.name,
                'read_route': 'Railway local SQLite (all users/admin)',
                'admin_read_route': 'Railway local SQLite',
                'write_route': ('Railway local COMMIT -> durable outbox -> background Turso'
                                if self.config.local_first else
                                'Railway local; subscriptions commit to Turso first'),
                'validity_version': version,
                'pending_validity_operation': pending['op_id'] if pending else None}

    def backup(self, destination):
        """Local full-data backup, valid during cloud outages. Includes DB+journal+identity.

        The DB copy alone does not preserve an in-flight distributed operation.
        Use the .bundle.zip emitted beside it for complete restore.
        """
        import zipfile
        target = Path(destination).resolve()
        if target in (self.config.local_file, self.journal_file): raise ValueError('Backup cannot replace a live database.')
        target.parent.mkdir(parents=True, exist_ok=True)
        # Local-first grants and their cloud outbox rows commit together in this
        # SQLite database. SQLite's online backup gives a consistent snapshot
        # without blocking Railway bot/web writers for the duration of ZIP work.
        # Legacy cloud-first still needs its original guard across the paired
        # database+journal snapshot so interrupted remote operations are safe.
        guard = None
        if not self.config.local_first:
            guard = self._raw()
        try:
            if guard is not None:
                guard.execute('BEGIN IMMEDIATE')
            reader = self._raw()
            dest = sqlite3.connect(str(target))
            try: reader.backup(dest)
            finally: reader.close(); dest.close()
            j = self._journal(); jcopy = target.with_name(target.name + '.journal')
            jout = sqlite3.connect(str(jcopy))
            try: j.backup(jout)
            finally: j.close(); jout.close()
            bundle = target.with_suffix(target.suffix + '.bundle.zip')
            with zipfile.ZipFile(bundle, 'w', zipfile.ZIP_DEFLATED) as out:
                out.write(target, self.config.local_file.name)
                out.write(jcopy, self.journal_file.name)
                out.write(self.identity_file, self.identity_file.name)
                out.writestr('RESTORE.txt', 'Stop the service. Restore these three files to the SAME volume paths. Keep the same Turso database. Start: pending validity is reconciled, then current cloud validity replaces the restored cache. Do not import this backup into Turso.\n')
            jcopy.unlink()
        finally:
            if guard is not None:
                guard.rollback()
                guard.close()
        return str(bundle)

    def close(self):
        self._started = False


class LocalConnection:
    def __init__(self, router):
        self.router = router
        self.conn = router._raw()
        self.closed = False
        self._internal = False
        self._need_critical = False
        self._read_subscription = False
        self._mutated = False
        self._baseline = None
        self._read_version = None
        self._expected_version = None
        self._local_revision = None
        self._statements = []
        self.conn.set_authorizer(self._authorize)

    def _authorize(self, action, arg1, arg2, dbname, trigger):
        if self._internal: return sqlite3.SQLITE_OK
        if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH): return sqlite3.SQLITE_DENY
        if action in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE):
            if (arg1 or '').startswith('_railway_'):
                # Trusted mirror triggers need to queue local row changes in
                # the SAME transaction; direct application writes remain denied.
                from local_cloud_mirror import QUEUE, TRIGGER_PREFIX
                if not (arg1 == QUEUE and trigger and str(trigger).startswith(TRIGGER_PREFIX)):
                    return sqlite3.SQLITE_DENY
            self._mutated = True
            if arg1 == 'subscriptions' and self._baseline is None:
                self._need_critical = True
                return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_READ and arg1 == 'subscriptions':
            self._read_subscription = True
        if action == sqlite3.SQLITE_DROP_TABLE and arg1 == 'subscriptions': return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_ALTER_TABLE and arg2 == 'subscriptions': return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    @contextmanager
    def internal(self):
        before = self._internal; self._internal = True
        try: yield
        finally: self._internal = before

    def _reset(self):
        self._baseline = None; self._read_version = None; self._expected_version = None
        self._local_revision = None; self._statements = []
        self._need_critical = self._read_subscription = self._mutated = False

    @property
    def in_transaction(self): return self.conn.in_transaction

    def _begin(self):
        if not self.conn.in_transaction:
            with self.internal():
                self.conn.execute('BEGIN IMMEDIATE')
                try:
                    self.router._check_writable(self.conn)
                    _, self._local_revision, _ = self.router._state(self.conn)
                except Exception:
                    self.conn.rollback()
                    raise

    def _prepare_critical(self):
        self._begin()
        with self.internal():
            version = self.router._state(self.conn)[0]
            if self._read_version is not None and self._read_version != version:
                raise ValidityConflict('Local validity changed while this action was being prepared. Retry after refresh.')
            self._expected_version = version
            self._baseline = {r[0]: list(r) for r in self.conn.execute(f'SELECT {COL_SQL} FROM subscriptions')}

    def execute(self, sql, parameters=()):
        if self.closed: raise sqlite3.ProgrammingError('Connection is closed.')
        args = tuple(parameters)
        text = sql_head(sql)
        verb = text.split(None, 1)[0].rstrip(';').upper() if text else ''
        if verb in ('COMMIT', 'END'): self.commit(); return ResultCursor()
        if verb == 'ROLLBACK': self.rollback(); return ResultCursor()
        if verb == 'BEGIN': self._begin(); return ResultCursor()
        if verb in ('SAVEPOINT', 'RELEASE'):
            raise sqlite3.NotSupportedError('Savepoints are not supported by the validity transaction journal.')
        ddl = verb in ('CREATE', 'DROP', 'ALTER')
        implicit_ddl = ddl and not self.conn.in_transaction
        write_candidate = verb not in ('SELECT', 'PRAGMA', 'EXPLAIN', '')
        if write_candidate: self._begin()
        with self.internal(): version_before = self.router._state(self.conn)[0]
        self._need_critical = self._read_subscription = self._mutated = False
        try:
            try:
                raw = self.conn.execute(sql, args)
            except sqlite3.DatabaseError:
                if not self._need_critical: raise
                # Authorizer refused at compile time, before ANY statement effect.
                self._prepare_critical()
                self._need_critical = False
                self._read_subscription = self._mutated = False
                raw = self.conn.execute(sql, args)
            captured = ResultCursor.capture(raw)
            if self._read_subscription and self._read_version is None:
                self._read_version = version_before
            if self._mutated or ddl:
                self._statements.append({'sql': sql, 'args': [encode(x) for x in args]})
            if implicit_ddl: self.commit()
            return captured
        except Exception:
            self.rollback()
            raise

    def executemany(self, sql, parameters):
        count = 0; last = ResultCursor()
        for args in parameters:
            last = self.execute(sql, args); count += max(last.rowcount, 0)
        last.rowcount = count
        return last

    def commit(self):
        if not self.conn.in_transaction: return
        intent = None
        try:
            with self.internal():
                if self._baseline is not None:
                    current = {r[0]: list(r) for r in self.conn.execute(f'SELECT {COL_SQL} FROM subscriptions')}
                    deleted = sorted(set(self._baseline) - set(current))
                    upserts = [current[k] for k in sorted(current) if self._baseline.get(k) != current[k]]
                    if deleted or upserts:
                        digest = hashlib.sha256(json.dumps([deleted, upserts], sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()
                        intent = {'op_id': uuid.uuid4().hex, 'digest': digest,
                                  'expected_version': self._expected_version,
                                  'local_revision': self._local_revision,
                                  'deleted': deleted, 'upserts': upserts,
                                  'statements': self._statements, 'created_at': utcnow()}
                        if self.router.config.local_first:
                            # Ensure the entitlement and its cloud outbox row
                            # are one atomic local SQLite transaction. No HTTP
                            # network request on the update path.
                            intent.pop('expected_version', None)
                            intent.pop('local_revision', None)
                            intent.pop('statements', None)
                            self.conn.execute(
                                f'INSERT INTO {OUTBOX}(op_id,body,created_at) VALUES(?,?,?)',
                                (intent['op_id'], json.dumps(intent, separators=(',', ':'),
                                                             allow_nan=False), utcnow()))
                        else:
                            self.router._save_intent(intent)
                            cloud_version = self.router.cloud.push(intent)
                            self.conn.execute(f'UPDATE {STATE} SET version=?,last_sync=? WHERE singleton=1', (cloud_version, utcnow()))
                            self.conn.execute(f'INSERT INTO {DONE} VALUES(?,?)', (intent['op_id'], utcnow()))
                if self._statements:
                    self.conn.execute(f'UPDATE {STATE} SET revision=revision+1 WHERE singleton=1')
                self.conn.commit()
            if intent and not self.router.config.local_first:
                self.router._clear_intent(intent)
            self._reset()
        except (ValidityConflict, CloudStatementError) as exc:
            with self.internal(): self.conn.rollback()
            if intent and not self.router.config.local_first:
                self.router._clear_intent(intent, exc)
            self._reset()
            raise
        except Exception as exc:
            with self.internal(): self.conn.rollback()
            self._reset()
            if intent and not self.router.config.local_first:
                self.router._last_error = type(exc).__name__
                raise ValidityPending('Validity update is pending reconciliation, not confirmed. Do not repeat payment or add days again. /dbsync checks the receipt safely.') from None
            # In local-first mode, a failed local COMMIT means neither the
            # grant nor its outbox entry is confirmed. Do not advertise success.
            raise

    def rollback(self):
        with self.internal(): self.conn.rollback()
        self._reset()

    def close(self):
        if self.closed: return
        self.rollback(); self.conn.close(); self.closed = True

    def __enter__(self): return self
    def __exit__(self, exc_type, exc, tb):
        if exc_type is None: self.commit()
        else: self.rollback()
        return False
