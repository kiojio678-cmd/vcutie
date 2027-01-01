# Separate User Website (signed Telegram-ID link)

This build adds a normal HTTPS user website that does **not** depend on Telegram Mini App `initData` and has no visible login.

## Flow
1. User opens the bot in a private chat.
2. Bot generates a short-lived HMAC-signed URL containing that Telegram user ID.
3. User taps **🌐 My Account / Website**.
4. `/user/open` verifies the signature, removes the token from the address bar by redirecting to `/user`, and reads that user from the same Railway local database.
5. The user sees only their own limited section: Demo, Regular Premium, Lifetime BBC/Album, plans and QR payment pages.

A manually typed `user_id` query parameter is never accepted as identity.

## Railway variables
```env
USER_SITE_ENABLED=1
USER_SITE_BASE_URL=https://YOUR-DOMAIN.up.railway.app/user/open
USER_SITE_SECRET=PUT_A_RANDOM_SECRET_AT_LEAST_32_CHARS_HERE
USER_SITE_TOKEN_TTL_SECONDS=900
```

If `USER_SITE_SECRET` is blank, the existing `ADMIN_WEB_SECRET` is used as a fallback. Using a separate secret is recommended.

The user website and bot run in the same Railway service by default, so they use the same `RAILWAY_LOCAL_DB` and the same Turso-backed subscription layer. Keep `python main.py` as the Start Command.


### User-site secret fallback
`USER_SITE_SECRET` is optional in this build. If it is missing or shorter than 32 characters, the app derives a stable HMAC signing key from the existing `BOT_TOKEN` using SHA-256. The bot token itself is never placed in user URLs or pages. You may still set a dedicated 32+ character `USER_SITE_SECRET` if preferred.


## Dedicated User Domain
Set `USER_SITE_DOMAIN=telegrambot-production-4964.up.railway.app` to use a second Railway domain only for users. The dedicated user domain root never shows the admin login. The bot generates a short-lived signed URL using the Telegram user ID and opens that domain. Keep the existing/other Railway domain for Admin Web. `USER_SITE_DOMAIN` overrides `USER_SITE_BASE_URL` when both are present.

### Dedicated user domain
When `USER_SITE_DOMAIN` is set, the bot opens `https://<USER_SITE_DOMAIN>/user/open?token=...` directly. The bare domain `/` is a safe landing page and never opens Admin Login.
