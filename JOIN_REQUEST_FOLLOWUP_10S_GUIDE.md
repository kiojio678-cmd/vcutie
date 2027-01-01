# Indian Masala - Join Request & Follow-up update (10s)

This ZIP builds on `telegrambot_FINAL_IndianMasala_JoinRequest_Auto10sec.zip`.

## What has changed

* The **Follow-up Center** now includes the current Indian Masala Demo deep link (`https://t.me/Marathipaidbot?start=indianmasala_demo`) and new Backup Channel invite (`https://t.me/+nV0FWY0l_icxMjRl`) in Join Request follow-ups. An old hardcoded Indian Masala invite in a custom initial DM template is normalized to the new Backup Channel in follow-up messages.
* Bot-user follow-ups (both manual campaigns and existing automated post-Demo follow-ups) now wait at least **10 seconds between Bot message attempts**, even if an old ENV value `FOLLOWUP_BOT_DELAY_SECONDS=0.08` exists.
* Personal-account follow-up sends share the **same persistent 10-second outbound clock** with the initial Join Request DM worker, including across bot restarts.
* For Join Request follow-ups, a person must first have been sent the welcome DM at least **24 hours ago** by default. They may receive **at most one Join Request follow-up attempt** across campaigns and restarts. A different campaign cannot silently restart the same user ID.
* Users whose paid Marathi subscription or BBC/Album lifetime access is already active are skipped, as are disabled/opted-out leads in the recorded database.
* Personal follow-ups continue to be allowed only for **currently pending** Join Request user IDs (read-only; no approve/decline).
* Admin `Follow-up Center` Preview now shows the proposed outgoing message and the number of eligible users; it remains a **manual Confirm/Send action** for Join Request campaigns. The existing automated **post-Demo** follow-ups remain scheduled as before.
* Prior Database, Railway ENV backups, existing welcome history, subscriptions, BBC/Album lifetime plans, Backup Channel ON/OFF controls and local-first Turso sync are unchanged.

## Admin use

1. Telegram: `/panel` -> `Follow-up Center` (or `/followup`).
2. Choose `Join Request - All` or `Join Request - Demo Done`.
3. Review the preview and eligible count, then tap `Send Follow-up` only when intended.
4. `Follow-up History` displays results, and `Stop Running` stops campaigns between sends.

## ENV

Update these existing variables only when needed (no secret values in the ZIP):

```env
JOIN_REQUEST_DM_CHAT_ID=-1003913703210
JOIN_REQUEST_DM_AUTO_START=1
JOIN_REQUEST_DM_DELAY_SECONDS=10
JOIN_REQUEST_DM_SCAN_SECONDS=30
JOIN_REQUEST_DM_SKIP_ACTIVE_PAID=1
BOT_USERNAME=Marathipaidbot
JOIN_REQUEST_DEMO_PAYLOAD=indianmasala_demo
MAIN_CHANNEL_BACKUP_LINK=https://t.me/+nV0FWY0l_icxMjRl
BACKUP_GROUP_LINK=https://t.me/+nV0FWY0l_icxMjRl
FOLLOWUP_BOT_DELAY_SECONDS=10
FOLLOWUP_JOIN_MIN_HOURS=24
JOIN_REQUEST_DM_TEXT=
```

Set `JOIN_REQUEST_DM_TEXT` blank or remove it to activate the newest built-in welcome DM. Auto-start controls **initial** Join Request DMs only; it does not automatically launch a bulk Join Request follow-up campaign.

## Delivery limitations and safety

* Telegram can restrict DMs, impose FloodWait/Spam/Privacy limits, or prevent delivery. A configured 10-second spacing does not guarantee one message every 10 seconds.
* Only one Join Request follow-up attempt is scheduled per known user ID, and personal follow-ups only target a still-pending Join Request. A message still in `sending` status after an unexpected termination is not automatically retried.
* No code can infer a user's reply to the personal account just from this database. Admins should consider direct requests from members before using manual follow-ups.
* Do not change the paired Railway `/data` volume or the existing Turso database credentials. The dedupe/history data lives in local SQLite.
* The offline tests do not authenticate to Telegram, Railway, or Turso and do not prove live delivery. Test first with one consenting pending Join Request user.


## NEW: Variable Links (initial + Follow-up)

See `INDIAN_MASALA_VARIABLE_LINKS_MARATHI.md`. The Indian Masala welcome and
Join Request Follow-up both use `INDIAN_MASALA_DEMO_LINK` and the canonical
`MAIN_CHANNEL_BACKUP_LINK`. Telegram follow-up buttons also use the same URLs.
Custom `JOIN_REQUEST_DM_TEXT` accepts `{DEMO_LINK}` and `{BACKUP_LINK}`.
Change Railway Variables and redeploy; no Python message editing is needed.
