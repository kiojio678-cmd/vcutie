# Backup Channel Membership — NEW users only (Updated 16 Oct 2026)

आता **जुन्या databaseमधील Usersसाठी compulsory join नाही**. नवीन ZIP पहिल्यांदा `BACKUP_CHANNEL_REQUIRED=1` असताना सुरू झाल्याच्या क्षणी जुने Users freeze होतात. त्यानंतर बॉटमध्ये आलेल्या NEW Usersना, Indian Masala Deep Linkमधून आलेल्यांसह, Backup Channel Join आवश्यक आहे. Join झाल्यावर bot Telegram `chat_member` eventद्वारे आपोआप Verify करण्याचा प्रयत्न करतो. Event न मिळाल्यास pending Userची कमी वेगाने polling व VERIFY fallback आहे. One-time invite link वापरून join झाल्यासही membership event व get_chat_member तपासणी लागू आहे.

**पूर्ण नवीन सूचना:** `BACKUP_JOIN_NEW_USERS_AUTOVERIFY_MARATHI.md` पहा.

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

Adminने स्वतः `BACKUP_CHANNEL_ID` वर Botला admin केलेले असणे गरजेचे. जुना Railway `/data` Volume व Turso pairing जतन करा. Live verification offline unit testsमधून तपासलेले नाही.
