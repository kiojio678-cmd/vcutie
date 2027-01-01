# Expired Auto Remove — 36 Hours

Current regular-plan policy:

- ₹150 / ₹300 expiry grace: **36 hours (1.5 days)**.
- After grace, **Access Audit Auto Remove ON** performs guarded automatic removal.
- A fresh validity/subscription check is performed before removal.
- Active Demo, active paid, Admin/Bot and recent-paid protection rules remain in force.
- **Maintenance ON = no access removal.** Eligible users wait for a later audit after Maintenance is OFF.
- Scheduled Access Audit action messages are **Inbox-only**. No direct `ACCESS AUDIT ACTION` alert is pushed.
- Scheduled expired removal approval cards are **disabled**. No Admin approval is required for normal expired auto-removal.
- Full expired details can be read in **Access Audit Inbox**.

Optional Railway variable:

```env
EXPIRED_REMOVAL_GRACE_HOURS=36
```

Existing Access Audit controls remain:

```env
ACCESS_AUDIT_AUTO_ENABLED=1
ACCESS_AUDIT_AUTO_INTERVAL_MINUTES=15
ACCESS_AUDIT_AUTO_REMOVE_ENABLED=1
ACCESS_AUDIT_RECENT_PAID_PROTECT_MINUTES=15
```
