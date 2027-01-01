# Demo Termination + Invite Link Safety

## Permanent Demo termination

Admin Panel -> Demo Center now includes:

- `⛔ Terminate Demo by ID`
- `🔎 Demo Link Track`

Backup commands:

- `/terminatedemo USER_ID [reason]`
- `/unterminatedemo USER_ID`
- `/demotrack USER_ID`

A terminated User ID cannot receive the normal Demo, Join Request bonus Demo, or Admin Marathi special Demo. The termination is stored in `demo_terminations` and is not cleared by `/resetdemo` or Reset All Demos. A paid customer's paid group access is not removed just because Demo rights are terminated.

## Invite link tracking

New bot-created links are recorded in `invite_link_registry` with User ID, Chat ID, purpose, creation time, revoke state, and error state. Existing Demo/admin/paid invite tables are also scanned so older tracked pending links can be included where their URLs are already in the database.

## One-click revoke

Admin Panel -> System Tools includes:

- `🚨 Revoke ALL Invite Links`
- `📊 Invite Link Status`

Backup commands:

- `/revokeallinvites`
- `/invitelinks`

The revoke action retires pending Demo and paid invite links. If a Demo user has already joined, revoking the link does not cancel the Demo timer; the timer continues and removes the Demo user at the normal end time.

## Daily morning revoke

Default:

```env
INVITE_REVOKE_DAILY_ENABLED=1
INVITE_REVOKE_DAILY_TIME=06:00
```

The time is IST. Change the HH:MM value if another morning time is preferred.

## Telegram limitation

The Bot API can revoke invite links created by this bot when the bot has the necessary Admin/Invite Users permission. Telegram does not provide the bot with a way to enumerate and revoke arbitrary invite links created manually or by another admin/account, so the feature targets bot-created links that are tracked in the database.
