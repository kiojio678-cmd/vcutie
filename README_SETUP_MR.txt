VIDEO POSTING ISOLATION - 26 November 2026

Purpose: move the existing Sub Group Posts / Latest Video Link code into
video_posting.py. Dedicated handler group -26 prevents broad Admin Panel
handlers from consuming the known posting callbacks and staged messages.
The existing Main Channel public keyboard is reused dynamically.

INSTALL ON YOUR CURRENT GITHUB PROJECT (not an older ZIP):
1. Commit or download your current project before changes.
2. Extract video_posting.py and install_video_posting.py in the repository
   folder containing final_demo_bot_group_v9_final_railway.py.
3. Open CMD in that folder:
   python install_video_posting.py --check
   If CHECK OK, run:
   python install_video_posting.py
4. If the project also contains telegram-main/final_demo_bot_group_v9_final_railway.py,
   both copies are checked and migrated together. No source is overwritten on a
   mismatch. If STOP appears, provide the current source; do not use an older bot.
5. Commit/upload ONLY the changed bot Python file and video_posting.py at each
   existing project path. Keep every other file and current ENV unchanged.
6. Deploy normally. In Admin private chat run /videopoststatus and /panel.
7. Broadcast > Sub Group Posts > Post to Sub Group > send a non-sensitive test
   video > preview > confirm. Verify one post, existing public buttons, and
   the existing Main latest-link edit. Reopening a used confirmation must not
   post a second video. Use Latest Link Status if Main link is not configured.

ENV: no new variables. Existing MAIN_CHANNEL_ID, SUB_GROUP_ID,
SUB_GROUP_INVITE_LINK, SUB_GROUP_LATEST_LINK_POST_ID and
SUB_GROUP_DIRECT_VIDEO_BUTTON_REPLY keep their existing meaning. Keep
MAIN_CHANNEL_AUTO_BROADCAST_ENABLED=0. For existing Main link do not create a
second post; check the ID in /videopoststatus. Bot must have the appropriate
posting/editing permissions in both destinations. Do not change the paid IDs.

For future updates: change video_posting.py independently; keep the loader
and register_video_posting_handlers(app) startup hook in the main bot. Do not
replace the current main bot with older full-file releases. Migration is
idempotent. No new service, bot token, database tables, or media downloads.
No automatic customer DMs. No changes to membership, payment, manual grants,
or backup configuration.

LIMITATION: This source was extracted from the available 24 Nov and 26 Nov V2
Sub Group block. The newer /demoselect / Demo Assistant private-storage bridge
code was not present in the available ZIPs. This release neither recreates nor
verifies that separate bot workflow. A custom or differing Sub Group block
requires the current source; the installer stops rather than overwrites it.

TESTS: 12 simulated posting/routing/permissions scenarios, 4 migration check
categories (including dry-run, refusal, repeat, both project paths), Python
compilation and ZIP integrity verified. No live Telegram or Railway test.
