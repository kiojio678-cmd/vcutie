INDIAN MASALA / V40.5 NATIVE POST BUTTON STUDIO
Base: IndianMasala_V40_4_Combined_Broadcast_Fix.zip plus the independent
permanent_video_post.py from the supplied vcutie-main(4).zip.

UPGRADE FROM LIVE V40.4
Replace in the repository ROOT:
  permanent_video_post.py
  membership_interface.py
Add in the same folder:
  post_button_studio.py
The other three runtime files in this archive are byte-for-byte V40.4;
only upload them if you are installing the combined V40.4 + V40.5 base
and have not made later custom changes. Do not upload qa/ to production.
Do not change Mini App, Railway port, database volume, or payment settings.
No new dependency; style works with python-telegram-bot 22.7+ and falls
back to ordinary buttons on older installed versions. Telegram client
support also affects rendered colors.

OPTIONAL HINDI GROUP
Keep SUB_GROUP_ID, DEMO_STORAGE_GROUP_ID, DEMO_ASSISTANT_USERNAME,
and DEMO_BRIDGE_SECRET unchanged. Create the Hindi group and make the
old main bot an administrator. Set HINDI_SUB_GROUP_ID to that group's
actual -100... ID. Never use the storage group as a posting destination.
No new bot, database, or service. Leave HINDI_SUB_GROUP_ID unset until
ready; Marathi posting works alone. Invalid or duplicate Hindi IDs are
rejected; remove an invalid setting before posting.

POSTING
/videopoststatus - checks registration and group permissions.
/videopost - paste a private storage Copy Link (existing signed scheme).
With Hindi configured choose Marathi / Hindi / Both.
Send photo + caption (or caption-only) and inspect the admin preview.
Customize buttons: Compact / Premium / All / Lifetime; toggle each
existing button, use its gear to rename, move up/down or choose color.
Save template / Load saved: separate for each admin and language.
Preview and approve. For Both, provide each group's caption and photo,
approve each preview, and publish both only after the final confirmation.
One storage link is reused. If one group fails, check the result and
create a new post only for the unsent destination. Never blindly retry an
uncertain send. Cancel with /cancelvideopost. Drafts expire after 15 min.

SCOPE
- The V40.4 entrypoint, queue module, database adapter and their settings
  are unchanged. Existing signed demo URLs and checkout callbacks remain.
- Per-post customization applies to the permanent video-link posting
  flow, not every other legacy admin composer. Old published posts are
  not edited. Existing public membership menus get shorter labels, and
  an optional comparison button on initial detail screens; checkout
  remains directly available. No new automatic customer DMs.
- Only existing trusted URL buttons can be selected, renamed or reordered.
  Arbitrary custom URLs and automatic video category detection are not
  implemented. Website is excluded from default templates, but is still
  selectable if the existing keyboard supplies it. Mini App is not enabled.
- Templates store stable known keys and labels in a small separate JSON
  file on the existing persistent volume. Unknown legacy links can be
  selected for the current post, but are not saved into templates.
- No new paid entitlement or validity changes. The source config lists
  3 collections / 4 groups for 750; standalone 289 validity requires admin
  confirmation. The existing BBC product config lists 76 GB, not 80 GB+.
  Details use that source config rather than assuming updated quantities.
  No unsupported 14-group promise for 649 or 213 savings claim based on
  the unverified equivalence of the standalone 289 plan.

VERIFICATION
Python 3.13 syntax: all 6 runtime files compiled.
42 existing V40.4 offline queue / database regression tests: PASS.
23 offline posting / UI / registration tests: PASS.
Tests use synthetic data and fake Telegram API, not customer accounts.
No real messages or payments were sent. Live Railway startup, actual
Telegram client styles, group permissions and current live entitlement
configuration must be checked after deployment.
