"""Small, parameterized libSQL HTTP client used ONLY for paid entitlements.

Each write is one conditional, atomic Hrana batch. Ordinary user/payment/demo
queries never pass through this module. A receipt makes an interrupted write
safe to reconcile, without applying a renewal twice.
"""
from __future__ import annotations
import base64
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
import sqlite3
from typing import Any
from urllib.parse import urlparse
import urllib.request
import urllib.error

LOG = logging.getLogger(__name__)
COLUMNS = ('id', 'user_id', 'payment_id', 'start_at', 'end_at', 'status',
           'source', 'created_by', 'plan_amount')
COL_SQL = ','.join(COLUMNS)
META = '_railway_validity_meta'
OPS = '_railway_validity_operations'
OWNER = '_railway_validity_owner'

class ValidityUnavailable(sqlite3.OperationalError):
    """The cloud outcome may be unknown. Keep the durable intent for recovery."""

class ValidityConflict(sqlite3.OperationalError):
    """Another validity change won; the attempted change was not committed."""

class CloudStatementError(sqlite3.OperationalError):
    pass

class DatabaseConfigurationError(RuntimeError):
    pass

@dataclass
class SQLResult:
    rows: list
    columns: list
    rowcount: int = 0
    lastrowid: int | None = None


def encode(value: Any) -> dict:
    if value is None: return {'type': 'null'}
    if isinstance(value, bool): value = int(value)
    if isinstance(value, int):
        if not -(2**63) <= value < 2**63:
            raise OverflowError('SQLite INTEGER requires signed int64.')
        return {'type': 'integer', 'value': str(value)}
    if isinstance(value, float): return {'type': 'float', 'value': value}
    if isinstance(value, str): return {'type': 'text', 'value': value}
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {'type': 'blob', 'base64': base64.b64encode(bytes(value)).decode('ascii')}
    raise TypeError('Unsupported SQL parameter: ' + type(value).__name__)


def decode(value: dict):
    kind = value['type']
    if kind == 'null': return None
    if kind == 'integer': return int(value['value'])
    if kind == 'float': return float(value['value'])
    if kind == 'text': return value['value']
    if kind == 'blob': return base64.b64decode(value['base64'])
    raise ValueError('Unexpected libSQL value type.')


def statement(sql, args=()):
    return {'sql': sql, 'args': [encode(x) for x in args], 'want_rows': True}


def result(data):
    rid = data.get('last_insert_rowid')
    return SQLResult([[decode(x) for x in row] for row in data.get('rows', [])],
                     [c['name'] for c in data.get('cols', [])],
                     int(data.get('affected_row_count', 0)),
                     int(rid) if rid is not None else None)


class TursoValidity:
    def __init__(self, url: str, token: str, timeout: float = 15.0):
        parsed = urlparse(url)
        if parsed.scheme not in ('libsql', 'https') or not parsed.hostname:
            raise DatabaseConfigurationError('A libsql:// Turso database URL is required.')
        if parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('', '/'):
            raise DatabaseConfigurationError('Keep authentication only in TURSO_AUTH_TOKEN.')
        self.url = url
        self.endpoint = 'https://' + parsed.netloc + '/v2/pipeline'
        self.token = token
        self.timeout = timeout

    def _pipeline(self, requests):
        body = json.dumps({'requests': requests}, separators=(',', ':'), allow_nan=False).encode()
        req = urllib.request.Request(self.endpoint, data=body, method='POST', headers={
            'Authorization': 'Bearer ' + self.token,
            'Content-Type': 'application/json',
            'User-Agent': 'RailwayValidityBot/1.0',
        })
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                data = json.load(response)
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise ValidityUnavailable('Turso rejected the database token (HTTP %s).' % exc.code) from None
            raise ValidityUnavailable('Turso HTTP error %s; outcome must be reconciled.' % exc.code) from None
        except Exception as exc:
            # Never expose headers, URL credentials, or raw HTTP request logs.
            raise ValidityUnavailable('Turso request failed (%s); outcome must be reconciled.' % type(exc).__name__) from None
        if not isinstance(data.get('results'), list):
            raise ValidityUnavailable('Malformed Turso response.')
        return data['results']

    def query(self, sql, args=()):
        items = self._pipeline([{'type': 'execute', 'stmt': statement(sql, args)}, {'type': 'close'}])
        first = items[0]
        if first.get('type') != 'ok':
            raise CloudStatementError(self._safe_error(first.get('error', {})))
        return result(first['response']['result'])

    def _safe_error(self, error):
        text = str(error.get('message', error.get('code', 'SQL statement failed')))
        return text.replace(self.token, '[REDACTED]').replace(self.url, '[DATABASE]')[:400]

    def atomic(self, statements, *, write=True):
        """Run BEGIN, conditional steps, COMMIT or ROLLBACK in one HTTP call.

        A pipeline of plain execute requests is NOT atomic on failure. Hrana
        conditions prevent COMMIT when any preceding statement failed.
        """
        steps = [{'stmt': statement('BEGIN IMMEDIATE' if write else 'BEGIN')}]
        for sql, args in statements:
            steps.append({'condition': {'type': 'ok', 'step': len(steps)-1},
                          'stmt': statement(sql, args)})
        commit_at = len(steps)
        steps.append({'condition': {'type': 'ok', 'step': commit_at-1},
                      'stmt': statement('COMMIT')})
        steps.append({'condition': {'type': 'not', 'cond': {'type': 'ok', 'step': commit_at}},
                      'stmt': statement('ROLLBACK')})
        responses = self._pipeline([{'type': 'batch', 'batch': {'steps': steps}}, {'type': 'close'}])
        batch = responses[0]
        if batch.get('type') != 'ok':
            raise CloudStatementError(self._safe_error(batch.get('error', {})))
        data = batch['response']['result']
        errors = data.get('step_errors', [])
        for error in errors[:commit_at+1]:
            if error:
                raise CloudStatementError(self._safe_error(error))
        results = data.get('step_results', [])
        if len(results) <= commit_at or results[commit_at] is None:
            raise ValidityUnavailable('Turso batch did not confirm COMMIT.')
        return [result(x) for x in results[1:commit_at]]

    def configure(self):
        if self.query('SELECT 1').rows != [[1]]:
            raise DatabaseConfigurationError('Turso connectivity check failed.')
        names = {r[1] for r in self.query('PRAGMA table_info(subscriptions)').rows}
        required = set(COLUMNS) - {'plan_amount'}
        if not required.issubset(names):
            raise DatabaseConfigurationError('Turso subscriptions schema missing columns: ' + ', '.join(sorted(required-names)))
        if 'plan_amount' not in names:
            self.query('ALTER TABLE subscriptions ADD COLUMN plan_amount REAL NOT NULL DEFAULT 300')
        statements = [
            (f'CREATE TABLE IF NOT EXISTS {META}(singleton INTEGER PRIMARY KEY CHECK(singleton=1), version INTEGER NOT NULL)', ()),
            (f'INSERT OR IGNORE INTO {META} VALUES(1,0)', ()),
            (f'CREATE TABLE IF NOT EXISTS {OPS}(op_id TEXT PRIMARY KEY, payload_hash TEXT NOT NULL, base_version INTEGER NOT NULL, result_version INTEGER NOT NULL, committed_at TEXT NOT NULL)', ()),
            (f'CREATE TABLE IF NOT EXISTS {OWNER}(singleton INTEGER PRIMARY KEY CHECK(singleton=1), installation_id TEXT NOT NULL)', ()),
        ]
        for action in ('INSERT', 'UPDATE', 'DELETE'):
            statements.append((f'CREATE TRIGGER IF NOT EXISTS _railway_validity_{action.lower()} AFTER {action} ON subscriptions BEGIN UPDATE {META} SET version=version+1 WHERE singleton=1; END', ()))
        self.atomic(statements)
        # Check the trigger definitions rather than silently trusting stale names.
        trigger_rows = self.query("SELECT name,sql FROM sqlite_master WHERE type='trigger' AND name LIKE '_railway_validity_%'").rows
        for action in ('insert', 'update', 'delete'):
            matches = [sql for name, sql in trigger_rows if name == '_railway_validity_' + action]
            if len(matches) != 1 or f'UPDATE {META} SET version=version+1' not in matches[0]:
                raise DatabaseConfigurationError('Unexpected validity version trigger. Do not edit internal metadata.')

    def owner(self):
        rows = self.query(f'SELECT installation_id FROM {OWNER} WHERE singleton=1').rows
        return str(rows[0][0]) if rows else None

    def claim(self, installation_id):
        self.atomic([(f'INSERT OR IGNORE INTO {OWNER}(singleton,installation_id) VALUES(1,?)', (installation_id,))])
        if self.owner() != installation_id:
            raise DatabaseConfigurationError('This Turso database is already paired to a different Railway local database. Restore its volume; do not silently seed another copy.')

    def version(self):
        rows = self.query(f'SELECT version FROM {META} WHERE singleton=1').rows
        if not rows: raise DatabaseConfigurationError('Validity metadata is missing.')
        return int(rows[0][0])

    def snapshot(self):
        data = self.atomic([(f'SELECT version FROM {META} WHERE singleton=1', ()),
                            (f'SELECT {COL_SQL} FROM subscriptions ORDER BY id', ())], write=False)
        return int(data[0].rows[0][0]), data[1].rows

    def receipt(self, op_id):
        rows = self.query(f'SELECT payload_hash,result_version FROM {OPS} WHERE op_id=?', (op_id,)).rows
        return rows[0] if rows else None

    def push(self, intent):
        previous = self.receipt(intent['op_id'])
        if previous:
            if previous[0] != intent['digest']:
                raise DatabaseConfigurationError('Validity operation ID was reused with different data.')
            return int(previous[1])
        expected = int(intent['expected_version'])
        # NULL violates NOT NULL when the mirror was stale. The conditional batch
        # then rolls back; it never commits a partially applied entitlement.
        tasks = [(f'INSERT INTO {OPS}(op_id,payload_hash,base_version,result_version,committed_at) '
                  f'VALUES(?,?,CASE WHEN (SELECT version FROM {META} WHERE singleton=1)=? THEN ? ELSE NULL END,0,?)',
                  (intent['op_id'], intent['digest'], expected, expected, datetime.now(timezone.utc).isoformat()))]
        for rid in intent['deleted']:
            tasks.append(('DELETE FROM subscriptions WHERE id=?', (rid,)))
        placeholders = ','.join('?' for _ in COLUMNS)
        updates = ','.join(f'{c}=excluded.{c}' for c in COLUMNS if c != 'id')
        for row in intent['upserts']:
            tasks.append((f'INSERT INTO subscriptions({COL_SQL}) VALUES({placeholders}) ON CONFLICT(id) DO UPDATE SET {updates}', tuple(row)))
        tasks += [(f'UPDATE {OPS} SET result_version=(SELECT version FROM {META} WHERE singleton=1) WHERE op_id=?', (intent['op_id'],)),
                  (f'SELECT result_version FROM {OPS} WHERE op_id=?', (intent['op_id'],))]
        try:
            return int(self.atomic(tasks)[-1].rows[0][0])
        except CloudStatementError as exc:
            receipt = self.receipt(intent['op_id'])
            if receipt:
                if receipt[0] != intent['digest']:
                    raise DatabaseConfigurationError('Validity receipt digest mismatch.') from None
                return int(receipt[1])
            if self.version() != expected:
                raise ValidityConflict('Validity changed in Turso. Refresh and retry this action; no extra days were committed.') from None
            raise exc
