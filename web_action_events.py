"""Wake the bot after an admin action. Only the local database contains work.

The Railway bot and Gunicorn run in one container. A private Linux named
pipe carries a constant byte, never SQL, credentials, IDs or work data.
If the pipe is unavailable the normal minute maintenance tick notices a
local marker. An empty queue requires no periodic database reads.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
from pathlib import Path
import stat
import sys
import tempfile

LOG = logging.getLogger(__name__)


def _pipe(db_path):
    key = hashlib.sha256(os.fsencode(os.path.realpath(db_path))).hexdigest()
    return Path(tempfile.gettempdir()) / f'web-actions-{os.getuid()}-{key}.fifo'


def _open_pipe(db_path, flags):
    # Never follow a symlink or write to a regular file, even after a restart.
    fd = os.open(_pipe(db_path), flags | os.O_NONBLOCK | os.O_NOFOLLOW)
    metadata = os.fstat(fd)
    if (not stat.S_ISFIFO(metadata.st_mode) or metadata.st_uid != os.getuid()
            or metadata.st_mode & 0o077):
        os.close(fd)
        raise OSError('Unexpected wake pipe metadata')
    return fd


def _marker(db_path):
    path = Path(db_path)
    return path.with_name(path.name + '.web-actions-wake')


def notify(db_path):
    """Best effort, after commit. A notification failure never undoes a grant."""
    if sys.platform.startswith('linux'):
        try:
            fd = _open_pipe(db_path, os.O_WRONLY)
            try:
                os.write(fd, b'1')
            finally:
                os.close(fd)
            return
        except OSError:
            pass
    try:
        _marker(db_path).touch(mode=0o600, exist_ok=True)
    except OSError as exc:
        LOG.warning('Web actions saved. Wake deferred until login or restart (%s)', type(exc).__name__)


class WebActionEvents:
    """One consumer for authenticated web requests and Telegram admin intents."""

    def __init__(self, db_path, connect, jobs, worker):
        self.db_path = db_path
        self.connect = connect
        self.jobs = jobs
        self.worker = worker
        self.fd = None
        self.loop = None
        self.scheduled = False
        self.running = False
        self.dirty = False
        self.closed = False

    def _pending(self):
        c = self.connect()
        try:
            return c.execute("SELECT 1 FROM web_local_actions WHERE status='pending' LIMIT 1").fetchone() is not None
        finally:
            c.close()

    async def start(self):
        self.loop = asyncio.get_running_loop()
        if sys.platform.startswith('linux'):
            try:
                try:
                    os.mkfifo(_pipe(self.db_path), 0o600)
                except FileExistsError:
                    pass  # A previous process may have stopped abruptly.
                # O_RDWR keeps the local FIFO open across short-lived writers.
                self.fd = _open_pipe(self.db_path, os.O_RDWR)
                self.loop.add_reader(self.fd, self._read)
            except (OSError, NotImplementedError) as exc:
                if self.fd is not None:
                    os.close(self.fd)
                    self.fd = None
                LOG.warning('Web actions using local wake marker (%s)', type(exc).__name__)
        # Recover committed, unfinished work once, even if the admin logged out.
        # Scheduled broadcasts have their own existing restart recovery.
        try:
            if await asyncio.to_thread(self._pending):
                self.request()
        except Exception:
            LOG.exception('Web actions startup check deferred')
            notify(self.db_path)
        LOG.info('Web actions ready on demand. Login and queued actions wake the bot.')

    def _read(self):
        if self.fd is None:
            return
        try:
            if os.read(self.fd, 65536):
                self.request()
        except BlockingIOError:
            pass

    def check_marker(self):
        """Called by existing maintenance. No SQL or Telegram calls when idle."""
        try:
            _marker(self.db_path).unlink()
        except FileNotFoundError:
            return
        except OSError as exc:
            LOG.warning('Web actions wake marker unavailable (%s)', type(exc).__name__)
            return
        self.request()

    def request(self, delay=0.25):
        if self.closed:
            return
        if self.running:
            self.dirty = True
            return
        if self.scheduled:
            return
        self.scheduled = True
        try:
            self.jobs.run_once(self._run, when=delay, name='local_web_actions',
                               job_kwargs={'misfire_grace_time': None, 'max_instances': 1})
        except Exception:
            self.scheduled = False
            LOG.exception('Could not schedule web actions')
            try:
                _marker(self.db_path).touch(mode=0o600, exist_ok=True)
            except OSError:
                LOG.warning('Web actions marker unavailable. Pending work retained.')

    async def _run(self, context):
        self.scheduled = False
        if self.closed:
            return
        if self.running:
            self.dirty = True
            return
        self.running = True
        self.dirty = False
        again = False
        delay = 0.25
        try:
            await self.worker(context)
            # The individual handlers consume bounded batches. Drain the rest
            # without requiring another login or a second admin action.
            again = await asyncio.to_thread(self._pending)
        except Exception:
            LOG.exception('Web actions interrupted. Retrying the pending queue.')
            again = True
            delay = 60
        finally:
            self.running = False
        if self.dirty or again:
            self.request(delay)

    def close(self):
        self.closed = True
        if self.fd is not None:
            self.loop.remove_reader(self.fd)
            try:
                _pipe(self.db_path).unlink(missing_ok=True)
            except OSError:
                LOG.warning('Could not remove web action pipe on shutdown')
            os.close(self.fd)
            self.fd = None
