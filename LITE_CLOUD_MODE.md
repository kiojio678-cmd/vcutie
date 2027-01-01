# Lite mode in the Railway-local / Turso-validity build

`LITE_CLOUD_MODE=1` is recommended. Storage ownership is unchanged by this flag:
ordinary data is local; subscriptions/validity are authoritative in Turso.

Always retained:
- User/admin menus and all existing command registrations.
- All local schema modules (even modules whose automatic work is disabled).
- Subscription validity pull every 30 seconds, strict startup.
- Required expiry checker and existing expired reminder slots.
- Normal demo/free-link timer recovery and separate Admin Marathi Demo recovery.
- Scheduled broadcast recovery and website queue discovery.
- Four local restore-bundle backups per day (00/06/12/18 Asia/Kolkata), plus /backup.

Not automatically scheduled in Lite mode:
- Gmail polling / initial auto check, hourly self-test watchdog.
- Full periodic access audit, paid missing-member recovery scans.
- Daily commercial summary/content broadcast.
- Full historical ledger rebuild and lifecycle maintenance on startup.

Existing manual features are retained; their external dependencies and permissions
still apply. Manual Gmail checks need credentials. OCR needs Tesseract in the image;
without it the existing UTR/manual-review fallback is used. No OCR is performed by
the preparation/test tools. Running heavy manual commands can still delay replies;
this build is not a complete asynchronous rewrite of the legacy bot.

`LITE_CLOUD_MODE=0` enables the existing heavy scheduled jobs. Start with Lite mode
and enable only when measured load and business needs justify them.
