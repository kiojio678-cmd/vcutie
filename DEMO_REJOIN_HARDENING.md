# Demo Rejoin Exploit Hardening

This build closes the repeated `ban -> unban -> reuse old invite -> rejoin` path seen in the Demo/Paid Marathi group.

## Behaviour

- Demo expiry removes the user with a persistent Telegram ban. The bot does not immediately unban them.
- A normal Demo invite is revoked as soon as its intended user joins, so it cannot be reused after removal.
- If another user uses a tracked Demo invite, the compromised link is revoked and the wrong user is persistently banned.
- When a Demo completes, every tracked Demo-family link for that USER_ID is revoked/retired. Paid and Lifetime invite links are not touched by this per-user Demo cleanup.
- One-click and daily invite revocation now also scan historical normal-Demo links, including old removed Demo rows.
- Access Audit/expired cleanup uses ban-only removal. Legitimate paid recovery already contains a controlled unban step for a currently kicked paid customer.
- A fresh eligible Demo may clear the old Demo ban only after a valid pending Demo link exists. Permanent Admin Demo termination still blocks all Demo paths.
- A confirmed paid activation may clear the Demo ban, then the normal paid-access recovery verifies plan/chat authorization before restoring access.
- Maintenance mode pauses Demo and Admin-special-Demo destructive removal. A retry is queued for after maintenance.
- `/demotrack USER_ID` includes the rejoin-protection state.
- `/resetdemo USER_ID` revokes the user's old Demo links before the intentional Admin reset/unban.

## Existing features preserved

No existing BotCommand, literal callback_data, or literal scheduled-job name was removed compared with the previous `premium-demo-bot-demo-termination-invite-safety.zip` source.
