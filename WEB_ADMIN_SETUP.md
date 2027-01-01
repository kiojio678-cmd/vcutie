# Admin website: same Railway service, same local database

This replaces the old two-independent-services setup. Run `python main.py` in ONE
service with a persistent volume. The supervisor starts the bot and, only after
its strict DB/schema/Telegram initialization, starts Gunicorn (one worker, four
threads). Both child processes share the same local SQLite path and journal.
The website does not use a second cloud-routed DB and is not a separate API client.

Set in that service:

```dotenv
WEB_ADMIN_ENABLED=1
ADMIN_WEB_USERNAME=your_username
ADMIN_WEB_PASSWORD=YOUR_LONG_RANDOM_PASSWORD
ADMIN_WEB_SECRET=YOUR_RANDOM_SECRET_AT_LEAST_32_CHARACTERS
```

Password: minimum 10 characters; choose substantially stronger than that minimum.
Secret: at least 32 random characters. Generate locally, not in a public chat.
Use the same service's existing Turso, volume, BOT_TOKEN and ADMIN_CHAT_ID variables.
Do not commit a real `.env`. With `WEB_ADMIN_ENABLED=0`, no website starts.

Create a Railway HTTPS domain for this service; open `/login`. Secure cookies
require HTTPS, so a plain HTTP local-browser test is not equivalent. `/healthz`
reports local DB availability, not proof of a currently reachable Turso server.
The logged-in header shows last confirmed validity sync and pending reconciliation.
Use **Sync Validity Now** or the bot's `/dbsync` for a manual check.

## Actions and limits

- Local: user search/details, notes/VIP, block/unblock, settings, support-close,
  redeem-code creation/cancel, reports/CSV, activity logs, broadcast scheduling.
- Grant/renew/revoke: shared entitlement service; subscription is committed in
  Turso first. Same-plan renewal extends remaining validity. Grant replaces other
  active entitlements. Validate a change on one test user before bulk actions.
- Direct full-price payment approval: updates local approval + local ledger and
  cloud entitlement with durable recovery. Repeating the same payment does not
  add days twice.
- Special renewal prices, code-purchase payments and partial/open-balance cases:
  use the existing Telegram admin payment card. Web approval refuses them rather
  than bypassing the business rules. An already-approved payment is not silently
  converted into a rejection/refund.
- Web demo reset requires one user ID and queues a local action. Bot processes it
  and cancels that user's timer; bulk reset remains in Telegram.
- Broadcast schedules are discovered by the bot while it runs. Supply an ISO time
  with timezone (for example `2026-09-20T18:00:00+05:30`), or leave blank for now.
- Revoke changes validity; it is NOT an immediate Telegram group kick. Membership
  removal/recovery, sophisticated money operations and most support replies retain
  their Telegram workflows. Some website modules are read-only views.

Auth is password-session based, with CSRF checks, login throttling, secure/HttpOnly/
SameSite cookies and basic security headers. This is not 2FA, role-based multi-admin
access, or a security-audited product. Restrict access and use a strong unique
password. The reverse-proxy setting trusts one proxy hop (Railway's front proxy).

Do not run the old admin website against the old Turso tables alongside this site:
its edits would diverge from local data. Do not give the web its own separate volume.

## Added web controls: Validity, Access & Groups, Add by User ID

The web sidebar now includes three controls that mirror the Telegram admin center:

- **Validity Control**: search one Telegram user ID, view current Turso-backed plan/expiry, add or reduce days, set an exact expiry date, revoke active validity, and review recent validity/renewal history. Validity writes are confirmed through the existing Turso-authoritative subscription router before success is shown.
- **Access & Groups**: view the registered paid-chat registry, queue a new ₹150 or ₹300 access chat for Telegram-side verification, disable non-core registry entries, and queue a live access check/fix for one paid user.
- **Add by User ID**: queue ₹150 bundle, ₹300 full bundle, or one selected registered group for one numeric Telegram user ID. The bot process executes Telegram actions. This feature does **not** grant payment or Premium validity.

The Gunicorn web process never directly calls Telegram membership APIs for these controls. It stores a durable `web_local_actions` request in the shared Railway-local database; the bot's `local_web_actions` job processes it every few seconds and records the result. Keep bot and web in the same Railway service/volume as described above.

## Join-request Follow-up Center

The new bulk Follow-up Center is intentionally in the Telegram Admin `/panel` so Telegram delivery stays in the bot worker process. The existing web Admin Panel features remain unchanged. Use `/followup` or the **💬 Follow-up Center** button in `/panel` for Join Request / Bot Users audience controls.
