Indian Masala OLD Main Bot - Demo Link Auto Installer

Why: Previous ZIP provided only old_main_demo_link.py. It did NOT edit your live GitHub's main Python source.
This installer modifies YOUR CURRENT OLD Main Bot source, only after checking its native Sub Group broadcast interface.

1. Open your LATEST (not September reference/backup) OLD MAIN BOT GitHub repository.
2. Download/extract this ZIP. Keep these two files together:
      install_into_existing_main.py
      old_main_demo_link.py
3. Download your latest OLD Main Bot Python source into the same folder.
   For the user's old service, the file name appears to be final_demo_bot_group_v9_final_railway.py
4. On Windows open Command Prompt in that folder and run:
      py install_into_existing_main.py final_demo_bot_group_v9_final_railway.py
   OR on Linux:
      python3 install_into_existing_main.py final_demo_bot_group_v9_final_railway.py
5. If it says "OK", upload/commit TWO PYTHON files to the OLD Main Bot GitHub repo:
      final_demo_bot_group_v9_final_railway.py (now with install_simple_demo_link before polling)
      old_main_demo_link.py
   The script also writes one backup .before_demo_link.bak - DO NOT upload this backup to GitHub.
6. Railway OLD Bot ENV: SUB_GROUP_ID=-1004399323204
      DEMO_ASSISTANT_USERNAME=Newdemovideobot
      DEMO_GROUP_POST_ADMIN_IDS=5218050237,803653538,5227872013
7. Deploy OLD Bot. Then admin in OLD Bot: /demopatchstatus and /demoselect g123 (real demo id).

CRITICAL:
- If it reports SAFETY STOP / Native subgroup missing, YOUR source does not have the Sub Group Posts implementation v13 expects. Do not force patch or overwrite newer source with older backup.
- In particular, the archived previous Main Bot reference in this environment lacks _sg_post_keyboard / ab_subgroup_send / sg_post_pending: this is NOT a ready full replacement for your current GitHub repo.
- It DOES NOT edit your GitHub repo or Railway deployment remotely. You must upload and deploy the modified source.
- Never add/commit Bot Token / DB passwords to GitHub.
