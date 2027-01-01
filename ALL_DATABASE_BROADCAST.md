# All-database-users broadcast (admin-only)

## Purpose

The existing `/broadcast` deliberately targets `can_receive=1` rows only. This
patch adds a separate, confirmed, one-time announcement attempt to every saved
Telegram user ID (except users in the admin's `blocked_users` denylist). This
is useful when reachability flags are outdated. **It does not bypass Telegram's
privacy restrictions or unblock any users.**

## Usage

1. Deploy the package into the existing Railway service; keep all existing
   environment variables, Turso connection and persistent Railway volume.
2. From the **Telegram admin account** send:
   `/broadcastallusers YOUR ANNOUNCEMENT WITH THE NEW LINK`
3. Review the preview: total stored targets, reachable/unreachable counts,
   excluded admin-blocked users, previously attempted message IDs, and the
   full announcement. **No messages are sent by this preview.**
4. Within 10 minutes, send `/broadcastallusersconfirm` to start.
5. Wait for the final report. Do not redeploy or run a second broadcast during
   the send. At the default pace, about 1,000 users can take several minutes.

### Important safeguards

- The feature is **not enabled automatically by deployment**.
- A confirmation from the configured `ADMIN_CHAT_ID` is required.
- It uses only the current bot token, not the personal Telegram session.
- It includes previously flagged `can_receive=0` users in the attempted list,
  but Telegram will reject blocked users and users who did not start this bot.
- Users manually blocked by the admin are excluded.
- A durable `all_users_broadcast_receipts` table in local Railway SQLite records
  each user ID **before** requesting a send. Repeating a preview with the same
  exact text shows already-attempted count. The confirm step **skips previously
  attempted IDs** for that text, including errors, to avoid automatic duplicate
  sends when an API outcome is uncertain. Different text is a new campaign.
- The existing reachable-only `/broadcast` is unchanged.
- Keep a full database backup before deploying. The existing paired Turso and
  local Railway databases must remain paired; this feature does not reset them.
- Use a Telegram-compliant channel and honor members' opt-outs.

## Tests

`python -m unittest discover -s tests -p 'test_*.py' -q`

Tested offline with mock Telegram API and SQLite; production Telegram delivery
and live Railway/Turso access have not been tested here.
