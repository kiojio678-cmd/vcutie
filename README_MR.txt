Original 24 November 2026 v20 — pre-membership-update recovery

The original old_main_demo_link.py and signed_video_links.py are in original_v20/.
Both are byte-for-byte copies from IndianMasala_MainBot_v20_ONLY_CHANGED.zip.
They are NOT the 22 November v16 files.

Extract this zip into the CURRENT Main Bot Git repository (not New Demo Bot).
Do not replace the full main source with the old v20 source.
Run in CMD:
  python restore_demo_link_v20.py --check
  python restore_demo_link_v20.py
  python restore_demo_link_v20.py --verify
If STOP occurs, do not overwrite any unfamiliar source. Review the current Git version.
Upload the changed final_demo_bot_group_v9_final_railway.py, old_main_demo_link.py,
 signed_video_links.py in the actual Railway build folder. Keep all existing other files.
Commit the verifier and original_v20/ as well if you want to run --verify before future deploys.
The installer upgrades only the known original v16 module or missing module; unknown files are not overwritten.
It does not change DB, Railway ENV, payments, membership module or manual access logic.

Check in Telegram: /demopatchstatus, /videopoststatus
Existing DEMO_STORAGE_GROUP_ID, SUB_GROUP_ID, DEMO_ASSISTANT_USERNAME,
DEMO_GROUP_POST_ADMIN_IDS and matching DEMO_BRIDGE_SECRET must be correct.
Never share the secret or token. Do not replace the actual group IDs with defaults.
The current New Demo Bot must support the signed link format (v20 and v23 do).
Use a harmless test video in your own configured Storage Group: Copy Link in Main Bot,
then Photo + Caption (or text caption), then Confirm. The original video remains in Storage.
The original code does not upload videos from arbitrary external group links.
Only post material you have permission to distribute.

Local validation: 21 installer checks across v20, Membership V2, Membership V2 with
separate video module, known v16 upgrade and unknown-source refusal. Syntax and byte hashes verified.
Live Telegram, actual deployment, and source-video upload from an external group not tested.
