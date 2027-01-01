# Backup Channel - Demo आधी manual I HAVE JOINED verification

## User स्क्रीन

Userने **Marathi ₹150 Demo**, **BBC Demo**, **Album ₹275 Demo**, `/demo`, `?start=demo`, किंवा Indian Masala `?start=indianmasala_demo` निवडल्यावर नवीन non-legacy Userला हे दिसेल:

> 🎁 **DEMO मिळवण्यासाठी Backup Channel Join करा!**
>
> 🔔 **JOIN BACKUP CHANNEL** बटण दाबून Channelमध्ये Join व्हा.
> ✅ Join झाल्यावर परत Botमध्ये **I HAVE JOINED BACKUP** दाबा.
> 🔐 Bot बटण दाबल्यावर Telegramवरील actual membership तपासेल.
> 🎬 Membership confirmed झाल्यावर निवडलेला Marathi/BBC/Album Demo entitlement तपासून उपलब्ध असेल तर संबंधित Demo Link देईल.

Buttons:

- 🔔 JOIN BACKUP CHANNEL — user-specific 15-minute invite (if enabled)
- ✅ I HAVE JOINED BACKUP — manual verification and exact selected demo

**Auto verify / auto-DM पूर्ण बंद** आहे; Channel join event केवळ tracking आणि user-specific link बंद करण्यासाठी वापरला जातो. Join केल्यानेच Demo मिळणार नाही; Userने वरचे दुसरे बटण दाबणे आवश्यक. Group demo clock सुरू होण्याची वेळ संबंधित Demo Groupमध्ये प्रवेशानंतर आहे (Backup Channelमध्ये प्रवेशानंतर नाही).

## महत्त्वाचे नियम

1. **Existing Users कायम सूट**: पहिले enable केले तेव्हा `backup_gate_legacy` मध्ये असलेल्या Usersना Backup Join requirement नसेल.
2. **New Usersसाठी Demo-only**: `/start`, Home, Language, Plan Purchase, Payment, Admin आणि वेबसाइट पूर्वीसारखे उपलब्ध आहेत. Demo *मागितल्यावरच* Join requirement दाखवला जातो.
3. **तिन्ही Demo वेगवेगळे**: `demo_pick_marathi` / `life_demo_bbc` / `life_demo_album` यांचा pending intent Railway Local SQLiteमध्ये लिहिला जातो. `I HAVE JOINED` verificationनंतर तोच demo सुरू होतो, दुसरा नाही.
4. **Actual membership आवश्यक**: Join न करता बटण दाबल्यास verification pass होत नाही. Join request pending असेल तर pass होत नाही.
5. **एकदा verified झाल्यावर**: Channelमध्ये असताना पुन्हा वेगळ्या Demoसाठी Join prompt देत नाही; Channel सोडून Demo मागितला तर पुन्हा Join + manual Verify आवश्यक.
6. **One-use invite**: प्रत्येक नवीन Userला short-lived personal URL (`member_limit=1`) देता येते. Chat-member event मिळाल्यास link revoke होतो; अन्यथा Userने Verify दाबल्यावर revoke, अथवा 15 minutes expiry. `member_limit=1` हा simultaneous limit आहे; irreversible one-click token नाही.
7. **Payment / paid validity / permanent lifetime records** अजिबात बदललेले नाहीत. Membership Audit पूर्वीप्रमाणेच पार्श्वभूमीवर चालेल, पण त्याद्वारे Demo आपोआप सुरू होत नाही.
8. Telegram Botला Backup Channelमध्ये **Admin + Invite Users** द्या. Adminच user ID membership check करू शकतो, आणि personal link तयार/रद्द करू शकतो.
9. जुन्या Railway Volume (`/data/railway_local.db`) व Turso credentials कायम ठेवा.

## Railway ENV - फक्त बदलण्याचे

```env
BACKUP_CHANNEL_REQUIRED=1
BACKUP_CHANNEL_NEW_USERS_ONLY=1
BACKUP_CHANNEL_GATE_SCOPE=demo
BACKUP_CHANNEL_AUTO_VERIFY=0
BACKUP_CHANNEL_ID=-1004419682776
BACKUP_CHANNEL_ONE_TIME_LINKS=1
BACKUP_CHANNEL_INVITE_TTL_SECONDS=900
MAIN_CHANNEL_BACKUP_LINK=https://t.me/+nV0FWY0l_icxMjRl
BACKUP_GROUP_LINK=https://t.me/+nV0FWY0l_icxMjRl
```

`BACKUP_CHANNEL_GATE_SCOPE=demo` असल्यास कोड `BACKUP_CHANNEL_AUTO_VERIFY=1` जुना Railway ENV राहिला तरी auto verification बंद ठेवतो; तरी ENV बदलणे योग्य.

## Runtime Error निराकरण

`IntegrityError: UNIQUE constraint failed: user_member_dirty.user_id` हा SQLite dirty-index trigger conflict होता. जुन्या `INSERT OR IGNORE` triggerला outer SQL `ON CONFLICT DO UPDATE`चा conflict policy override करत होता. नवीन ZIP प्रत्येक startupला trigger पुन्हा तयार करून explicit `ON CONFLICT(user_id) DO NOTHING` वापरतो, त्यामुळे त्याच Userची पुन्हा-पुन्हा update झाल्यावर duplicate queue error टळतो. Source payment / subscription tableचे schema किंवा rows delete होत नाहीत.

## Testing

Offline unit suite चालवण्याची command: `PYTHONPATH=. python -m unittest discover -s tests -v`.

*हे Telegram/Railway live test नाही.* नवीन Accountने `/start` → FREE DEMO → BBC Demo → Join Channel → I HAVE JOINED BACKUP → BBC Demo Link असा प्रवाह live तपासा. त्यानंतर Album आणि Marathiच्या स्वतंत्र Demo प्रवाहांची चाचणी घ्या.
