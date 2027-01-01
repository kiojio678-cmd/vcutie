# New Users Only — Backup Channel Automatic Verification

## अपेक्षित वर्तन

**Existing Users**: नवीन ZIP पहिल्यांदा `BACKUP_CHANNEL_REQUIRED=1` सह सुरू होताना Railway local DB च्या `users` आणि `subscriptions` मधील *त्या क्षणी* अस्तित्वात असलेल्या User IDs ची snapshot घेतली जाते. ही यादी पुन्हा पुन्हा बदलली जात नाही. **या जुन्या Usersना `/start`, Free Demo, Premium किंवा Indian Masala वापरताना Backup Channel Joinची अट नाही.** Adminलाही अट नाही.

**New Users**: snapshot नंतर येणाऱ्या नवीन IDना Backup Channel जॉईन करावा लागतो. आधीच Channelमध्ये सदस्य असलेला नवीन user `/start` केल्यास त्याचे membership थेट तपासले जाते व मुख्य menu लगेच उघडतो. Join करायचा असेल तर `/start` केल्यानंतर `JOIN BACKUP CHANNEL` बटण दिसते.

**Auto Verification**: नवीन userने Link दाबून channelला join केले की Telegramचा `chat_member` update (जोडलेला `ChatMemberHandler`, `allowed_updates=Update.ALL_TYPES`) त्या User IDवरून तपासला जातो. यामध्ये **single-use invite link**मधून केलेले join देखील येऊ शकतात: membership तपासणी linkचा token न वापरता थेट User IDने `get_chat_member` द्वारे केली जाते. Userने आधी बॉटमध्ये `/start` केलेला असेल, तर Verified message + Bot Main Menu/भाषा निवड/Indian Masalaचा आधीचा `/start` deep-link **आपोआप पुढे सुरू होतो**. `VERIFY` बटण दाबणे आवश्यक नाही. बॉटने Telegramचा हा update मिळाला नाही तर दर 15 सेकंदाला फक्त थांबलेल्या नवीन Usersची मर्यादित batch पुन्हा तपासली जाते. काही सेकंद उशीर होऊ शकतो; क्षणात verification होण्याची हमी देता येत नाही. Userला fallback `VERIFY` बटण उपलब्ध असते.

**Join Requests**: प्रलंबित join request म्हणजे अजून सदस्यत्व नाही. Request approval आणि प्रत्यक्ष membership मिळाल्यानंतरच verification होते. Botला Backup Channelमध्ये *Admin* केले पाहिजे. Updates मिळत नसतील तर poll किंवा Userचा पुढचा `/start`/VERIFY तपासणी करेल.

**अट कायम**: फक्त एकदा Verified करून कायम whitelist नाही; नवीन userने Channel सोडल्यास त्याच्या पुढील बॉट interactionवर पुन्हा membership तपासली जाते. जुने Users मात्र snapshotमुळे नेहमी exempt राहतात. Existing Usersचा paid plan, validity, timers आणि current Turso pairing बदलत नाही.

**Private messages**: बॉटकडे पूर्वी `/start` करून verificationची वाट पाहणाऱ्या Userलाच auto-verified DM जातो. फक्त चॅनेलला Join केलेल्या अनोळखी व्यक्तींना unsolicited मेसेज जात नाही. Botची `ChatMember` notifications channel postsना broadcast करत नाहीत.

## Railway ENV (existing values overwrite/replace; duplicate keys नको)

```env
BACKUP_CHANNEL_REQUIRED=1
BACKUP_CHANNEL_NEW_USERS_ONLY=1
BACKUP_CHANNEL_AUTO_VERIFY=1
BACKUP_CHANNEL_ID=-1004419682776
MAIN_CHANNEL_BACKUP_LINK=https://t.me/+nV0FWY0l_icxMjRl
BACKUP_GROUP_LINK=https://t.me/+nV0FWY0l_icxMjRl
BACKUP_CHANNEL_VERIFY_POLL_SECONDS=15
BACKUP_CHANNEL_POLL_BATCH_SIZE=15
MAIN_CHANNEL_AUTO_BROADCAST_ENABLED=0
DAILY_CONTENT_UPDATE_ENABLED=0
```

**नवीन database तयार करू नका.** जुना Turso URL, token आणि जुना Railway persistent `/data/railway_local.db` कायम ठेवा. Backup घेतल्याशिवाय deploy नको. This new-only cutoff is stored in the *local* database as `backup_gate_legacy`, `backup_gate_rollout`, and `backup_gate_new`; complete `.db.bundle.zip` backups preserve them. If an older backup predating the rollout is restored, cutoff data may also be rolled back and requires a fresh review.

## Test Plan

1. जुना databaseमध्ये आधीच असलेल्या User IDवरून `/start indianmasala_demo`: **no join prompt**.
2. नवीन ID `/start`: Channel नसल्यास Join button, मग Channel join, Telegram event मिळाल्यास **automatic Verified + Menu**.
3. नवीन ID `/start indianmasala_demo`: join झाल्यावर **automatically resumes Indian Masala intent**; pending demo validity जतन.
4. One-use linkवरून channelला join करणारा `pending` user: वहीच verification.
5. Already a member असलेला नवीन user `/start`: थेट menu, extra verify नाही.
6. Join request आहे पण मंजूर नाही: verify **नाही**; approvalनंतर verify.
7. Botला Admin permission नाही, channel ID चुकीचा, किंवा API error: नवीन user अडकून ठेवला जाईल; जुना user नाही.
8. `/start` नंतर Railway restart, मग Channel join: pending recordमुळे auto verify.
9. Main Channelला पोस्ट केल्यावर private broadcast **0**; `/broadcastallusers` हा manual, स्वतंत्र.

## मर्यादा

- Telegram Events आणि Bot API responseवर verificationचा वेळ अवलंबून आहे. Bot बंद असताना event गहाळ होऊ शकतो; त्यामुळे throttled poll व manual VERIFY fallback आहे.
- Userने कधीही बॉट सुरूच केलेला नसेल तर फक्त Channelला join झाल्यामुळे त्याला नवीन Bot स्वतःहून DM पाठवू शकत नाही. पुढील `/start`वर verification आपोआप होते.
- Website आणि बाहेरील Telegram groups हे Telegram Botच्या private chat gateपासून स्वतंत्र आहेत; इथे त्यांची सक्ती बदललेली नाही.
- Existing usersची snapshot प्रथम enabled deploymentवेळी घेतली जाते. सध्याच्या Railway local DBमध्ये ज्यांची नोंद नाही ते नवीन user म्हणून धरले जातील.
- Restricted/closed Channel किंवा अन्य Telegram content moderationचा bypass होत नाही; Telegram policyनुसार सामग्री ठेवा.
