# Validation - Railway local / Turso validity build

## Result

**76 offline tests passed**, run with Python 3.13.5. See `TEST_REPORT.txt` for the
individual test names and command. Python compilation passed for all delivered
source/test files. The original 118 literal slash-command registrations and 241
literal callback-button values remain present. This is a source-inventory check,
not proof that every legacy interaction was exercised. All three supplied payment
QR images are byte-for-byte unchanged.

## What was tested

`tests/test_access_audit_auto.py` (6): Access Audit default/schedule checks, Demo and recent-paid protection, guarded auto-removal behavior, runtime Admin ON/OFF blocking, persistent toggle routing, and manual audit entrypoint safety.

`tests/test_validity_local.py` (31): real independent SQLite files represent cloud
and local stores; the adapter's actual SQL/conditional batch/codec logic is run by
a simulated libSQL HTTP endpoint. Covers full one-time seed, local reads/writes,
subscriptions-only pulls, cloud-first visibility, rollback, optimistic conflicts,
lost cloud acknowledgement, durable mixed-transaction recovery, local commit and
post-commit acknowledgement failure, CTE authorization, int64 IDs, blob journal
replay, no-op transactions, offline backups and paired-volume loss protection.

`tests/test_bot_local_integration.py` (20): the actual large bot file is imported
with minimal Telegram class stubs. Its full schema upgrades and selected business
functions execute against the new adapter and full original schema. Covers local
user/demo writes during outage, plan reads, grant/retry/extend/revoke, direct web
payment transactions, same-file bot/web views, backups and route inventory.

`tests/test_web_and_recovery.py` (19): actual website route SQL and real Jinja
rendering under minimal Flask/Werkzeug stubs, plus real bot recovery/service
functions with Telegram calls mocked. Covers the GET view query paths, local
queued demo reset, partial-payment rejection, local accounting deduplication,
stale demo timers, cloud-unavailable removal deferral, essential startup recovery,
redeem/renewal-code retries, basic auth/CSRF function behavior, credential redaction,
broadcast input validation and CSV formula escaping.

## NOT tested / not claimed

- No real Turso database or account was read or changed during preparation.
- No real native libSQL seed/import or real HTTP server transaction was executed.
- No real Telegram/Gmail calls, Telegram polling, group removal or payment occurred.
- Flask, Werkzeug, Gunicorn and python-telegram-bot were NOT installed in the
  preparation runtime; package installation could not reach the network. The
  web test stubs do not validate HTTP routing, proxy headers, browser sessions,
  cookies, real Flask error dispatch or Gunicorn startup.
- No Railway deployment, volume restore, multi-process stress test or load/latency
  benchmark was run. No sub-second reply or 30-second outage-bound guarantee.
- No complete regression certification of the 22,000+ line legacy bot, external
  integration, every command, or every money/renewal workflow.
- Payment/code idempotency is scoped to stable payment/code IDs. A manually repeated
  grant/extend without a payment ID is a NEW admin instruction; inspect validity
  after a timeout rather than clicking again blindly.
- A cloud outage with a pending ambiguous validity operation temporarily blocks
  new local writes to preserve deterministic recovery. This is not fully offline
  writable operation in that exceptional state.
- Four daily backups are local bundles with attempted Telegram admin delivery,
  not four daily full-data uploads into Turso. Delivery and off-volume retention
  must be verified in the deployment.

## How to run offline tests

Install `requirements.txt` in a clean Python 3.13 environment, then:

```sh
python -m unittest discover -s tests -v
python -m compileall -q .
```

The test HTTP implementation is deliberately isolated in tests. Production code
uses real HTTPS for validity and native libSQL only for initial import.

## Acceptance before live use

Use a controlled test account and isolated old-data copy first. Verify native
initial import, strict startup, HTTP batch commits, HTTPS web login and CSRF,
normal /start response, demo timer across restart, a same-payment retry, a renewal
code, pending-operation recovery, manual validity, current paid-member protection,
and a restore from the complete local DB+journal+identity bundle. Preserve the old
cloud and volume backup; do not test destructive group removal on real subscribers.


## Join Request Personal-DM validation
- Offline tests cover persistent Start/Stop state, same-run dedupe, and a fresh-run resend of the same pending requester.
- The workflow contains no join-request approve/reject call.
- Live Telegram MTProto enumeration and personal-account delivery were not executed in the test environment; validate with one real pending test account after deploy.

## Join Request / Follow-up validation (2026-09-15)

Additional offline tests cover:
- Indian Masala personal-DM content + bot campaign deep link.
- Forwarded deep links do not create a verified join-request lead.
- Request Demo uses Main Demo when Main Demo was unused.
- Exactly one request bonus Demo is available after Main Demo is completed.
- Follow-up dedupe and per-day automatic counter.
- Join-request lead mirror to the cloud test database, including repeated-DM count/latest run id.
- Worker/app restart run generation: all still-pending users become eligible again, while duplicate sends stay blocked inside the same run.

Full offline suite before the Admin runtime switch patch: **74 tests passed** after the Access Audit auto-removal update.

Source-inventory comparison against the exact input full ZIP used for this patch:
- Registered bot commands: 122 before; 122 after; missing: 0.
- Literal callback values: 252 before; 253 after; missing: 0.
- Scheduled literal job names: 20 before; 20 after; missing: 0.
- Added callback only: `ab_joinreqdm_restart` for **🔁 Restart From Beginning**.
- No previous command, callback, or scheduled job literal was removed.

These are offline/stub tests. Real Telegram personal-session delivery, real FloodWait behavior, and live Turso cloud mirror writes must still be verified with one controlled join-request test user before bulk use.

## Guarded Access Audit auto-removal update (2026-09-18)

- Access Audit runs every 15 minutes even in Lite Cloud mode.
- Clear no-record, revoked/cancelled, wrong-plan and expiry +7d cases can be removed automatically after live/final re-checks.
- Active 7-minute Demo users are protected.
- Correct-plan active paid users are protected.
- Newly approved paid users have a 15-minute sync-protection window.
- Expired paid users remain protected for the existing +7-day grace.
- Admin/Bot users are skipped and ambiguous review-only records are not auto-removed.
- 4 new offline tests specifically exercise schedule/defaults, Demo/recent-paid classification protection, clear unauthorized auto-removal, and guarded manual entrypoints.
- Full suite result for that patch: **74/74 passed**.

A live Telegram removal was not executed during preparation. The bot still requires Telegram Admin permission to ban/remove members in each audited group/channel.

## Admin-controlled 15-minute Auto Remove switch (2026-09-18)

- Added a persistent Telegram Admin switch under **Access & Groups** and the Access Audit action keyboard.
- **OFF**: the 15-minute Access Audit still scans, reconciles and stores reports, but unattended automatic removal is blocked.
- **ON**: guarded automatic removal is enabled for eligible cases only; live Telegram membership plus final subscription/protection re-check still run before removal.
- The switch is stored in `bot_settings` and survives Railway restarts/deploys. `ACCESS_AUDIT_AUTO_REMOVE_ENABLED` remains the first-install/default value.
- If Admin turns the switch OFF while an audit is already running, a second live switch check immediately before destructive removal prevents a later kick in that run.
- Explicit Admin Confirm Remove / Clean actions remain available because they are manual Admin actions, not unattended 15-minute removal.
- Existing protections remain unchanged: active 7-minute Demo, active paid, Admin/Bot, recent-paid 15-minute sync window, and expired +7-day grace.
- Exact source-inventory comparison against the input ZIP: commands **122 → 122**, literal callbacks **253 → 253**, scheduled literal job names **21 → 21**; missing previous items: **0**.
- Full offline suite after this patch: **76/76 passed** plus `python -m compileall -q .`.

No live Telegram member was removed while preparing this patch.


## 2026-09-29 — Separate BBC / Album Lifetime Plan Family

Added a second, isolated plan family without changing the existing ₹150 / ₹300 validity system.

- ₹275 Album Lifetime -> `-1004242344769`
- ₹399 BBC Lifetime -> `-1004305251087`
- ₹550 BBC + Album Lifetime -> both chats
- Fixed user-provided QR images are packaged per plan.
- Lifetime payment/access tables are separate from `subscriptions`.
- Lifetime has no expiry/renewal.
- Lifetime join requests are authorized from separate entitlements.
- Lifetime records mirror to Turso; Railway remains the working DB.
- Dedicated Telegram Admin center + commands + Web Admin page added.
- Regular Access Audit excludes Lifetime chats so ₹150/₹300 logic cannot reinterpret them.

Verification completed on this package: **83/83 offline unit/integration tests passed**, and both Python entry files compile successfully. Live Telegram payment/invite/removal operations were not executed as part of offline validation.

## 2026-10-03 — 36-hour expired auto-removal + inbox-only admin reporting

- Regular ₹150/₹300 expired customers now receive **36 hours (1.5 days)** grace instead of 7 days.
- After grace, **Access Audit Auto Remove ON** can remove eligible expired regular-plan access automatically after current-validity and membership re-checks; no separate Admin approval click is required.
- **Maintenance mode is a hard removal pause** for this expired/access-audit removal path. Eligible users remain in place until Maintenance is OFF and a later audit re-checks them.
- Scheduled `🚨 ACCESS AUDIT ACTION` direct Admin alerts are disabled. Every scheduled audit report/result is stored in **Access Audit Inbox** instead.
- Scheduled `🛂 EXPIRED MEMBER REMOVAL APPROVAL` direct cards are disabled. Expired eligible user details (plan, start, expiry, overdue, tracked groups) appear in Access Audit Inbox reports.
- Existing manual removal controls remain only as fallback/admin tools; normal expired removal no longer depends on them.
- `EXPIRED_REMOVAL_GRACE_HOURS=36` is the new default and can be explicitly set in Railway Variables.
- Offline suite after this change: **108/108 tests passed** and `python -m compileall -q .` passed.
- Source inventory against the input ZIP: **127 commands -> 127**, **262 literal callbacks -> 262**, **22 scheduled literal job names -> 22**; no previous item missing.
- No live Telegram member was removed during offline validation. Test with a controlled expired account before relying on production removal.
