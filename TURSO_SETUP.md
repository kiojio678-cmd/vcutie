> **CURRENT LOCAL-FIRST MODE:** Set `LOCAL_FIRST_VALIDITY_ENABLED=1` (default for Railway ENV): paid subscriptions now COMMIT locally first with a durable outbox, then sync to Turso asynchronously. The original documentation below describes the older cloud-first validity mode; consult `LOCAL_FIRST_TURSO_SYNC_MARATHI.md` for current behavior. The first cloud seed and pairing guards have not been removed.

# Cutover: Railway local data, Turso subscriptions only

## Required operating model

One active bot installation, one writable volume, one local database. The web
server is a child of the same service (`python main.py`), not a second independently
seeded Railway service. Do not scale the bot to multiple replicas. Do not run the
old all-cloud admin service or old bot after switching.

Turso must be the SQLite-compatible **libSQL** database already holding the current
`users`, `payments`, `subscriptions` and other bot tables. An empty database is not
an automatic migration substitute. The full old data is read only for the first
seed; subsequent pulls read validity metadata + `subscriptions` only.

## 1. Prepare and stop old writers

Take a fresh cloud backup and a Railway volume backup. Save them outside the
volume. Stop both the old bot and old web admin before the final seed. Confirm the
Turso database is the latest copy. This build cannot merge a newer, independent
old local database into an older cloud snapshot automatically.

Keep the existing read/write database token and database URL. A Turso platform
management token is not a database token. Never send tokens in chat or screenshots.
Do not set an empty-database bypass merely to get a deployment running.

## 2. Storage and variables

Use your actual persistent volume mount. If it is `/data`:

```dotenv
DATABASE_BACKEND=turso
BOT_DATA_DIR=/data
RAILWAY_LOCAL_DB=/data/railway_local.db
TURSO_DATABASE_URL=libsql://YOUR-DATABASE-YOUR-ORG.turso.io
TURSO_AUTH_TOKEN=YOUR_READ_WRITE_DATABASE_TOKEN
TURSO_SYNC_INTERVAL=30
TURSO_MAX_REPLICA_AGE=120
TURSO_ALLOW_EMPTY_DATABASE=0
REQUIRE_PERSISTENT_VOLUME=1
LITE_CLOUD_MODE=1
WEB_ADMIN_ENABLED=1
```

`DATABASE_BACKEND=turso` is retained for compatibility with the strict startup
checks. It does **not** mean all reads/writes are cloud-routed in this version.
`TURSO_MAX_REPLICA_AGE` is retained for configuration compatibility; it does not
cause ordinary reads to fall back to the cloud. Access-grant/removal guards do an
explicit fresh validity sync. The displayed validity can remain stale during an
outage; the website displays the last successful sync time.

`RAILWAY_VOLUME_MOUNT_PATH` is supplied by Railway for an attached volume. Keep
`BOT_DATA_DIR` and `RAILWAY_LOCAL_DB` inside that real mount. When Railway's
`RAILWAY_ENVIRONMENT_ID` is present, the default guard refuses unmounted local
storage. Do not disable that safeguard in production.

Use a NEW filename. Do not copy an embedded replica into `railway_local.db`.
`users.db` and `users_turso_replica.db` are deliberately left untouched.
`TURSO_REPLICA_PATH` is no longer the active DB path in this build.

Keep existing bot/group/payment variables. Add web credentials to this SAME service
as described in WEB_ADMIN_SETUP.md. Upload every project file. Override any old
manual start command with:

```sh
python main.py
```

The included Railpack config and Procfile also select that command. A leftover
manual command that runs only the large bot script will not launch the website.

## 3. First launch

Strict startup verifies cloud connectivity and the subscription schema. It adds
only validity bookkeeping tables, a per-installation pairing record and subscription
change-version triggers in Turso (plus `plan_amount` if absent). It does not delete
old cloud data.

The native `libsql` driver obtains a consistent full copy, then the SQLite backup
API creates an independent local DB. Temporary download files are not used for
live local writes. The new local DB is atomically installed, records an installation
ID, enables WAL and checks integrity. Remaining bot schemas migrate LOCALLY.
Telegram initialization then runs, followed by the optional web server.

Expected log phrases include:

```text
First installation: importing Turso into NEW Railway local database
One-time import complete; later restarts preserve Railway payments and demos
Database ready: Railway LOCAL reads/writes; Turso ONLY subscriptions/validity
Strict Turso startup passed
Starting Telegram polling now
Admin website and bot share the same Railway local database.
```

On later restarts there should be no full import. A bad URL/token, invalid schema,
failed initial pull, broken local integrity or missing paired volume prevents startup.
A small read-only connection/schema diagnostic is available:

```sh
python turso_smoke_test.py
```

Despite the retained filename, this diagnostic only SELECTs/PRAGMAs. It does not
create a DB, import, pair an installation or test native replication.

## Runtime consistency and failures

All bot/site reads are local unless an operation explicitly requests a validity
refresh. Demo/payment/support/log writes remain local. A local SQLite authorizer
identifies subscription changes, including changes hidden in CTEs/triggers. Their
cloud commit is guarded by an expected version, so a stale local change cannot
silently overwrite a newer cloud validity change.

Critical transactions first save a durable intent in a separate local journal.
Cloud applies the subscription delta and receipt in one conditional transaction;
only then is the local transaction committed. An acknowledgement loss is resolved
using the SAME receipt, not another renewal. While a journal outcome is unknown,
new local writes pause and reads continue. Next successful scheduled `/dbsync`
reconciles it. A definite version conflict is rejected and must be retried after
refresh. Never clear metadata/journal by hand to bypass a pending payment.

No distributed all-or-nothing transaction is claimed across cloud, local disk and
Telegram. Some legacy notification/lifecycle work happens after the entitlement
commit and can need a manual resend. Timer retries and recovery checks avoid
removing a newly paid member based only on an old demo. Telegram membership API
failures can still require administrator intervention.

The 30-second interval is best effort, not a guaranteed bound under outages or
blocking workload. Local SQL and no routine remote round-trips improve the request
path, but no response-time guarantee has been measured.

## Backup and recovery

The four daily jobs create `database_backups/users_backup_*.db.bundle.zip`, retain
28 local bundles by default (`LOCAL_BACKUP_KEEP`), and attempt admin delivery.
A raw `.db` alone is NOT the complete restore asset. Take/download full bundles
and enable volume backups; backups stored only on the same volume cannot protect
against loss of that volume.

To restore after stopping the entire service, preserve a copy of the failed volume,
then restore these three matching files from ONE chosen bundle to the original
paths: `railway_local.db`, `railway_local.db.validity-journal.db`, and
`railway_local.db.identity.json` (or your configured basename equivalents). Restore
in a clean directory; do not leave unrelated old `-wal`/`-shm` sidecars. Keep the same
Turso URL and installation identity. Start the service: pending validity is
reconciled and current cloud validity is pulled; local history reflects the backup.

An already-paired cloud refuses a fresh replacement local seed if the volume is
missing. This is intentional: cloud demo/payment rows stopped receiving updates at
cutover. Recover the volume rather than deleting the pairing record. Changing to
another Turso DB or reverting cloud validity requires a deliberate migration,
not just editing an environment variable.

The old Telegram `/restore` that replaces a single file remains disabled. Do not
import a local restore bundle into Turso. After this cutover, blindly deploying the
old all-cloud build would expose stale payment/demo history; rollback needs a
separate reconciliation/migration plan.

## Production acceptance

Before unrestricted use, verify on a controlled account: login/CSRF, a new demo,
restart mid-demo, expiry cleanup, direct payment, same-payment retry, manual validity,
renewal code, a cloud outage/recovery, manual backup and a disposable backup restore.
Test the first migration against an isolated copy of the OLD cloud database with
separate tokens/group IDs before claiming it is production verified.

## Official references

- https://docs.turso.tech/sdk/python/reference
- https://docs.turso.tech/sdk/http/reference
- https://raw.githubusercontent.com/tursodatabase/libsql/main/docs/HTTP_V2_SPEC.md
- https://raw.githubusercontent.com/tursodatabase/libsql/main/docs/HRANA_2_SPEC.md
- https://docs.railway.com/volumes
- https://docs.railway.com/networking/public-networking
- https://railpack.com/config/file
