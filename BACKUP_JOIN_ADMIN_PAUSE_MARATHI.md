# 🔐 Backup Channel Join – Admin Panel ON / OFF (Temporary Pause)

या updateमध्ये फक्त **नवीन Usersसाठी Backup Channel Join ची सक्ती** Admin कधीही ON/OFF करू शकतो.

## OFF करण्यासाठी

1. Telegramमध्ये Admin (`ADMIN_CHAT_ID`) account वरून Botला `/panel` पाठवा.
2. `⏸️ Backup Join OFF` / `🔐 Backup Join ON` या बटणावर क्लिक करा. (System Toolsमध्येही `🔐 Backup Join ON/OFF` आहे.)
3. `⏸️ BACKUP JOIN OFF करा` → `✅ YES — JOIN OFF` क्लिक करा.
4. नवीन Users Marathi ₹150, BBC किंवा Album ₹275 Demo निवडू शकतात, Backup Channel Join किंवा Verify बंधनकारक नाही. जुने Join screen उघडे असेल तर I HAVE JOINED BACKUP दाबल्यावर जुना निवडलेला Demo पुढे चालू होऊ शकतो. अन्यथा Demo पुन्हा निवडा.

## Channel तयार झाल्यावर ON

1. Bot Backup Channel `-1004419682776` मध्ये Admin असावा आणि **Invite Users permission** असावी (Personal One-Time Links साठी).
2. `/panel` → `🔐 Backup Join ON/OFF` → `▶️ BACKUP JOIN ON करा` → Confirm.
3. Bot Telegramकडून स्वतःचे Channel Admin status तपासेल. Channel ID चुकीचा, Bot Admin नसेल, किंवा आवश्यक Invite permission नसेल तर ON होणार नाही.
4. ON झाल्यावर फक्त नवीन Usersसाठी Demo आधी Backup Join + `I HAVE JOINED BACKUP` (मॅन्युअल Verify) लागू होईल. जुने Usersची सूट कायम राहील.

## Command (Admin only)

- `/backupgate` – स्थिती / buttons पाहणे
- `/backupgate off` – तात्पुरते OFF करणे
- `/backupgate on` – Channel तपासून पुन्हा ON करणे

## सुरक्षितता

- ON/OFF status Railwayच्या persistent **Local SQLite** मध्ये `backup_join_admin_switch` टेबलमध्ये सेव्ह होतो. Redeploy/Restart नंतरही निवड कायम राहते. मूळ Railway Volume बदलू नका.
- `BACKUP_CHANNEL_REQUIRED=1` हे विद्यमान Railway ENV तसेच ठेवा. Admin OFF हा runtime override आहे. `BACKUP_CHANNEL_REQUIRED=0` असेल तर Admin panelमधून ON करता येणार नाही; आधी Railway ENV=1 करा.
- OFF केल्याने **Daily Database Backup, Encrypted Railway ENV Backup, User Database, Payments, Membership Audits, Turso Sync, Paid/Lifetime Access आणि जुने Demo Records** बंद किंवा delete होत नाहीत.
- OFF असताना नवीन Usersना Backup Channel Joined असे **खोटे Verify** केले जात नाही; ON केल्यावर पुढच्या Demoसाठी पुन्हा नियम लागू होऊ शकतो.
- Telegram Admin callback/command फक्त मूळ Adminच्या **private chat** मधूनच चालते. No public group/channel admin toggle.

**Live Railway/Telegram चाचणी बाकी.** ऑफलाइन automated tests चालवले आहेत; Deploy केल्यावर एका नवीन Test Userवर OFF → Demo → ON → Backup Join → I HAVE JOINED ही प्रक्रिया तपासा.
