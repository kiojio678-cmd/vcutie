"""Durable, runtime-only Pause/Resume switch for compulsory Backup Channel join.

This does not affect Telegram database backups, member audits, paid access,
subscription validity, lifetime protection or original membership evidence.
The paired Railway local database stores the admin choice across redeploys.
"""
from __future__ import annotations

from datetime import datetime, timezone


class BackupGateSwitch:
    def __init__(self, connect, *, configured: bool):
        self.connect = connect
        self.configured = bool(configured)
        self._paused = False
        self.changed_at = ""
        self.changed_by = 0
        self._initialized = False

    def initialize(self):
        connection = self.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("""CREATE TABLE IF NOT EXISTS backup_join_admin_switch (
                singleton INTEGER PRIMARY KEY CHECK (singleton=1),
                paused INTEGER NOT NULL DEFAULT 0 CHECK (paused IN (0, 1)),
                changed_at TEXT NOT NULL,
                changed_by INTEGER NOT NULL DEFAULT 0
            )""")
            row = connection.execute("""SELECT paused, changed_at, changed_by
                FROM backup_join_admin_switch WHERE singleton=1""").fetchone()
            if row is None:
                initial_at = datetime.now(timezone.utc).isoformat()
                connection.execute("""INSERT INTO backup_join_admin_switch
                    (singleton, paused, changed_at, changed_by) VALUES (1,0,?,0)""",
                    (initial_at,))
                row = (0, initial_at, 0)
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
        self._paused = bool(row[0])
        self.changed_at = str(row[1])
        self.changed_by = int(row[2])
        self._initialized = True
        return self.paused

    @property
    def paused(self):
        return bool(self._paused)

    @property
    def enabled(self):
        """Effective requirement. Does NOT change Railway's ENV value."""
        return self.configured and not self._paused

    def set_paused(self, paused: bool, *, admin_id: int):
        if not self._initialized:
            raise RuntimeError('BackupGateSwitch.initialize() must run before an admin change')
        stamp = datetime.now(timezone.utc).isoformat()
        value = int(bool(paused))
        conn = self.connect()
        try:
            conn.execute('BEGIN IMMEDIATE')
            conn.execute("""UPDATE backup_join_admin_switch
                SET paused=?, changed_at=?, changed_by=? WHERE singleton=1""",
                (value, stamp, int(admin_id)))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        # Updating the runtime cache only after the local transaction commits
        # avoids erroneously opening access when the disk write failed.
        self._paused = bool(value)
        self.changed_at = stamp
        self.changed_by = int(admin_id)
        return self.enabled
