# Daily encrypted Railway service ENV backups to Telegram admin

## What is sent

Your existing database restore bundles are still sent at 00:00, 06:00, 12:00
and 18:00 (Asia/Kolkata). Once per local calendar day, the first successful
user-database backup is immediately followed by a second PRIVATE admin DM
attachment named `railway_env_YYYY-MM-DD.env.aes`.

The second attachment is AES-256-GCM encrypted. It contains a runtime snapshot
of the bot service's application ENV variables, including sensitive bot,
database and session tokens. The passphrase is EXCLUDED. No plaintext ENV file
is written to Railway or transmitted to Telegram. An encrypted copy and the
once-a-day delivery marker are kept on the persistent Railway volume at
`/data/database_backups/` and `/data/.railway_env_backup_last_sent.json`.

This is a process ENV snapshot, not a full Railway dashboard/workspace export.
Platform-generated environment variables such as RAILWAY_* and PORT, and
system variables such as PATH, are excluded because they cannot safely be
restored on a different Railway deployment. Variables from other Railway
services not injected into this bot process cannot be accessed.

## Railway Variables: add these three values

```env
ENV_BACKUP_ENABLED=1
ENV_BACKUP_PASSWORD=
ENV_BACKUP_KEEP=30
```

REQUIRED: enter a unique, randomly generated password at least 24 characters
long in `ENV_BACKUP_PASSWORD`. A blank value (or a placeholder like YOUR_...)
prevents backups from being sent. Keep a durable copy OFF Railway, OFF Telegram,
and separate from your database backups. If Railway is later deleted and you
lose the password, the encrypted backup cannot be decrypted.

Do NOT set ENV_BACKUP_PASSWORD equal to BOT_TOKEN, ADMIN_WEB_PASSWORD or
TURSO_AUTH_TOKEN. Do NOT post ENV secrets, passwords or decrypted backups in
chat, logs, GitHub or public support tickets.

The code uses the existing ADMIN_CHAT_ID. ENV backups are not delivered to
negative/group chat IDs. Keep it set to your own numeric Telegram user ID.

## Sending and testing

Start command: `python main.py`.

On the next successful automatic database backup, the normal database document
is sent to ADMIN_CHAT_ID, followed by the encrypted .env.aes document IF one
has not already been successfully delivered on the same IST day.

The existing manual /backup command sends a user backup and, if ENV is still due,
adds the encrypted ENV attachment. To test immediately without sending another
database bundle, admin can use the new `/envbackup` command. This manually
forces encrypted ENV delivery and updates the daily marker. No unencrypted
ENV file is ever sent.

If encrypted ENV sending fails, the database backup remains successful and the
next automatic database backup retries encrypted ENV delivery. Errors are logged
without printing credentials. Missing/bad ENV_BACKUP_PASSWORD does not stop the
bot or database backups.

## Recovering after Railway service loss

1. Download the `.env.aes` Telegram document to your own trusted PC.
2. Install the project's dependencies, including `cryptography`.
3. Place `secure_env_backup.py` and the encrypted document on that PC.
4. Run:

```bash
python secure_env_backup.py decrypt railway_env_YYYY-MM-DD.env.aes --output recovered.env
```

5. Enter the separately saved passphrase at the interactive prompt. It does
   NOT echo. `recovered.env` contains PLAINTEXT credentials: keep it private,
   review values, and delete it securely when no longer required.
6. Copy only the required application variables to the new Railway service.
   Let Railway create its own RAILWAY_* variables, PORT and volume mounts.
   Ensure all old keys/tokens remain valid, rotate ones suspected exposed.

The encrypted ENV document is NOT a replacement for the three-file Railway
local database/journal/identity restore bundle and is not a Turso backup.

## Operational caution

No live Railway, Turso or Telegram credentials were used for the tests.
Protect the Telegram admin conversation; the database restore bundle is sent
using its earlier behavior and is NOT encrypted by this new feature.
