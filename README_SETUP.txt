MAIN & BACKUP MEMBERSHIP V2 - 26 NOV 2026

IMPORTANT: The ready-to-replace source is based on the available 24 Nov 2026
100Day_ManualGroupAccess ZIP. The live GitHub source was NOT supplied. Do not
replace newer live source with the older baseline; it could undo newer features.
Use the separate SAFE_UPGRADE ZIP on your actual latest GitHub source in that case.
The safe installer validates compatible integration points, upgrades V1, and leaves
an unfamiliar manual-access implementation alone rather than guessing.

DIRECT REPLACE (ONLY IF USING THE SAME 24 NOV BASELINE):
Replace the two Python files in tg-cutie-main/ and, if the repository contains the
second copy, the two in telegram-main/. Upload into the matching existing paths.
No installer needed for these direct files. Do not replace main.py, database_backend.py,
local_cloud_mirror.py, existing ENV, database or Railway volume.

SAFE UPGRADE (RECOMMENDED FOR NEWER LIVE CODE):
Extract the latest repository; put channel_membership_admin.py and apply_channel_audit.py
beside main.py and final_demo_bot_group_v9_final_railway.py. Run:
  python apply_channel_audit.py
Upload the printed Python files to their matching GitHub paths. No DB/ENV access.
If incompatible it stops before changing source files. If it prints original manual
handlers unchanged, the current manual button implementation still needs inspection.

Railway variables: retain actual MAIN_CHANNEL_ID and BACKUP_CHANNEL_ID.
BACKUP_AUDIT_ENABLED=1
BACKUP_AUDIT_INTERVAL_SECONDS=180
BACKUP_AUDIT_DAY_BATCH=20
BACKUP_AUDIT_DAY_RECHECK_HOURS=6
CHANNEL_NOTICE_BATCH_LIMIT=50
MAIN_CHANNEL_AUTO_BROADCAST_ENABLED=0
Bot must be an administrator in both authorized channels. Deploy and check logs:
  Channel membership audit READY
  Channel membership handlers installed
  Manual Group Access dedicated callback and command route installed
If audit schema is unavailable, /channelmembers and the panel still show a diagnostic
and Retry initialization. Check that the scheduled job main_backup_membership_audit
is present when enabled. /panel and /channelmembers are admin-private commands.
Manual access on the compatible implementation: /groupaccess or
  /groupaccess USER_ID CHAT_ID 30d
  /groupaccess USER_ID CHAT_ID permanent
Existing grants, expiry policy, and payments are not changed by these edits.

Privacy: only known database IDs and observed member events; Telegram Bot API cannot
list all historical subscribers. Report has independent main/backup status, timestamps,
CSV and scans. Unknown/unchecked is never treated as absent. Notices only for users
who voluntarily enable /channelnotices_on (opt out /channelnotices_off), manual preview
and confirmation, fresh status and live recheck, cooldown and bounded batches. Notices
are generic support reminders; no automatic marketing or invites. No extra local
backup archives are created. Membership data is stored in the existing Railway DB;
Turso mirroring depends on the existing configured row-mirror mode.

VALIDATION: both baseline source copies compile; installer idempotence and V1 upgrade
AST equivalence checked; temporary SQLite report, filters, opt-in, cooldown, schema
failure and simulated member checks passed; manual callback/command forwarding passed
isolated test. No live Railway/Telegram or production database test. The exact cause
of the live manual button failure remains unverified without the current live source.

24 Nov original bot file SHA256 (before direct replacement):
1bfe9c1e434e3c03e3a7d243c9a9bc8c046518f2f8a0f08a0278667ef7d27387
