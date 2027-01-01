INDIAN MASALA BOT - Keep Only Latest 2 Complete Local DB Backups
Date: 2026-10-19

FILES TO UPDATE IN YOUR GITHUB REPOSITORY ROOT:
1) final_demo_bot_group_v9_final_railway.py
2) storage_backup_safety.py

WHAT THE PATCH DOES
- After the bot starts, scan only database_backups/users_backup_*.db.bundle.zip.
- Select the TWO most recent verified full-restore ZIP bundles.
- Delete older recognized ZIP bundles (and their verified duplicate raw .db copies).
- After each new completed backup, apply the same latest-two rule automatically.
- Existing LOCAL_BACKUP_KEEP=28 or similar values are intentionally ignored.
- Remove old orphan raw backup .db copies only when older than both verified bundles.
- Verify required DB + validity journal + identity, ZIP CRCs, SQLite headers and
  integrity checks (on regular-sized SQLite databases) before pruning.
- If fewer than two good full backups are available, DO NOT delete old snapshots.
- Unknown/corrupted/non-matching/mid-write files are skipped for manual review.

NOT TOUCHED:
- Main /data/railway_local.db, its WAL/SHM, validity-journal or identity marker.
- Paid users, membership, payment history, Telegram messages and cloud Turso data.
- Encrypted railway_env_*.env.aes files, Turso audit snapshots, manual restore files.
- The program does NOT delete existing Telegram messages/documents.

DEPLOYMENT (GitHub + Railway):
1. Download your latest Telegram database ZIP + the encrypted ENV backup and
   keep them safely OFF the Railway volume. Do not upload secrets here.
2. Put the two .py files into the repository's application root, replacing the
   corresponding files ONLY after comparing with your current deployed branch.
   If your branch has newer changes, MERGE THE DIFF instead of overwriting them.
3. Commit to GitHub and let Railway redeploy the app.
4. Observe Railway Logs: 'Latest-two database ZIP retention at startup:'
   Check deleted_zip, deleted_raw, deleted_orphan_raw, freed_bytes, skipped.
5. In Telegram admin chat, send /storage and check the DB ZIP count/disk usage.

OPTIONAL RAILWAY SSH COMMANDS (after new script is deployed):
Dry-run (no ZIPs deleted):
python storage_backup_safety.py --root /data --db-name railway_local.db --keep-2

Apply cleanup manually (DESTRUCTIVE for OLD LOCAL backups only):
python storage_backup_safety.py --root /data --db-name railway_local.db --keep-2 --apply

If your RAILWAY_LOCAL_DB basename is not railway_local.db, replace --db-name
with the actual basename.

OPTIONAL ENV RETENTION (separate categories, not changed in this patch):
ENV_BACKUP_KEEP=2
BACKUP_AUDIT_KEEP_SNAPSHOTS=2

TEST STATUS
- 66 focused offline tests passed (2-backup retention, restore, local-first
  validity, encrypted ENV backup and bot integration).
- Full test-suite run was attempted but not completed; do not treat this as a
  live Railway/Turso or Telegram production verification.
- No live Railway volume files were inspected or deleted here.

CAUTION
Even with two local backups, an external backup remains important because
both local files sit on the same Railway volume.
