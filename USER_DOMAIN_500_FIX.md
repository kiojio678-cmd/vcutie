# Dedicated User Domain 500 Fix

- Dedicated user domain root `/` now returns a template-free landing page.
- Bot links for `USER_SITE_DOMAIN` now go directly to `/user/open?token=...`.
- Admin-domain routing remains unchanged.
- Signed Telegram user-id verification and shared Railway/Turso database flow remain unchanged.
- Full offline regression suite: 101 tests passed.

Recommended Railway variables:

```env
USER_SITE_ENABLED=1
USER_SITE_DOMAIN=telegrambot-production-4964.up.railway.app
USER_WEB_ENABLED=0
```

Start command:

```text
python main.py
```
