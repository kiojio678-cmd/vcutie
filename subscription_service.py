"""Shared validity rules for Telegram and the local admin website."""
from datetime import datetime, timedelta, timezone
import os
import sqlite3
from decimal import Decimal, ROUND_HALF_UP


def utc(value):
    d = datetime.fromisoformat(str(value))
    return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)


def validate(plan, days):
    plan, days = int(plan), int(days)
    if plan not in (150, 300): raise ValueError('Plan must be 150 or 300.')
    if not 1 <= days <= 3650: raise ValueError('Days must be between 1 and 3650.')
    return plan, days


def grant_on_connection(c, user_id, plan=300, days=30, payment_id=None,
                        source='manual', admin_id=0, extend=True, replace_other=False):
    """Caller owns BEGIN/COMMIT. No networking until the adapter commits."""
    plan, days = validate(plan, days)
    uid = int(user_id)
    now = datetime.now(timezone.utc)
    if payment_id is not None:
        row = c.execute('SELECT end_at FROM subscriptions WHERE payment_id=? AND user_id=? '
                        'AND CAST(plan_amount AS INTEGER)=? ORDER BY id DESC LIMIT 1',
                        (int(payment_id), uid, plan)).fetchone()
        if row:
            c.execute("UPDATE payments SET validity_state='applied' WHERE id=?", (int(payment_id),))
            return utc(row[0])
    base = now
    active = c.execute("SELECT id,end_at FROM subscriptions WHERE user_id=? AND status='active' "
                       'AND end_at>? AND CAST(plan_amount AS INTEGER)=? ORDER BY end_at DESC LIMIT 1',
                       (uid, now.isoformat(), plan)).fetchone()
    if active and extend: base = max(now, utc(active[1]))
    if replace_other:
        c.execute("UPDATE subscriptions SET status='replaced' WHERE user_id=? AND status='active'", (uid,))
    elif active:
        c.execute("UPDATE subscriptions SET status='extended' WHERE user_id=? AND status='active' AND CAST(plan_amount AS INTEGER)=?", (uid, plan))
    end = base + timedelta(days=days)
    c.execute('INSERT INTO subscriptions(user_id,payment_id,start_at,end_at,status,source,created_by,plan_amount) '
              "VALUES(?,?,?,?,'active',?,?,?)",
              (uid, payment_id, now.isoformat(), end.isoformat(), source, admin_id, plan))
    if payment_id is not None:
        c.execute("UPDATE payments SET validity_state='applied' WHERE id=?", (int(payment_id),))
    return end


def grant(router, user_id, plan=300, days=30, payment_id=None, source='manual',
          admin_id=0, extend=True, replace_other=False):
    validate(plan, days)
    # Money verification and entitlement fulfilment are distinct states. This
    # pending flag survives a failed cloud call; it is not an instruction to pay again.
    if payment_id is not None:
        c = router.connect()
        try:
            c.execute("UPDATE payments SET validity_state='pending' WHERE id=? AND validity_state<>'applied'", (int(payment_id),))
            c.commit()
        finally: c.close()
    router.sync_for_write()
    c = router.connect()
    try:
        c.execute('BEGIN IMMEDIATE')
        end = grant_on_connection(c, user_id, plan, days, payment_id, source,
                                  admin_id, extend, replace_other)
        c.commit()
        return end
    finally: c.close()


def approve_web_payment(router, pid, admin_id=0, days=None):
    """Atomically approve a direct purchase and grant validity; safely repeatable.

    Code-purchase and special renewal-price workflows retain their existing
    Telegram-admin path, rather than guessing their business rules in the website.
    """
    router.sync_for_write()
    c = router.connect()
    try:
        c.execute('BEGIN IMMEDIATE')
        p = c.execute('SELECT user_id,amount,plan_amount,status,note,validity_state FROM payments WHERE id=?', (int(pid),)).fetchone()
        if not p: raise ValueError('Payment not found.')
        if p[3] == 'rejected': raise ValueError('Rejected payment must be reviewed explicitly; it cannot be silently approved.')
        if p[4] in ('code', 'renewal_code', 'renewal'):
            raise ValueError('Use the Telegram admin payment card for this code/renewal-price workflow. No payment was changed here.')
        if p[3] == 'approved' and p[5] == 'applied':
            row = c.execute('SELECT end_at FROM subscriptions WHERE payment_id=? ORDER BY id DESC LIMIT 1', (int(pid),)).fetchone()
            if not row: raise ValueError('Payment fulfilment needs manual reconciliation.')
            c.rollback(); return utc(row[0])
        plan = int(p[2] or p[1] or 300)
        validate(plan, int(days or os.getenv('PREMIUM_DAYS','30')))
        if str(p[4] or 'direct') not in ('direct','manual'):
            raise ValueError('Use the Telegram admin payment card for this special payment workflow.')
        if Decimal(str(p[1] or 0)) < Decimal(plan):
            raise ValueError('Partial payment: use the Telegram money-ledger approval, not direct purchase approval.')
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='money_cases'").fetchone():
            case=c.execute("SELECT 1 FROM money_cases WHERE user_id=? AND purpose_key=? AND status='open' LIMIT 1",(int(p[0]),f'purchase_{plan}')).fetchone()
            if case:raise ValueError('An open money balance exists. Use the Telegram money-ledger payment card.')
        end = grant_on_connection(c, int(p[0]), plan, int(days or os.getenv('PREMIUM_DAYS','30')),
                                  int(pid), 'web_payment_approved', int(admin_id), True, False)
        c.execute("UPDATE payments SET status='approved',reviewed_at=?,reviewed_by=?,validity_state='applied' WHERE id=?",
                  (datetime.now(timezone.utc).isoformat(), int(admin_id), int(pid)))
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='money_transactions'").fetchone():
            details=c.execute('SELECT reference,screenshot_file_id FROM payments WHERE id=?',(int(pid),)).fetchone()
            paise=int((Decimal(str(p[1]))*100).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
            c.execute("INSERT OR IGNORE INTO money_transactions(user_id,amount_paise,purpose_key,case_id,plan_amount,source,reference,payment_id,screenshot_file_id,applied_paise,unapplied_paise,status,created_at,created_by,note,dedupe_key) VALUES(?,?,?,NULL,?,?,?,?,?,?,0,'recorded',?,?,?,?)",(int(p[0]),paise,f'purchase_{plan}',plan,'web_payment_approved',str(details[0] or ''),int(pid),str(details[1] or ''),paise,datetime.now(timezone.utc).isoformat(),int(admin_id),'Direct purchase approved on web',f'payment:{int(pid)}'))
        c.commit()
        return end
    finally: c.close()
