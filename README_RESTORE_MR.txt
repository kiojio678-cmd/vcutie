ORIGINAL DEMO LINK v16 RESTORE | 26 NOV 2026

1. SOURCE
old_main_demo_link.py is the exact 22 November 2026 v16 module recovered
from IndianMasala_SimplePost_CopyLink_v16_ChangedFiles.zip.
SHA256: 48980d182d68300d4b59a0fb0775760a85adcb63baf8f3f58ccdad7113747abf
The old module has NOT been rewritten.

2. INSTALL INTO CURRENT OLD MAIN BOT REPOSITORY
Do not replace the entire bot with the 22 November main file.
Extract this ZIP into a separate folder. Open CMD in the current GitHub
repository (the actual project with the latest main bot Python file).
Run the following commands, using the path to the extracted restore script
if it is in another folder:
    python restore_demo_link.py --check
    python restore_demo_link.py
    python restore_demo_link.py --verify
Alternatively call the script from its extracted folder with your current
repository path as the first argument, e.g.:
    python restore_demo_link.py "C:\\YourBotProject" --check
    python restore_demo_link.py "C:\\YourBotProject"
    python restore_demo_link.py "C:\\YourBotProject" --verify
If CHECK or RESTORE reports STOP, do not overwrite the existing module.
The script patches the root and telegram-main source copies, if present.
It adds only the original startup hook and copies the original module.
Commit the resulting changed .py files to GitHub and redeploy Railway.
Keep the restore script for future pre-deploy verification.
Do not delete or overwrite video_posting.py or channel_membership_admin.py.

3. EXISTING CONFIGURATION
Keep all current variables. In Old Main Bot service check:
    DEMO_STORAGE_GROUP_ID=-1004430701682
    DEMO_ASSISTANT_USERNAME=Newdemovideobot
    SUB_GROUP_ID=<actual current sub group ID>
    DEMO_GROUP_POST_ADMIN_IDS=<existing authorized main admin IDs>
The same storage ID must also be configured on New Demo Bot service.
The IDs above are from the original recovered configuration, not a live check.
Do not paste tokens or secrets into source files. Do not change payment/DB ENV.
Only publish media you are authorized to share.

4. TELEGRAM WORKFLOW
In Old Main Bot private chat, send /demopatchstatus.
Check config and keyboard status. It should show v16 INSTALLED.
Copy a video message link from the authorized private storage group.
Paste into Old Main Bot private chat. Send a photo with short caption or
caption-only text. Review the preview and confirm the Sub Group post.
This original module does not upload arbitrary external video links.
The New Demo Bot must already have registered the video in storage.
For an older unregistered storage video, reply /savegroupdemo to it in the
storage group using an authorized admin account, if the existing New Bot
supports that command. The restore does not modify New Bot's code or DB.

5. FUTURE UPDATES
Keep old_main_demo_link.py in Git. Keep the import and install call immediately
before app.run_polling() in main(). Do not overwrite main with an older copy.
After each future update run --verify before deployment. A missing hook/module
or changed original module stops verification. This protects source integrity
but cannot guarantee Telegram permissions, network or live bot availability.

6. VALIDATION
14 local source/installer checks passed on the recovered v19 and available
26 November Membership V2 baseline (with and without standalone video_posting).
Checked idempotence, exact module bytes, safe conflict handling and preservation
of unrelated Python source. Python compilation passed. No live Telegram or
Railway API test; exact currently deployed repository not accessible.
