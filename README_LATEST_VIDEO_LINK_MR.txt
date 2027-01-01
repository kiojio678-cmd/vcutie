INDIAN MASALA - SINGLE LATEST VIDEO BUTTON - 21 NOV 2026

MAIN CHANNEL: -1004467940950
PRIVATE SUB GROUP: -1004329754790

WHAT YOU ASKED FOR:
- Do NOT copy new videos from Sub Group into Indian Masala Main Channel.
- Do NOT publish a NEW Main Channel announcement for EACH new video.
- Instead, keep ONE dedicated Main Channel link/button, which changes its URL
  to the latest video message in Sub Group when a new video arrives.
- When a member taps it, they open that specific Telegram message.
- No automatic user DMs, no payment/validity change, no database writes, no
  new runtime log files or database schema changes.

HOW IT WORKS:
1) Railway ENV: update the active lines in ENV_LATEST_VIDEO_LINK_ONLY.txt.
2) Bot must be ADMIN in both Main Channel and Sub Group.
   Main needs Post Messages, Edit Messages, and optionally Pin Messages;
   Sub Group must let bot receive new video posts (admin is recommended).
3) Telegram Bot private chat: /panel > Sub Group Posts >
   'Latest Video Link (ekdach)' > Preview > CREATE ONE LINK POST.
   This creates ONLY ONE initial link post in Indian Masala (not a video).
   It tries to pin it without notification. If pin fails, you can pin it.
4) Copy the REAL Main Channel Post ID that the Bot displays.
   Railway > Variables: SUB_GROUP_LATEST_LINK_POST_ID=<real ID>.
   Redeploy. This is durable after Railway restarts.
5) After that, every NEW VIDEO posted directly in Sub Group updates the
   EXISTING one Main Channel link post/button. Nothing new is posted in Main.
6) For a VIDEO posted using Bot Admin's 'Post to Sub Group' workflow, the
   button is updated immediately after Telegram confirms the copied post.
7) /panel > Sub Group Posts > Latest Link Status shows active IDs.

PRIVATE GROUP LIMITATION:
A Telegram deep link in this format is used:
  https://t.me/c/4329754790/<real_video_message_id>
It opens only if the viewer has access to the private Sub Group. Nonmembers
cannot bypass Telegram membership restrictions via a message link. Therefore
an additional 'Join Sub Group' button is shown when a valid invite is known.
If your Sub Group invite link is private, set the real SUB_GROUP_INVITE_LINK
in Railway once. Bot can also retrieve/create an invite in initial setup if
it has the required permissions. Do not invent an invite URL.

IMPORTANT SAFETY / DATA:
- Keep MAIN_CHANNEL_AUTO_BROADCAST_ENABLED=0.
- If there is no dedicated link post ID or recognized pinned link post,
  incoming videos do not create Main Channel posts; a warning is logged.
- A Telegram API edit failure does not send new posts or DM users.
- Do not use the ID of a payment/offers post: editing its buttons would
  replace its current keyboard. Use the bot-created dedicated link post.
- Reuse existing Railway service and database; do NOT reset local db or Turso.
- Keep the earlier 21 Nov database_backend.py SQLite lock fix deployed.

ONLY CHANGED FILES IN THIS ZIP:
  tg-cutie-main/final_demo_bot_group_v9_final_railway.py
  tg-cutie-main/telegram-main/final_demo_bot_group_v9_final_railway.py
  tg-cutie-main/ENV_LATEST_VIDEO_LINK_ONLY.txt (instructions, NEW)
  tg-cutie-main/README_LATEST_VIDEO_LINK_MR.txt (instructions, NEW)

CODE QA: compilation + 48 focused assertions passed offline. NOT YET tested
on live Railway/Telegram. If your live code has changed since the provided
Sub Group Feature ZIP, merge these 2 Python changes instead of overwriting
newer unrelated code.
