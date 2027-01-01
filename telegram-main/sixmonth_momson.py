"""Indian Masala six-month membership and opt-in Mom Son bonus bookkeeping.

This module has no Telegram client, background threads, filesystem writes or
credentials. The existing bot owns the DB connection and actual invitations.
"""
from datetime import datetime, timedelta, timezone

PLAN = 300                # existing ALL 12 groups entitlement, not a new 649 plan
DAYS = 180
NEW_PRICE = 649
RENEW_PRICE = 499
MIN_LEGACY_DAYS = 120
MODES = {"sixmonth_new": NEW_PRICE, "sixmonth_renewal": RENEW_PRICE}


def aware(value):
    if isinstance(value, datetime):
        value_dt = value
    else:
        value_dt = datetime.fromisoformat(str(value))
    return value_dt.replace(tzinfo=timezone.utc) if value_dt.tzinfo is None else value_dt.astimezone(timezone.utc)


def ensure_schema(connection):
    connection.execute("""CREATE TABLE IF NOT EXISTS momson_bonus_grants(
        user_id INTEGER NOT NULL,
        chat_id INTEGER NOT NULL,
        valid_until TEXT NOT NULL,
        source TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        invite_link TEXT NOT NULL DEFAULT '',
        link_created_at TEXT,
        joined_at TEXT,
        removed_at TEXT,
        last_error TEXT NOT NULL DEFAULT '',
        PRIMARY KEY(user_id,chat_id)
    )""")
    connection.execute("CREATE INDEX IF NOT EXISTS idx_momson_bonus_until ON momson_bonus_grants(status,valid_until)")
    connection.commit()


def target_chat_ids(first, second, forbidden=()):
    """Fail closed if both DISTINCT, extra, valid Telegram supergroup IDs absent."""
    ids = (int(first or 0), int(second or 0))
    blocked = {int(x) for x in forbidden if x}
    if len(set(ids)) != 2 or any(x >= -1000000000 or x in blocked for x in ids):
        return ()
    return ids


def current_full_combo(connection, user_id, now=None):
    now = aware(now or datetime.now(timezone.utc))
    row = connection.execute(
        "SELECT end_at,source FROM subscriptions WHERE user_id=? "
        "AND CAST(plan_amount AS INTEGER)=300 AND status='active' AND end_at>? "
        "ORDER BY end_at DESC,id DESC LIMIT 1",
        (int(user_id), now.isoformat()),
    ).fetchone()
    return (aware(row[0]), str(row[1] or '')) if row else None


def candidate_eligible(connection, user_id, now=None, min_legacy_days=120):
    now = aware(now or datetime.now(timezone.utc))
    info = current_full_combo(connection, user_id, now)
    if not info:
        return None
    expiry, source = info
    # New six-month purchases and renewals retain the bonus for all 180 days,
    # even after remaining time falls below 120 days.
    if source in MODES or source.startswith('sixmonth_'):
        return expiry, source
    if expiry - now >= timedelta(days=int(min_legacy_days)):
        return expiry, 'legacy_120_days'
    return None


def upsert_grants(connection, user_id, chat_ids, expiry, source, now=None):
    now = aware(now or datetime.now(timezone.utc)).isoformat()
    until = aware(expiry).isoformat()
    for chat_id in chat_ids:
        connection.execute("""INSERT INTO momson_bonus_grants(
             user_id,chat_id,valid_until,source,created_at,updated_at,status)
             VALUES(?,?,?,?,?,?,'pending')
             ON CONFLICT(user_id,chat_id) DO UPDATE SET
               valid_until=CASE WHEN excluded.valid_until>valid_until THEN excluded.valid_until ELSE valid_until END,
               updated_at=excluded.updated_at,
               source=excluded.source,
               status=CASE WHEN status IN ('expired','revoked') THEN 'pending' ELSE status END,
               invite_link=CASE WHEN status IN ('expired','revoked') THEN '' ELSE invite_link END,
               link_created_at=CASE WHEN status IN ('expired','revoked') THEN NULL ELSE link_created_at END,
               removed_at=CASE WHEN status IN ('expired','revoked') THEN NULL ELSE removed_at END
        """, (int(user_id), int(chat_id), until, str(source), now, now))
    connection.commit()


def grant_is_live(connection, user_id, chat_id, now=None):
    now = aware(now or datetime.now(timezone.utc))
    row = connection.execute(
        "SELECT valid_until,status FROM momson_bonus_grants WHERE user_id=? AND chat_id=?",
        (int(user_id), int(chat_id)),
    ).fetchone()
    if not row or row[1] in ('revoked','expired') or aware(row[0]) <= now:
        return False
    active = current_full_combo(connection, user_id, now)
    return bool(active and active[0] > now)


def pending_legacy_candidates(connection, now=None, limit=25):
    now = aware(now or datetime.now(timezone.utc))
    cutoff = (now + timedelta(days=MIN_LEGACY_DAYS)).isoformat()
    return [int(r[0]) for r in connection.execute(
        "SELECT DISTINCT s.user_id FROM subscriptions s "
        "WHERE CAST(s.plan_amount AS INTEGER)=300 AND s.status='active' "
        "AND (s.end_at>=? OR s.source IN ('sixmonth_new','sixmonth_renewal')) "
        "AND NOT EXISTS (SELECT 1 FROM momson_bonus_grants g WHERE g.user_id=s.user_id) "
        "ORDER BY s.user_id LIMIT ?", (cutoff, int(limit)),
    ).fetchall()]


def needs_expiry_cleanup(connection, now=None, limit=30):
    now = aware(now or datetime.now(timezone.utc))
    return connection.execute(
        "SELECT g.user_id,g.chat_id,g.invite_link,g.status FROM momson_bonus_grants g "
        "WHERE g.status NOT IN ('expired','revoked') AND (g.valid_until<=? OR "
        "NOT EXISTS(SELECT 1 FROM subscriptions s WHERE s.user_id=g.user_id "
        "AND CAST(s.plan_amount AS INTEGER)=300 AND s.status='active' AND s.end_at>?)) "
        "ORDER BY g.valid_until LIMIT ?", (now.isoformat(),now.isoformat(),int(limit)),
    ).fetchall()
