"""Safely restore a *matching* Railway-local bundle for an already-paired Turso DB.

Recovery NEVER removes Turso owner metadata, creates a surrogate installation ID,
seeds from stale Turso payment/demo rows, or starts any Telegram operation. This
module is called only while the regular bot + admin web processes are stopped.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import stat
import tempfile
import zipfile

from database_backend import DatabaseConfig, DONE, STATE, file_lock, source_hash
from turso_validity import OWNER, TursoValidity

LOG = logging.getLogger(__name__)

# Allow a reasonably large genuine SQLite backup, but not arbitrarily large ZIPs.
MAX_UNPACKED_BYTES = 512 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 4


class RecoveryError(RuntimeError):
    """Refuse an unsafe restore, without changing the Turso pairing."""


@dataclass(frozen=True)
class RestoreResult:
    db_file: Path
    prior_companions: Path | None


def cloud_owner_readonly(cloud: TursoValidity) -> str | None:
    """Read Turso pairing without creating/modifying any Turso tables."""
    exists = cloud.query("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (OWNER,)).rows
    if not exists:
        return None
    return cloud.owner()


def paired_local_missing(config: DatabaseConfig, cloud: TursoValidity | None = None) -> bool:
    """Only activate recovery for a missing local DB already paired in Turso.

    Network/auth errors propagate: they are NOT treated as a broken pairing or as
    a reason to start an anonymous, publicly accessible recovery page.
    """
    if config.local_file.exists():
        return False
    cloud = cloud or TursoValidity(config.url, config.token)
    return bool(cloud_owner_readonly(cloud))


def _sqlite_check(path: Path, name: str, required_table_names: tuple[str, ...]) -> sqlite3.Connection:
    try:
        db = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=4)
        if db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            db.close()
            raise RecoveryError(name + ' failed SQLite integrity check.')
        found = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not set(required_table_names).issubset(found):
            db.close()
            raise RecoveryError(name + ' is not a backup of this bot version (required tables missing).')
        return db
    except (sqlite3.Error, OSError) as exc:
        try:
            db.close()
        except Exception:
            pass
        raise RecoveryError(name + ' cannot be opened or checked as SQLite.') from exc


def _extract_validated(archive: Path, folder: Path, config: DatabaseConfig, owner: str) -> dict[str, Path]:
    db_name = config.local_file.name
    journal_name = db_name + '.validity-journal.db'
    identity_name = db_name + '.identity.json'
    required = {db_name, journal_name, identity_name}
    allowed = required | {'RESTORE.txt'}

    try:
        with zipfile.ZipFile(archive, 'r') as zip_in:
            entries = zip_in.infolist()
            names = [entry.filename for entry in entries]
            if (len(entries) > MAX_ARCHIVE_MEMBERS or len(set(names)) != len(names)
                    or not required.issubset(names) or not set(names).issubset(allowed)):
                raise RecoveryError('Expected ONE full .db.bundle.zip with database, journal and identity files.')
            total_unpacked = 0
            for entry in entries:
                if (entry.is_dir() or '/' in entry.filename or '\\' in entry.filename
                        or (entry.external_attr >> 16 and stat.S_ISLNK(entry.external_attr >> 16))):
                    raise RecoveryError('Archive contains an unsafe file path or symbolic link.')
                total_unpacked += entry.file_size
                if total_unpacked > MAX_UNPACKED_BYTES:
                    raise RecoveryError('Unpacked database bundle is too large (512 MiB limit).')
                if entry.file_size > max(entry.compress_size, 1) * 1000:
                    raise RecoveryError('Unexpected ZIP compression ratio; refusing unsafe archive.')
            paths = {}
            for name in required:
                destination = folder / name
                written = 0
                with zip_in.open(name, 'r') as source, destination.open('xb') as target:
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > MAX_UNPACKED_BYTES:
                            raise RecoveryError('Unpacked file exceeds size limit.')
                        target.write(chunk)
                    target.flush()
                    os.fsync(target.fileno())
                if written != zip_in.getinfo(name).file_size:
                    raise RecoveryError('Bundle file length mismatch.')
                os.chmod(destination, 0o600)
                paths[name] = destination
    except (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError) as exc:
        raise RecoveryError('Cannot open the archive as a valid ZIP backup bundle.') from exc

    # An identity marker on its own does not mean the backed-up SQLite files belong
    # to this installation: both the marker AND the database state must match.
    try:
        identity = json.loads(paths[identity_name].read_text(encoding='utf-8'))
    except (ValueError, UnicodeError, OSError) as exc:
        raise RecoveryError('Bundle identity is invalid JSON.') from exc
    expected_hash = source_hash(config.url)
    if (not isinstance(identity, dict) or identity.get('installation_id') != owner
            or identity.get('source_sha256') != expected_hash or identity.get('phase') != 'ready'):
        raise RecoveryError('Bundle identity does not match this already-paired Turso database.')

    db = _sqlite_check(paths[db_name], 'Main local database', (STATE, DONE, 'users', 'subscriptions'))
    try:
        row = db.execute(f'SELECT installation_id,source_sha256 FROM {STATE} WHERE singleton=1').fetchone()
        user_columns = {r[1] for r in db.execute('PRAGMA table_info(users)')}
        if row != (owner, expected_hash) or 'user_id' not in user_columns:
            raise RecoveryError('Main database state does not match Turso pairing and user schema.')
    except sqlite3.Error as exc:
        raise RecoveryError('Cannot verify main database pairing.') from exc
    finally:
        db.close()

    journal = _sqlite_check(paths[journal_name], 'Validity journal', ('pending', 'failures'))
    try:
        for (body,) in journal.execute('SELECT body FROM pending'):
            if not isinstance(json.loads(body), dict):
                raise RecoveryError('Validity journal contains an invalid pending operation.')
    except (sqlite3.Error, ValueError, TypeError) as exc:
        raise RecoveryError('Validity journal contains an invalid pending operation.') from exc
    finally:
        journal.close()
    return paths


def restore_bundle(config: DatabaseConfig, archive: Path, *, cloud: TursoValidity | None = None) -> RestoreResult:
    """Install a paired 3-file backup into a missing local DB, with rollback.

    The caller MUST keep the bot and admin website stopped until this finishes.
    Nothing in this function alters Turso data or its owner record.
    """
    archive = Path(archive)
    if not archive.is_file():
        raise RecoveryError('Select an existing .db.bundle.zip backup file.')
    config.local_file.parent.mkdir(parents=True, exist_ok=True)
    cloud = cloud or TursoValidity(config.url, config.token)
    db = config.local_file
    journal = db.with_name(db.name + '.validity-journal.db')
    identity = db.with_name(db.name + '.identity.json')
    pairs = [(db.name, db), (journal.name, journal), (identity.name, identity)]
    sidecars = [Path(str(path) + ext) for path in (db, journal) for ext in ('-wal', '-shm')]
    if db.exists():
        raise RecoveryError('The local database already exists. Refusing to overwrite it.')
    with file_lock(db.with_suffix('.startup.lock')):
        if db.exists():
            raise RecoveryError('The local database appeared during restore. No files were changed.')
        owner = cloud_owner_readonly(cloud)
        if not owner:
            raise RecoveryError('No Turso pairing exists. This portal only restores an existing paired installation.')
        # A stray identity marker must not silently bridge a DIFFERENT installation.
        if identity.exists():
            try:
                existing = json.loads(identity.read_text(encoding='utf-8'))
            except (ValueError, UnicodeError, OSError) as exc:
                raise RecoveryError('An unreadable identity marker exists; preserve it and inspect the old volume.') from exc
            if not isinstance(existing, dict) or existing.get('installation_id') != owner or existing.get('source_sha256') != source_hash(config.url):
                raise RecoveryError('Current identity marker conflicts with Turso. Old volume must be inspected.')
        with tempfile.TemporaryDirectory(prefix='.recovery-stage-', dir=str(db.parent)) as staging_name:
            staging = Path(staging_name)
            extracted = _extract_validated(archive, staging, config, owner)
            # Pairing can be changed remotely while uploading: verify again before move.
            if cloud_owner_readonly(cloud) != owner:
                raise RecoveryError('Turso pairing changed during upload. No local files were installed.')
            if db.exists():
                raise RecoveryError('Local database appeared during validation. No files were installed.')
            previous = [(p, None) for p in (journal, identity, *sidecars) if p.exists()]
            rollback_dir = None
            moved_old: list[tuple[Path, Path]] = []
            installed: list[Path] = []
            if previous:
                rollback_dir = db.parent / ('.recovery-previous-' + secrets.token_hex(8))
                rollback_dir.mkdir(mode=0o700)
            try:
                for original, _ in previous:
                    dest = rollback_dir / original.name
                    os.replace(original, dest)
                    moved_old.append((original, dest))
                # No process should have the DB open while in recovery mode.
                for filename, target in pairs:
                    os.replace(extracted[filename], target)
                    installed.append(target)
                if os.name != 'nt':
                    fd = os.open(str(db.parent), os.O_RDONLY)
                    try:
                        os.fsync(fd)
                    finally:
                        os.close(fd)
            except OSError as exc:
                for target in reversed(installed):
                    target.unlink(missing_ok=True)
                for original, saved in reversed(moved_old):
                    os.replace(saved, original)
                if rollback_dir is not None:
                    try:
                        rollback_dir.rmdir()
                    except OSError:
                        pass
                raise RecoveryError('Filesystem restore failed; any old files were rolled back.') from exc
            LOG.warning('Paired database backup installed without resetting Turso owner; local file=%s', db.name)
            return RestoreResult(db_file=db, prior_companions=rollback_dir)
