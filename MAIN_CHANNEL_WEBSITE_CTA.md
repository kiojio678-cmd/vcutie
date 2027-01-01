> **Current behavior:** Admin Panel Main Channel posts DO NOT send private DMs; they include JOIN THE BACKUP CHANNEL. Read `MAIN_CHANNEL_BACKUP_BUTTON_MARATHI.md`. The auto-broadcast description below is legacy.

# Main Channel Website Purchase CTA

Main Channel posts and their automatic private broadcasts now include:

- FREE DEMO
- GET PREMIUM
- PURCHASE PLAN FROM WEBSITE
- Language

A Main Channel post is shared by all viewers, so it never contains a user-specific signed Website token. The Website button opens the bot with `?start=websitebuy`; the bot then creates a short-lived signed Website URL for that Telegram user.

Private auto-broadcast copies can safely attach the recipient's signed Website URL directly.
