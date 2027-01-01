## NEW: Fast Local FIRST -> Turso NEXT

See `LOCAL_FIRST_TURSO_SYNC_MARATHI.md`. All normal writes are immediately local; with `LOCAL_FIRST_VALIDITY_ENABLED=1`, 150/300 subscription changes are also local-first and backed by a durable FIFO Turso outbox. Selected user/payment/demo/membership rows mirror asynchronously into `_railway_local_row_mirror` (NOT the legacy Turso user/payment tables). Keep the Railway volume and backups. Admin `/dbstatus` shows queue sizes.

# Railway Local Bot + Turso Validity

**This archive replaces the earlier all-writes-to-Turso build.** It is a code
package, not a database backup. No live account has been accessed or deployed by
its preparation.

## Main Channel: Backup join button and no private broadcast (CURRENT)

Use Admin Panel -> Broadcast -> **Post to Main Channel** to post **only** to the
channel, with `FREE DEMO`, `GET PREMIUM`, `JOIN THE BACKUP CHANNEL`, the
Website purchase button and Language button. To prevent private DMs caused by
the separate channel-post listener, configure `MAIN_CHANNEL_AUTO_BROADCAST_ENABLED=0`.
The Admin Panel will refuse to publish while that flag is ON.

`MAIN_CHANNEL_BACKUP_LINK` overrides the existing `BACKUP_GROUP_LINK` for that
button. Without either, the channel button uses the earlier user-supplied invite
`https://t.me/+9J1w-n0eolk5MzZh`. Verify it points to the correct **backup**
channel and change the ENV if needed. Set `DAILY_CONTENT_UPDATE_ENABLED=0` if you
also want to disable the separate scheduled daily update DM.

Manual, confirmed `/broadcastallusers` remains available separately. See
`MAIN_CHANNEL_BACKUP_BUTTON_MARATHI.md` for Marathi steps. Existing files
named `MAIN_CHANNEL_*BROADCAST*DEPLOY.txt` document OLDER workflows; **do not
use their auto-broadcast ON instructions for this channel-only requirement**.

## Backup Channel: new-user-only PERSONAL one-time links (2026-10-16)

When `BACKUP_CHANNEL_ONE_TIME_LINKS=1`, a new `/start` user who is NOT already
in the backup channel gets a distinct Bot-API-created invite link valid for
`BACKUP_CHANNEL_INVITE_TTL_SECONDS` (default 900 seconds). The link is created
with `member_limit=1` and revoked after its join is observed or membership is
confirmed by the pending-user poll. This is necessary because Telegram's
`member_limit=1` counts **simultaneous members**, not permanent redemptions.
Old users from the persistent legacy snapshot bypass the join gate. New Indian
Masala users use the same gate. Neither posting to the Main Channel nor joining
the Backup Channel causes an automatic broadcast to the database.

The Main Channel public button still uses a STATIC shared channel URL; one
public post cannot display a unique one-time link to each viewer. The personal
one-time URL is generated only inside the new user's private bot conversation.
See `BACKUP_ONE_TIME_PERSONAL_LINKS_MARATHI.md`.

## What runs where

| Data / work | Authority after cutover |
| --- | --- |
| Users, demos, timers, payment submissions/history, money ledger, redeem codes, support, broadcasts, settings, admin activity | Writable Railway SQLite on a persistent volume |
| Paid subscription / entitlement: plan, start, end, active/revoked status | Turso `subscriptions`; a local mirror is used for normal reads |
| Python processing, Telegram messages/removal, website | Railway |

At the first installation, the existing Turso database is copied **once** to a
new writable local file. Later restarts NEVER replace local payment/demo records
with the old cloud copy. Every 30 seconds the bot attempts a subscriptions-only
refresh. Ordinary writes, including admin writes, do not go to Turso.

A validity change commits to Turso before it is visible locally or reported as
successful. Interrupted cloud/local commits are reconciled using a durable local
intent and a cloud operation receipt. This is not a distributed ACID transaction.
When an operation has an unknown outcome, new local writes pause until it is
reconciled; reads remain available. Do not delete its journal or pay/approve twice.

**पूर्ण code upload करा. Start Command आता `python main.py` आहे. Bot आणि website
एकाच Railway service/volumeवर चालतात. जुनी वेगळी Admin Web service बंद ठेवा.**

### Recovering an already paired Turso with missing Railway volume (NEW)

If the configured local Railway database is missing but Turso still carries an
installation owner, `main.py` now starts **only a password-protected recovery
portal** on the Railway HTTPS domain. The Telegram bot, payment/demo jobs and
regular web application stay completely OFF. Sign in with the configured
`ADMIN_WEB_USERNAME` / `ADMIN_WEB_PASSWORD`, then upload a complete matching
`users_backup_*.db.bundle.zip` (local SQLite database + validity journal +
identity). Files and their Turso owner are verified before the old pairing is
reused. A successful restore automatically hands off to normal bot+web startup.

The portal does **not** reset the Turso owner, make up a new identity, or import
potentially stale Turso payment/demo history into a new installation. If no
matching backup exists, you need a separate, deliberate migration. Read
`RECOVERY_PORTAL_MARATHI.md` for the exact instructions and caveats. Set
`RECOVERY_PORTAL_ENABLED=0` if you explicitly want to disable the recovery UI.


## Deploy

Read **TURSO_SETUP.md** before switching a live service. Back up the current cloud
and volume, then stop the old bot AND old admin website. Do not let old versions
keep writing during import or after cutover.

Upload the contents of this folder to the repository root. Attach a persistent
volume; keep its existing mount path. Set the variables in `env_example_final.txt`
using your real values. Example storage configuration for an existing `/data`
mount:

```dotenv
DATABASE_BACKEND=turso
BOT_DATA_DIR=/data
RAILWAY_LOCAL_DB=/data/railway_local.db
TURSO_SYNC_INTERVAL=30
TURSO_ALLOW_EMPTY_DATABASE=0
LITE_CLOUD_MODE=1
ACCESS_AUDIT_AUTO_ENABLED=1
ACCESS_AUDIT_AUTO_INTERVAL_MINUTES=15
ACCESS_AUDIT_AUTO_REMOVE_ENABLED=1
ACCESS_AUDIT_RECENT_PAID_PROTECT_MINUTES=15
WEB_ADMIN_ENABLED=1
```

Keep `BOT_TOKEN`, `ADMIN_CHAT_ID`, group IDs and payment settings. Put the existing
Turso URL + read/write token and web username/password/secret in this SAME service.
Never paste secrets into source control or chat. Use a NEW local filename, not
`users.db` or `users_turso_replica.db`.

**Start command:** `python main.py`

`main.py` starts the bot, waits for strict Turso checks + schema + Telegram
initialization, then starts one Gunicorn web worker. The bot and web use the same
local database. Generate a public HTTPS domain for this service to open the
website. `WEB_ADMIN_ENABLED=0` runs the bot without a website.


## Access Audit automatic removal

Access Audit runs every 15 minutes even when `LITE_CLOUD_MODE=1`. The Admin can control unattended removal directly from **Admin Panel → Access & Groups → 15m Auto Remove**. The switch is stored in `bot_settings`, so it survives Railway restarts/deploys. **OFF** keeps the 15-minute audit/inbox running but blocks unattended automatic removal; explicit Admin Confirm Remove/Clean buttons remain manual tools. **ON** allows only guarded eligible removals after a live Telegram check and a final subscription/protection re-check. Active paid customers, active 7-minute Demo users, Admin/Bot accounts, expired paid users still inside the +7-day grace, and newly approved payments inside the 15-minute sync-protection window remain protected.

## Backups are separate from validity sync

At 00:00, 06:00, 12:00 and 18:00 **Asia/Kolkata**, the bot creates a local restore
bundle and attempts to send it to the configured Telegram admin. The bundle
contains the local DB, pending-validity journal, and installation identity. Keep
these together. Default local retention: 28 bundles. Configure independent Railway
volume backups as well and verify the Telegram backup actually arrived.

**This version does NOT upload full demo/activity/payment data to Turso four times
per day.** Turso is used for live validity only; the four daily jobs are backups.
The old non-validity rows already in Turso remain untouched, but become historical
rather than a current copy of Railway. Losing the Railway volume without a usable
backup can lose local payment/demo history; current validity alone cannot recover it.

## Included website scope

Existing dashboards and user/payment/demo/support/redeem/broadcast/member/ledger/
settings/log/export pages are retained. Direct full-price purchase approval and
Grant/Renew/Revoke use the shared entitlement service. **Special renewal pricing,
code-purchase approval and partial/open-balance payments use the Telegram admin
workflow**, not the simplified website approval button. The website reports this
rather than applying the wrong rule. Some existing website modules are views,
not full replacements for their Telegram workflows.

Website demo reset is queued locally so the bot cancels its timer too. Broadcast
schedules created on the website are discovered by the bot. Group membership
changes still need Telegram-side actions; web Revoke does not itself kick members.

## Checks after deployment

Run `/dbstatus`, `/dbsync`, then test `/start`, one demo, one controlled payment,
renewal, revoke and restart with a TEST user. Confirm payment/demo data stays local
and validity reaches Turso. Do not bulk-remove real members as the first test.

See **VALIDATION.md** and **TEST_REPORT.txt** for offline test results and limits.
No real Turso SDK/cloud, Telegram polling, Flask/Gunicorn server or Railway deployment
was run during preparation; these remain deployment acceptance tests.


## Join Request Personal-DM button
- Admin panel now has **📨 Join Request DM**.
- Target defaults to `-1003913703210`.
- Start enables a persistent Railway-local background worker; it resumes after bot restart until Stop is pressed. **Every Start, Restart From Beginning, or app/Railway restart creates a fresh DM run.**
- The worker reads **pending** Telegram join requests with the personal account and sends the configured Marathi welcome message **at most once per User ID across ALL runs/restarts**. Existing successful history is kept. Previously-messaged users are not recontacted automatically.
- It does **not approve or reject** join requests.
- Minimum delay is 3 seconds between message attempts. Telegram FloodWait/PeerFlood is respected; the worker pauses instead of trying to bypass limits.
- Requires `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `PERSONAL_SESSION`, and the personal account must be an Admin in the target group.
- While the worker is ON, **🔁 Restart From Beginning** starts a new run immediately without deleting old history. Backup commands: `/joinreqdmstatus`, `/joinreqdmstart`, `/joinreqdmstop`.

## Join Request Demo + Follow-up Center (2026-09-15)

This build preserves the previous bot/admin/web features and adds an Indian Masala join-request lead flow for `-1003913703210`.

- Personal account background worker **only reads pending join requests and sends a private message**; it does not approve/reject them.
- The default personal DM identifies the sender as the Indian Masala Main Group admin, includes the Main Group link, and sends the user to `https://t.me/<BOT_USERNAME>?start=indianmasala_demo`.
- The campaign deep link is verified against a real pending-request record. A forwarded link does not grant the special bonus Demo.
- If the verified request user never completed Main Demo, the request Demo becomes the normal Main Demo.
- If Main Demo was already completed, the verified request user gets **one** additional `join_request_bonus` Demo. A second bonus is not granted automatically.
- After a completed Demo, the bot schedules a 30-minute follow-up. Automatic follow-ups are capped at 2 per user per IST day. Daily Demo follow-up campaigns run at 11:00 and 19:00 IST and skip active-paid/blocked users.
- `/panel` now includes **💬 Follow-up Center** with separate audiences:
  - Join Request • All
  - Join Request • Demo Completed
  - Bot Users • All
  - Bot Users • Demo Completed
- `/followup` opens the same center; `/followup join_all|join_demo|bot_all|bot_demo` opens an audience preview.
- Follow-up campaigns have preview/count, send, stop, and history. One campaign deduplicates each user.
- Join-request lead and join-request follow-up audit data is kept in Railway local DB and mirrored to Turso in dedicated `join_request_leads` / `join_request_followup_events` tables. The mirror also stores successful personal-DM count, latest DM time, and latest run id. Paid validity remains the only entitlement authority in Turso.

Telegram flood/privacy restrictions still apply to personal-account messages. The welcome DM worker uses **at least 10 seconds between attempts**, pauses on FloodWait / PeerFlood, and only addresses current pending requesters, not all group members. Telegram does not promise unlimited outreach.

### Join-request DM auto-start
`JOIN_REQUEST_DM_AUTO_START=1` enables boot-time scanning if PERSONAL_SESSION is ready. **Existing successful DM history is never reset by a new run**, and recipients with a previous send are skipped. `Stop Background DM` stops the current process; a later Railway restart can re-enable it while AUTO_START=1, so set the ENV to `0` if you want it to stay OFF through restarts. An interrupted/unconfirmed DM remains `sending` and is **not blindly resent**. Access: Admin → Paid Members → Join Request • Auto DM → Preview / Stop / Start. See `JOIN_REQUEST_AUTO_10S_MARATHI.md`.

## Separate BBC / Album Lifetime plans

This build keeps the original ₹150 / ₹300 30-day subscription family unchanged. A second, isolated Lifetime family is added:

- ₹275 Album Premium -> Album group only -> Lifetime
- ₹399 BBC Premium -> BBC group only -> Lifetime
- ₹550 BBC + Album Combo -> both groups -> Lifetime

The Lifetime family uses separate QR files, `lifetime_payments` and `lifetime_entitlements` tables, separate Admin controls, and no expiry/renewal logic. It does not write ₹275/₹399/₹550 into the existing `subscriptions` table. Lifetime access is mirrored to Turso for recovery/audit while Railway remains the working database.


## User Website / Telegram ID
- User opens `🌐 माझे Account / Website` inside the Telegram bot.
- The site validates Telegram Mini App `initData` with `BOT_TOKEN` and uses the signed `user.id`; it does **not** trust a typed/query-string User ID.
- `/portal` shows that user's Demo, regular ₹150/₹300 validity, separate BBC/Album Lifetime entitlements, and recent payment states.
- Regular and Lifetime plan intents remain in separate database families.
- Set `USER_WEB_URL=https://YOUR-RAILWAY-DOMAIN/portal/open`.

## User Website — No Manual Login
The user-facing Mini App has no username/password/OTP or manual User ID login. Users open it from the bot's WebApp button; signed Telegram `initData` is verified silently and the signed Telegram User ID selects that user's records. The page is deliberately limited to user features only (Demo status, Premium status, separated Regular/Lifetime plans, fixed plan QR, and Bot link). Admin controls remain only in the admin interface.


## Separate signed User Website

A normal HTTPS `/user/open` site is now the primary user website. The bot creates a short-lived HMAC-signed Telegram-ID link, so the user does not type a login, OTP or User ID and the site does not depend on Telegram Mini App `initData`. Configure `USER_SITE_BASE_URL` and `USER_SITE_SECRET`; see `USER_SITE_SETUP.md`.


### User-site secret fallback
`USER_SITE_SECRET` is optional in this build. If it is missing or shorter than 32 characters, the app derives a stable HMAC signing key from the existing `BOT_TOKEN` using SHA-256. The bot token itself is never placed in user URLs or pages. You may still set a dedicated 32+ character `USER_SITE_SECRET` if preferred.


## Dedicated User Domain
Set `USER_SITE_DOMAIN=telegrambot-production-4964.up.railway.app` to use a second Railway domain only for users. The dedicated user domain root never shows the admin login. The bot generates a short-lived signed URL using the Telegram user ID and opens that domain. Keep the existing/other Railway domain for Admin Web. `USER_SITE_DOMAIN` overrides `USER_SITE_BASE_URL` when both are present.

## Main Channel Website Purchase CTA
Main Channel posts now show a `PURCHASE PLAN FROM WEBSITE` button. Since a public channel post cannot safely carry a user-specific signed Website token, that button opens the bot with `?start=websitebuy`; the bot then creates the signed Telegram-ID-bound Website link. Private automatic copies sent to known bot users can attach the signed Website URL directly.

### Expired access removal policy (2026-10-03)
Regular ₹150/₹300 expired access has a 36-hour (1.5-day) grace. With Access Audit Auto Remove ON, eligible expired access is removed automatically after guarded re-checks. Maintenance mode pauses removals. Scheduled audit/removal action cards are not pushed directly to Admin; reports and eligible-member detail are kept in Access Audit Inbox.

## Demo termination + invite safety (2026-10-04)

- Permanent Demo termination by Telegram User ID; terminated IDs cannot receive normal, Join Request bonus, or Admin special Demo until explicitly re-enabled.
- Demo link tracking by User ID.
- One-click revoke for bot-created tracked invite links from Admin System Tools.
- Automatic morning revoke of tracked bot-created invite links (default 06:00 IST; configurable).
- Paid access is protected when only Demo rights are terminated.

See `DEMO_TERMINATION_INVITE_SAFETY.md`.

## Demo rejoin exploit hardening

This build persistently bans expired/unauthorized Demo users instead of immediately unbanning them, consumes normal Demo invite links on first intended join, revokes tracked Demo links on expiry, and keeps controlled unban only for a newly eligible Demo or verified paid recovery. See `DEMO_REJOIN_HARDENING.md`.


## 2026-10-16: New-only Backup Channel automatic verification

See **`BACKUP_JOIN_NEW_USERS_AUTOVERIFY_MARATHI.md`** for copy-paste Railway ENV and test procedure.

- Existing user IDs from the first enabled snapshot (`users` + `subscriptions` on the paired Railway local DB) are grandfathered: no forced backup channel membership for them.
- After the snapshot, new users of both normal and Indian Masala bot deep-link flows must be members of the configured backup channel before private bot features can start.
- A Telegram `chat_member` update for a one-time or ordinary invite join automatically continues a waiting user's original `/start` intent; bounded poll and manual VERIFY are fallbacks. Users who never started the bot are **never** bulk-DM'd.
- `/backupjoinstats` (Telegram admin only) gives counts and recent channel join IDs observed by the bot. Not an all-time channel member list.
- Same Railway local database, Turso validity, old plans and manual `/broadcastallusers` remain unchanged. `MAIN_CHANNEL_AUTO_BROADCAST_ENABLED=0` prevents channel-post-to-DM broadcast. Avoid changing or resetting the live pairing.

## 2026-10-16: Low-load Backup/Indian Masala member audit

See `BACKUP_MEMBER_AUDIT_MARATHI.md`. A non-enforcing Telegram membership
cache now supports 3-minute small batches and 02:00–05:00 IST deeper scanning
of **known Telegram user IDs**, optional separate Turso mirror for audit data,
owner-only reports, and an additional 04:45 read-only subscriptions snapshot
plus Railway local restore bundle. A private Indian Masala invite URL alone
cannot supply a numeric chat ID: set `INDIAN_MASALA_CHAT_ID` to a confirmed ID.

## BBC/Album Lifetime Demo + Existing Members Protection

See `LIFETIME_DEMO_AND_PERMANENT_MARATHI.md` for the opt-in seven-minute
previews, lifetime group permanent member registry, cloud mirror, and safety
conditions. This does not change the Backup/Indian Masala audit or regular
₹150/₹300 demo flows.

## Fast one-row member reporting (added)
See [UNIFIED_MEMBER_ONE_ROW_MARATHI.md](UNIFIED_MEMBER_ONE_ROW_MARATHI.md). Admin web: `/member-overview`; private Bot commands `/memberrow USER_ID`, `/memberreport`, `/memberindexstats`. SQLite materialized index; membership cache is NON-authoritative. Source payments, Turso validity and demo/removal protections are unchanged.

## Admin BBC + Album ₹275 activation and demo by User ID (LATEST)
See `ADMIN_BBC_ALBUM_BY_USER_ID_MARATHI.md`. Payment & Plans and Paid Members now include Lifetime by-ID activation and active lists; Demo Center now supports separate BBC and Album 7-minute trials by ID. User regular plan and demo screens include choices. This is additive, requires **no new ENV**, does not change ₹150/₹300 validity and never fabricates payment revenue.

### BBC आणि Album Product → Demo / Purchase Chooser (2026-10-17)

Userने **BBC ₹399** किंवा **Album ₹275** निवडल्यावर आधी त्याच्या Groupचे Demo आणि Purchase हे दोन Buttons दिसतात. Marathi ₹150/₹300 जुना flow, Lifetime eligibility आणि Admin activation unchanged. `USER_BBC_ALBUM_DEMO_PURCHASE_MARATHI.md` पाहा. नवीन Railway ENV लागत नाही.


## 2026-10-17: Demo-only Backup Channel Join (manual verification)

See [BACKUP_DEMO_MANUAL_JOIN_MARATHI.md](BACKUP_DEMO_MANUAL_JOIN_MARATHI.md). This release requires a new user to tap **JOIN BACKUP CHANNEL** and then **I HAVE JOINED BACKUP** for Marathi/BBC/Album demos; it does **not** auto-verify. It also fixes `user_member_dirty.user_id` UNIQUE failures under repeated SQLite UPSERT. Old auto-verify guides above describe earlier releases, not this release.

## 2026-10-17: Derived member queue UNIQUE hotfix V3
See [MEMBER_DIRTY_V3_REPAIR_MARATHI.md](MEMBER_DIRTY_V3_REPAIR_MARATHI.md).
The local SQLite dirty-trigger repair now runs **before the first Turso sync**,
not late during MemberIndex initialization. `/backtest` contains a read-only
`Member Index UNIQUE-Trigger Safety` probe. Existing Demo manual verification,
plan UI, local DB, Turso subscriptions, and lifetime protections remain intact.

## Admin: Temporarily disable compulsory Backup Channel Join

Use `/panel` → `🔐 Backup Join ON/OFF` (also under System Tools) or
`/backupgate off` / `/backupgate on`. The choice is stored in Railway local
SQLite and survives restarts; only the *join requirement* is paused, not
Telegram user DB backups, encrypted ENV backups or subscriptions.
Read `BACKUP_JOIN_ADMIN_PAUSE_MARATHI.md` before enabling again.

## 📅 Admin: Extend ALL ₹150 / ₹300 Active Validity

Admin → Validity Control / Paid Members → `➕ Extend ALL ₹150` किंवा `➕ Extend ALL ₹300` → दिवस (7/15/30/60) → Preview Count → Confirm. Custom: `/extendall 150 45`, `/extendall 300 45`; progress: `/extendallstatus`. **Active, unexpired** plan सदस्यांना फक्त निवडलेल्या Planची validity वाढते; expired/revoked/Lifetime सदस्य अपवाद. Turso/cloud-acknowledged local batches, restart-safe progress आणि idempotent receipt tracking. No new ENV. Details: `EXTEND_ALL_VALIDITY_150_300_MARATHI.md`.

## Indian Masala follow-up (latest)

See `JOIN_REQUEST_FOLLOWUP_10S_GUIDE.md` for updated Follow-up Center messages, new Backup Channel URL, 10-second pacing, permanent once-per-Join-Request-follow-up dedupe and Admin Preview/Send workflow.


### Indian Masala URL variables (Join Request + Follow-up)

Use `INDIAN_MASALA_DEMO_LINK` and `MAIN_CHANNEL_BACKUP_LINK` as canonical
links. Existing `BACKUP_GROUP_LINK` is the fallback for older UI. The same
resolved links are displayed in admin previews, personal welcome DMs,
follow-up messages and follow-up URL buttons. Optional custom
`JOIN_REQUEST_DM_TEXT` supports `{DEMO_LINK}`, `{BACKUP_LINK}` and
`{MAIN_GROUP_LINK}`. See `INDIAN_MASALA_VARIABLE_LINKS_MARATHI.md`.
