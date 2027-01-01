"""Request-only paid groups. Scope encodes admission, never a billing amount.

The existing 300 scope includes the six-month plans. Negative IDs identify
multiple alternatives in the existing INTEGER registry. No schema migration
or replay of historic payments is needed.
"""
from datetime import datetime, timedelta, timezone

RULES = {
    499: frozenset({499}),
    649: frozenset({649}),
    100: frozenset({100}),
    -1: frozenset({499, 649}),
    -2: frozenset({499, 100}),
    -3: frozenset({649, 100}),
    -4: frozenset({499, 649, 100}),
    -5: frozenset({300, 100}),
}
LABELS = {
    150: '₹150 + Full Combo',
    300: '₹300 Full Combo (₹499 / ₹649 included)',
    499: '₹499 Renewal',
    649: '₹649 New',
    100: '>100 days remaining',
    -1: '₹499 / ₹649',
    -2: '₹499 / >100 days',
    -3: '₹649 / >100 days',
    -4: '₹499 / ₹649 / >100 days',
    -5: 'Full Combo / >100 days',
}
REQUEST_SCOPES = frozenset(RULES) | {300}
ADMISSION_SCOPES = REQUEST_SCOPES | {150}
ORIGINS = {
    'sixmonth_renewal': 499, 'web_admin_plan_activate_renew_499': 499,
    'sixmonth_new': 649, 'web_admin_plan_activate_combo_649': 649,
}
ADJUSTMENTS = frozenset({
    'admin_validity_control', 'admin_adjustvalidity_command', 'admin_custom_validity',
    'admin_validity_button', 'admin_validity_reduction', 'admin_exact_expiry_button',
    'admin_adjustvalidity_confirmed', 'admin_expire_now', 'web_set_validity', 'web_validity_adjust',
})
EXTENSIONS = frozenset({'admin_extend', 'admin_extend_button'})


def parse_scope(args):
    """Return the registry ID for an OR rule, rejecting typos, never broadening."""
    tokens = [str(x).strip() for x in args]
    tokens = ['100' if t == '100+' else t for t in tokens]
    if (not tokens or len(tokens) != len(set(tokens)) or
            not set(tokens) <= {'300', '499', '649', '100'}):
        raise ValueError('Invalid group rule')
    keys = frozenset(map(int, tokens))
    if keys == {300}:
        return 300
    for code, alternatives in RULES.items():
        if alternatives == keys:
            return code
    raise ValueError('300 already includes both six-month plans')


def _utc(raw):
    try:
        value = datetime.fromisoformat(str(raw).replace('Z', '+00:00'))
        return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        return None


def _origin(con, uid, row):
    """Trace only an unbroken admin adjustment/extension of this active row.

    A lapsed or replaced purchase, unrelated payment or ordinary renewal must
    never qualify the new subscription for a six-month-only group.
    """
    # IDs strictly decrease at each step, even after many small admin adjustments.
    while True:
        sid, plan, start_raw, _, source, pid = row
        source = str(source or '').strip()
        if plan != 300:
            return None
        extension = source in EXTENSIONS or source.startswith('admin_bulk_extend_')
        if source not in ADJUSTMENTS and not extension:
            origin = ORIGINS.get(source)
            if not pid:
                return origin
            # The subscription also travels via Turso without payment history.
            # If a local receipt exists, require it to match the same customer.
            payment = con.execute(
                "SELECT user_id,plan_amount,amount,status,validity_state,note "
                "FROM payments WHERE id=?", (pid,)).fetchone()
            if not payment:
                return origin
            owner, tier, amount, status, state, note = payment
            if (owner != uid or tier != 300 or status != 'approved'
                    or state not in ('applied', '', None)):
                return None
            recorded = {'sixmonth_renewal':499, 'sixmonth_new':649}.get(note)
            if recorded and origin and recorded != origin:
                return None
            price = origin or recorded
            if price and amount == price:
                return price
            return None
        if pid:
            return None
        previous = con.execute(
            "SELECT id,plan_amount,start_at,end_at,source,payment_id,status "
            "FROM subscriptions WHERE user_id=? AND id<? AND plan_amount=300 "
            "ORDER BY id DESC LIMIT 1", (uid,sid)).fetchone()
        if not previous:
            return None
        start = _utc(start_raw)
        prior_start, prior_end = _utc(previous[2]), _utc(previous[3])
        if not start or not prior_start or not prior_end or not prior_start <= start < prior_end:
            return None
        if extension or (source == 'web_validity_adjust' and previous[6] == 'extended'):
            if previous[6] != 'extended':
                return None
        elif previous[6] != 'adjusted' or prior_start != start:
            return None
        row = previous[:6]


def entitlements(db, uid, now=None):
    """Resolve one user once per decision. No summing, rounding or cloud writes."""
    uid = int(uid)
    now = datetime.now(timezone.utc) if now is None else _utc(now)
    if uid <= 0 or now is None:
        return frozenset()
    con = db(primary=True)
    try:
        # Block and membership are evaluated together in one local statement.
        rows = con.execute("""
            SELECT id,plan_amount,start_at,end_at,source,payment_id FROM subscriptions
            WHERE user_id=? AND status='active' AND plan_amount IN (150,300)
            AND NOT EXISTS (SELECT 1 FROM blocked_users WHERE user_id=?)
        """, (uid,uid)).fetchall()
        flags = set()
        for row in rows:
            start, end = _utc(row[2]), _utc(row[3])
            if not start or not end or not start <= now < end:
                continue
            flags.add(150)
            if end > now + timedelta(days=100):
                flags.add(100)
            if row[1] == 300:
                flags.add(300)
                origin = _origin(con,uid,row)
                if origin:
                    flags.add(origin)
        return frozenset(flags)
    finally:
        con.close()


def permits(scope, flags):
    if scope in (150, 300):
        return scope in flags
    return bool(RULES.get(scope, frozenset()) & flags)
