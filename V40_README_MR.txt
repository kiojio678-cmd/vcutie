V40 - Scheduled background workload and durable 50-recipient broadcast queue
Base: IndianMasala_V39_3_plus_V39_4_Combined.zip supplied earlier.

DEPLOY (only these three .py files at the Railway repository root):
  final_demo_bot_group_v9_final_railway.py  REPLACE
  membership_interface.py                  REPLACE (identical to V39.3+V39.4)
  priority_queue_v40.py                     ADD
Keep every other existing file. Do not upload a nested folder, delete database,
change bot token or create a new service. Keep previous Mini App OFF settings.
Keep one bot replica and the existing persistent Railway volume. Keep a copy of
current files and the local database before deploy. No new pip dependency.

QUEUE: ordinary admin commands /broadcast, /broadcast150, /broadcast300,
/broadcastallpaid, /broadcastexpired*, /sendto, /segmentbroadcast, /sendlang,
/broadcastreply, preview confirmations ab_bsend, ab_msend, bcast_yes and
persistent scheduled_broadcasts. Native two-step previews still work.
The queue uses the existing segment resolver, AND explicitly opted-in recipients.
Recipients must use /broadcaston in their private chat to opt in. /broadcastoff
stops queued notifications; existing can_receive and blocked-user flags are
also rechecked before each send. No new audience discovery or personal-account
DMs are included. Do not send unsolicited messages. This is for lawful, consensual
account notifications only. Unknown targets that fall back to 'all' are rejected.
Other specialized broadcast routes (e.g. automatic Main Channel posts, daily
content broadcast, separate Main/Backup membership-notice flows and follow-ups)
are NOT converted by this patch. Their existing settings/logic are untouched.

Each worker tick takes at most 50 pending recipients, then releases control.
Worker ticks every 15s, with 0.2s spacing per attempted delivery, one worker only.
No bulk sending inside the regular admin command callback after enqueue.
Successful/failed/skipped recipient entries are removed from the pending queue;
only aggregate job counters are retained. Each completed job clears its payload.
Confirmed successful sends never get requeued on normal restart. Telegram has
no exactly-once send API: a crash or lost ACK during send is counted as delivery
unconfirmed, not automatically resent. Explicit RetryAfter is retried after the
server-specified delay. Network errors with unknown delivery are not retried.
Admin commands: /broadcastqueue (last 10 jobs), /broadcastcancel JOB_ID.
Queue file: broadcast_queue_v40.sqlite3, beside RAILWAY_LOCAL_DB, on the volume.
Do not delete it. This sidecar is NOT included in existing DB backup bundles or
Turso mirror. Back it up separately using SQLite online backup when needed.
Do not copy a running SQLite file blindly. Restore alongside the matching DB.

TURSO: local-first mode only: bulk slots 00:30, 06:30, 12:30, 18:30 Asia/Kolkata.
Each scheduled sync processes one bounded validity batch plus up to 20 bounded
row-mirror batches, with a 1s yield between row-mirror batches. Large backlog may
remain for later slots. A lightweight 60s outbox check runs sync only if there are
pending validity writes. Explicit safety/validity checks, manual /dbsync, startup
sync and immediate lifetime-payment mirror are preserved; not exactly four total
cloud calls. Legacy cloud-first mode keeps its prior sync interval for safety.
Do not change LOCAL_FIRST_VALIDITY_ENABLED blindly; check /dbstatus.

Selected scheduled noncritical maintenance (backup, access audit, recovery,
startup maintenance, join-request cloud mirror, self-test) shares an async lock;
only one of these jobs runs at a time. Existing local-web actions, payment/Gmail,
demo expiry, membership events and other normal foreground work stay in their
original paths. Join-request cloud mirror now 15 minutes; self-test now 6 hours.
Full access audit and specialized workers still have their existing algorithms;
not all jobs are sliced into 10/50. This is cooperative scheduling, NOT a hard
preemptive scheduler; existing synchronous work may still block the event loop.
Routine APScheduler/Telethon INFO logging reduced; SQL ambiguous language fixed
using u.language. SQLite lock issues are not guaranteed resolved.

OPTIONAL Railway Variables to keep existing bounded membership/recovery workers
smaller (do not alter enable switches):
BACKUP_AUDIT_DAY_BATCH=10
PAID_RECOVERY_MAX_ACTIONS_PER_RUN=10
PAID_RECOVERY_MAX_CANDIDATES_PER_RUN=20

TEST: py_compile all three runtime files; run test_priority_queue_v40.py locally
with Python standard library (fake Telegram transport). Seven tests: 50+50+25,
opt-in and dedupe, crash resume, rate limit, cancel, worker and maintenance lock.
These are offline tests, not live PTB/Turso/Gunicorn integration tests. First test
with your own opted-in test account and confirm payment/renewal/access flows.
Check Railway logs and /dbstatus, /broadcastqueue. Rollback to prior V39.3+39.4
files if needed; cancel/drain pending jobs before rollback to avoid duplicate
broadcasts. Keep queue sidecar to preserve delivery receipts and preferences.
