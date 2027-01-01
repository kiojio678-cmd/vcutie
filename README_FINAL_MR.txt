INDIAN MASALA - 14 NOV 2026 - FINAL PATCH (12 NOV + 14 NOV)
==============================================================
ONE ZIP: changed Python/HTML files + original payment QR images + existing Railway ENV reference.
This is a PATCH for your existing project (not a standalone bot installation).

NEW FEATURE: Add by User ID > Lifetime
--------------------------------------
Admin Dashboard > Add by User ID OR Activate Plan by User ID.
You may activate any of the following separately:
  Mom Only          -> momson1  / -1004444470771
  Real Mom Son Only -> momson2  / -1004333295731
  BBC Only          -> bbc      / -1004305251087
  Album Only        -> album    / -1004242344769
  BBC + Album       -> combo_550 (both)
  Mom + Real Mom Son + BBC + Album -> combo_750 (all 4)

Flow: enter Telegram User ID -> select access -> Review -> Confirm ->
queued Bot worker -> approved entitlement and individual Telegram Join Link.
User must have already started your Bot. Existing active entitlement blocks a
repeat all-active request. A manual grant is NOT a payment and is NOT revenue.
Individual Mom and Real Mom Son paid Lifetime access are ADMIN-ONLY; their
individual selling prices are NOT defined. No free Mom Son bonus is enabled.

NEW FEATURE: Payments > Manually Add Lifetime Payment
-----------------------------------------------------
Admin Dashboard > Payments & Manual Entry.
1. Enter User ID, select Mom / Real Mom Son / BBC / Album / 550 / 750.
2. Enter ACTUAL amount received and its unique UPI/receipt reference.
3. Save as PENDING. This does NOT grant access and does NOT increase revenue.
4. After independently verifying receipt, select Approve & Activate. The
   action is processed by the Telegram Bot worker; refresh to see the result.
5. Reject leaves access ungranted.

Duplicate references (also against Regular Payments) and simultaneous review
requests are rejected. The same 'lifetime_payments' and 'lifetime_entitlements'
tables already used by this Bot are reused. No new DB table/local file is added.
Approved Lifetime revenue is now counted with approved Regular revenue on the
Admin Dashboard (not for unpaid manual grants).

EXISTING PLAN RULES RETAINED
----------------------------
  INR 150: Marathi (30 days)
  INR 289: Single Collection remains manual scope/validity (unmodified)
  INR 300: Full Combo / new direct payment rules unchanged
  INR 649: New 12 groups / 180 days
  INR 499: Renewal remains HIDDEN from public main page, still Admin-available
  INR 275: Album Lifetime
  INR 399: BBC Lifetime
  INR 550: BBC + Album Lifetime
  INR 750: Mom + Real Mom Son + BBC + Album Lifetime

MOMSON_BONUS_ENABLED=0. The Mom groups are PAID, never automatically gifted to
649/499 or 120+ days members. Existing group members are not auto-removed.
QR assets included unchanged from the original 12 Nov consolidated package.

DEPLOYMENT
----------
1. Back up your existing Bot code and the live database using your normal safe
   backup process; do not upload local DB to this patch.
2. Copy the files under telegram-main/ into the same path in your existing
   GitHub repo; preserve subfolders (templates/, etc.).
3. Update existing Railway Variables from RAILWAY_ENV_FINAL.txt if needed;
   NO NEW ENV VARIABLES are required for 14 Nov manual access/payment features.
4. Redeploy the web service and Bot worker using the same protected persistent
   Turso/Volume configuration. Do not run a second polling Bot simultaneously.
5. Test with a test customer: grant Mom only -> only Mom entitlement.
6. Create a PENDING Manual Payment -> verify it is not counted in revenue.
7. Approve -> paid entitlement active; Reject another -> access not granted.
8. Confirm manual access grant alone creates no payment/revenue record.

SAFETY
------
* Manual payments must be entered ONLY after checking the actual transaction.
* Bot needs admin rights for generating individual group invite links.
* Customer manual-only payment prices remain unspecified; admin chooses amount.
* No secrets, session, user DB, cache, temporary files or logs in the ZIP.

TESTING
-------
Python syntax: PASS for the 2 edited Python files.
Jinja2 template parse: PASS for all edited templates (custom 'dt' filter).
SQLite offline flow: PASS for pending/approve/reject, duplicate references,
  individual paid entitlements and manual grant without revenue.
The full Telegram/Railway end-to-end deployment has NOT been tested.
