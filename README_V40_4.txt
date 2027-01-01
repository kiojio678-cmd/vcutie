V40.4 COMBINED - Existing authorized audience + 50-recipient batching

DEPLOYMENT
Back up the existing repository and persistent Railway volume. This archive is
cumulative from V40.3 and includes the V39.3/V39.4 button labels.
If V40 Combined / V40.2 / V40.3 is already installed, replace only:
  final_demo_bot_group_v9_final_railway.py
  priority_queue_v40.py
For installation from V39, also replace the included database_backend.py and
membership_interface.py. Keep all other files, environment values, bot tokens,
Mini App OFF settings, Turso credentials and persistent database files.
No new dependency or database schema change is needed. Use one bot process.

RECIPIENT SELECTION
V39 selected users with segment_users(), can_receive=1, and its blocked-user
and segment filters. V40 introduced a separate optional-notification preference.
The supplied source and live report establish reachability, not permission.
V40.4 retains V39's exact resolver and permits a compatibility mode only when
the operator has independently verified that the existing target audience is
already authorized for the intended notifications (including any promotional
messages). Previously opted-out and blocked accounts remain excluded. This is
not a consent import: no preference is set to ON and no consent is invented.

Default: V40_LEGACY_AUDIENCE_AUTHORIZED=0 (opt-in only).
If existing authorization for the entire intended audience is established and
users have not been promised that these messages are off, set this ONE Railway
variable to 1 and redeploy. Do not enable merely because accounts are reachable
or because earlier broadcasts were delivered. Verify the authorization for
each intended target; if it is unavailable or no longer applies, keep/set the
variable to 0. Do not use legacy mode for unsolicited promotions.
The flag changes the selection policy, not the stored users or preferences.
The code cannot independently establish the permission of the production users.

If the V40.3 one-time notification-settings notice is pending, delivered, or
has uncertain delivery, the compatibility mode automatically remains off to
preserve its promise about optional notifications. Do not delete the queue DB
to bypass that protection. The previously supplied service and self-test
commands are retained, but nothing is sent automatically on deploying this ZIP.

CHECK
1. /broadcastaudit all
   Reports actual reachable, eligible, opted in, opted out, not set, authorized
   legacy and active mode counts. Eligible may be 0 in default mode.
2. /broadcasttest tests only your own admin chat.
3. For a legitimately authorized audience, use the normal Broadcast preview.
   Confirm only the intended message and audience. Preview and enqueue use the
   same policy; current recipient availability is rechecked at delivery.
4. /broadcastqueue shows sent, pending, failed, skipped and uncertain counts.
   723 synthetic authorized recipients => 14 batches of 50 + 23.
   Settled rows leave the pending queue; the original users DB is not deleted.
   Older job IDs, opt-out records, retry state and history are preserved.
   An old zero-recipient job is not automatically restarted or expanded.
   A lost ACK is marked uncertain, not retried blindly. Do not promise exactly-
   once delivery beyond what the API and persistent queue can establish.

UNCHANGED
Actual batch worker, 50-recipient limit, 15-second cadence, retry pacing,
copy_message formatting, durable queue, cancellation, payment and membership
logic, Mini App OFF, V39 button labels, database_backend.py, and the existing
local-first Turso bulk slots and minute validity outbox are unchanged from the
V40.3 cumulative archive. No additional service broadcast is required to use
an already authorized existing audience. Not all legacy automatic broadcasts
or background jobs are routed through strict priority scheduling.

TESTING
42 offline unit/regression tests passed: 34 prior tests plus 8 V40.4 tests.
Synthetic recipients, mocked Telegram transport, SQLite test databases. No
production messages, production database or live Railway test. The actual
number of authorized users cannot be confirmed from the supplied files.
The two modified production files compile. All four production files compile.
Existing database_backend.py and membership_interface.py are byte-identical to
V40.3. Test helpers use the repository's existing db_cursor.py and
 turso_validity.py; do not replace those modules with the temporary test copies.
Run in the existing repository:
  python -m unittest -v test_priority_queue_v40 test_v402_regression test_v403_service test_v404_legacy
