"""Manual/SSH restore fallback, only while the main service is stopped.

Usage: python restore_backup_cli.py /absolute/path/to/users_backup_....db.bundle.zip
Never use an unverified raw users_backup_*.db file in place of a full bundle.
"""
from __future__ import annotations
import logging
import sys
from pathlib import Path
from dotenv import load_dotenv
from database_backend import DatabaseConfig
from recovery_restore import RecoveryError, restore_bundle

ROOT = Path(__file__).resolve().parent


def main(args=None):
    args = list(sys.argv[1:] if args is None else args)
    if len(args) != 1:
        print('Usage: python restore_backup_cli.py /path/to/users_backup_....db.bundle.zip', file=sys.stderr)
        return 2
    if not args[0].lower().endswith('.db.bundle.zip'):
        print('Only a complete .db.bundle.zip backup is supported.', file=sys.stderr)
        return 2
    load_dotenv(ROOT / '.env')
    try:
        config = DatabaseConfig.from_env(ROOT)
        result = restore_bundle(config, Path(args[0]))
    except RecoveryError as exc:
        print('Restore refused: ' + str(exc), file=sys.stderr)
        return 1
    except Exception:
        logging.exception('Unexpected restore error (no Turso owner reset was attempted)')
        return 1
    print('Verified restore complete. Local DB: ' + str(result.db_file))
    if result.prior_companions:
        print('Prior companion files preserved at: ' + str(result.prior_companions))
    print('Keep the same Turso DB. Start python main.py after the old bot/web have stopped.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
