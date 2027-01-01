NEW: `LOCAL_FIRST_TURSO_SYNC_MARATHI.md` describes Local SQLite -> durable outbox -> Turso for paid validity and selected business rows.

# Final combined bot package: Railway / Turso

This package combines the already-added features in the latest project:
- Recovery portal for already-paired Turso and missing local Railway volume.
- Backup-channel gate for NEW users only, with one-use invite and verification.
- Indian Masala and Backup membership checks for known user IDs.
- Lifetime BBC and Album demo/permanent-member protections.
- Fast indexed one-row member report, report export, member audit.
- Main Channel posting without automatic private broadcast.
- Daily encrypted Railway service ENV snapshot to the PRIVATE Telegram admin,
  alongside 4 scheduled local database backups/day. Admin /envbackup available.

## Which ENV to use

Use the SEPARATE private file `telegrambot_FINAL_Railway_CopyPaste_ENV.txt`
linked in the chat. It contains 52 consolidated recent settings and a previously
issued backup-encryption password; **never commit it into your repository**.

This ZIP contains `RAILWAY_ENV_LATEST_CHANGES_EXAMPLE.txt` with a placeholder
instead of that password, and `RAILWAY_ENV_FULL_REFERENCE_NOT_FOR_IMPORT.txt`
listing all known ENV NAMES but not the older hidden credentials.

Do not replace existing variables wholesale; merge only names to add/change.
Keep `BOT_TOKEN`, Turso credentials, payment/QR variables, API ID/hash, etc.
Preserve the old paired Railway volume and full DB/journal/identity bundles.

Railway start command: `python main.py`.

## Runtime prerequisites

- `BOT_DATA_DIR` and `RAILWAY_LOCAL_DB` must match the ACTUAL persistent volume.
- Bot must have sufficient admin permissions in Backup, Indian Masala and
  product chats where bot membership checks/invites are required.
- Cloud Bot API cannot list every member of a private channel from scratch;
  auditing is restricted to known user IDs and available join events.
- Chat messages cannot be sent to users who have blocked the bot.
- Telegram restrictions/content moderation cannot be bypassed by this bot.
- Test using an expendable account before production broadcast/automations.

## Live deployment status

Code / offline test check only. Not deployed to your Railway project and no
actual Telegram/Turso users or payments were modified.


### Indian Masala Join Request Welcome — 10s One-Time DM (2026-10-18)

- Message now includes NEW Backup Channel URL and `?start=indianmasala_demo`.
- Admin Paid Members > Join Request • Auto DM > Preview/Start/Stop.
- Worker checks ONLY pending join requests of `-1003913703210`; one welcome per User ID ever; 10s minimum gap, paid members excluded; history persists in local DB.
- Requires `JOIN_REQUEST_DM_AUTO_START=1`, `JOIN_REQUEST_DM_DELAY_SECONDS=10`, `JOIN_REQUEST_DM_SKIP_ACTIVE_PAID=1`; separate `JOIN_REQUEST_DM_TEXT` override can prevent the default update.
- Read `JOIN_REQUEST_AUTO_10S_MARATHI.md` before enabling.

### New: one set of Railway Link Variables (2026-10-18)

The latest Join Request DM, Join Request Follow-up, Follow-up preview and
corresponding buttons now resolve Demo and Backup URLs from the same variables:

- `INDIAN_MASALA_DEMO_LINK` — optional full `?start=indianmasala_demo` link.
- `MAIN_CHANNEL_BACKUP_LINK` — canonical public, initial DM and follow-up link.
- `BACKUP_GROUP_LINK` — older UI fallback, keep matching the canonical URL.
- `INDIAN_MASALA_MAIN_GROUP_LINK` — optional, never defaults to the retired invite.
- `JOIN_REQUEST_DM_TEXT` — blank for default; a custom template may contain
  `{DEMO_LINK}`, `{BACKUP_LINK}` and `{MAIN_GROUP_LINK}`.

Update Railway Variables and redeploy to change future messages without editing
Python code. Existing delivered Telegram messages cannot be changed. Read
`INDIAN_MASALA_VARIABLE_LINKS_MARATHI.md` for examples and safe migration notes.
