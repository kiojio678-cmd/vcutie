"""Read-only Turso connectivity/schema preflight (NOT a native replication test).

Run: python turso_smoke_test.py
Reads environment credentials; never displays them. No mutations, pairing, local
file replacement or bot operations. The old destructive smoke-test CLI is removed.
"""
import os
import sys
from dotenv import load_dotenv
from turso_validity import TursoValidity, COLUMNS

def main():
    load_dotenv()
    url=os.getenv('TURSO_DATABASE_URL','').strip()
    token=os.getenv('TURSO_AUTH_TOKEN','').strip()
    if not url or not token:
        print('Missing TURSO_DATABASE_URL / TURSO_AUTH_TOKEN.',file=sys.stderr);return 2
    try:
        client=TursoValidity(url,token)
        if client.query('SELECT 1').rows != [[1]]:raise RuntimeError('Connectivity check did not return 1.')
        names={row[1] for row in client.query('PRAGMA table_info(subscriptions)').rows}
        missing=set(COLUMNS)-names
        if missing:
            print('Missing subscription columns: '+', '.join(sorted(missing)),file=sys.stderr);return 2
        user_columns={row[1] for row in client.query('PRAGMA table_info(users)').rows}
        if 'user_id' not in user_columns:raise RuntimeError('users.user_id is missing.')
        counts=client.query('SELECT COUNT(*) FROM users').rows[0][0]
        print('Read-only connection/schema check passed. User rows:',counts)
        print('No data was changed. This does not validate import, runtime or deployment.')
        return 0
    except Exception as exc:
        print('Read-only preflight failed ('+type(exc).__name__+'). Check URL/token/schema privately.',file=sys.stderr);return 1

if __name__=='__main__':raise SystemExit(main())
