# Backup Channel Member Audit — Railway + Turso (माहिती आणि सेटअप)

ही आवृत्ती **फक्त सदस्यत्व निरीक्षण आणि डेटा बॅकअप** यासाठी सुधारलेली आहे. जुना बॉटचा `/start`, one-time invite, new-user-only compulsory backup join, paid validity, payment, Broadcast आणि Channel posting बदललेले नाहीत.

## काय करता येईल?

- बॉटकडे आधीपासून नोंद असलेल्या सर्व Telegram User IDsचा Backup Channelमध्ये सदस्य आहे/नाही/तपासता आला नाही असा तपशील.
- Indian Masala समूहासाठीही तोच तपशील — `INDIAN_MASALA_CHAT_ID` हा **खरा numeric ID** दिला आणि बॉट Admin केला तरच.
- Active ₹150/₹300 paid आणि BBC/Album lifetime entitlement असलेल्या Usersचा Backup Channel join status वेगळा.
- Telegram `chat_member` updates आल्यास बॉटच्या DBमध्ये नसलेल्या नव्या Channel सदस्याचे observed IDही सुरक्षित local stateमध्ये साठवले जाईल. त्यांच्याशी मेसेज / सदस्यत्व बदल केले जाणार नाहीत.
- 180 सेकंदांनी (3 मिनिटांनी) **छोट्या तुकड्यांत** पडताळणी. दिवसा खाजगी User traffic मागील 30 सेकंदांत असेल तर त्या tickची तपासणी सोडली जाते.
- **रात्री 02:00–05:00 Asia/Kolkata** दरम्यान मोठे, मर्यादित batches — एकामागोमाग एका वेळी Known User IDsची शक्य तेवढी पूर्ण पहिली scan; मोठा database असल्यास एकाहून अधिक रात्री लागू शकतात.
- `getChatMember`चे rate limits आणि errors पाळले जातात: API failure = **unknown**, 'not joined' नाही.
- सदस्यत्वाची audit data local `backup_member_audit` SQLite tableमध्ये आणि **Tursoमधील स्वतंत्र `_backup_membership_audit_v1` cache tableमध्ये** (ऐच्छिक) मिरर होते. यासाठी जुन्या Turso subscriptions, owner, pairing, validity tablesमध्ये बदल केलेले नाहीत.
- Local DB मधील audit state आधीच चालणाऱ्या 00:00, 06:00, 12:00, 18:00 IST **Railway restore bundle**मध्ये समाविष्ट राहील. रात्री **04:45 IST** आणखी full Railway local backup + Turso subscription validity snapshot/membership CSV gzip file तयार होऊन adminला पाठवण्याचा प्रयत्न केला जाईल.

## महत्त्वाची Telegram मर्यादा

Telegram Bot API **पूर्ण Channelची अदृश्य जुनी member list देत नाही**. `getChatMember(chat_id, user_id)`ने **माहित असलेल्या User IDs**ची सदस्यता तपासता येते. बॉट Admin असणे आवश्यक. उरलेले `chat_member` events फक्त बॉटला मिळाल्यानंतर दिसतील; बॉटने सुरू होण्यापूर्वीचे सर्व Channel members मागून enumerated मिळत नाहीत. या बॉटमधील 1,017 Usersची संख्या live databaseवर अवलंबून आहे, कोडमध्ये hardcoded नाही.

## Railway ENV — केवळ नवीन values

```env
BACKUP_AUDIT_ENABLED=1
INDIAN_MASALA_CHAT_ID=0
BACKUP_AUDIT_INTERVAL_SECONDS=180
BACKUP_AUDIT_DAY_BATCH=10
BACKUP_AUDIT_NIGHT_BATCH=35
BACKUP_AUDIT_IDLE_SECONDS=30
BACKUP_AUDIT_NIGHT_START_HOUR=2
BACKUP_AUDIT_NIGHT_END_HOUR=5
BACKUP_AUDIT_DAY_RECHECK_HOURS=4
BACKUP_AUDIT_NIGHT_RECHECK_HOURS=8
BACKUP_AUDIT_TURSO_MIRROR=1
BACKUP_AUDIT_TURSO_BATCH=50
BACKUP_AUDIT_NIGHT_BACKUP=1
BACKUP_AUDIT_KEEP_SNAPSHOTS=14
```

`INDIAN_MASALA_CHAT_ID=0` हा deliberate **disabled placeholder** आहे. Invite link (`https://t.me/+...`) किंवा दुसऱ्या groupची शक्य असलेली ID अंदाजे वापरू नका. खरा Indian Masala group/channel ID शोधून येथे भरा. बॉट त्या group/channelचा Admin असावा.

मागील आवृत्तीतील या values कायम ठेवा:

```env
BACKUP_CHANNEL_REQUIRED=1
BACKUP_CHANNEL_NEW_USERS_ONLY=1
BACKUP_CHANNEL_AUTO_VERIFY=1
BACKUP_CHANNEL_ONE_TIME_LINKS=1
BACKUP_CHANNEL_ID=-1004419682776
MAIN_CHANNEL_BACKUP_LINK=https://t.me/+nV0FWY0l_icxMjRl
MAIN_CHANNEL_AUTO_BROADCAST_ENABLED=0
DAILY_CONTENT_UPDATE_ENABLED=0
```

इतर Token/Turso/Volume/QR variables जशाच्या तशा ठेवा. Duplicate keys कॉपी करू नका. `python main.py` हा Start Command.

## Admin-only Commands (खाजगी चॅटमध्ये)

- `/backupmemberstatus` — Known bot usersपैकी verified joined/absent/unknown/unchecked; paid joined/not-joined आकडे; observed events total; last scan.
- `/backupmissingpaid` — Backup Channelमध्ये `absent`, `unknown`, `unchecked` असे दिसणाऱ्या active Paid/Lifetime user IDsमधील पहिल्या 25ची यादी (अनिश्चित statusला 'non-member' समजू नका).
- `/backupmembercsv` — Known users + join-event-only IDsचा CSV report. Backend operationsच्या दरम्यान हा फक्त adminला पाठवला जातो.
- `/backupscan` — तत्काळ **एकच bounded scan batch** चालवतो; लगेच संपूर्ण 1,017 जणांची तपासणी करत नाही. रात्रीची recurring प्रक्रिया उर्वरित तपासणी करते.

## सुरक्षितता

- हे फक्त **read-only Telegram membership queries** आहेत. `ban`, `unban`, `approve`, `remove`, Auto-Broadcast किंवा pay/plan बदल यात जोडलेले नाहीत.
- Cache हे **फक्त reporting/analytics**साठी आहे; बॉटच्या नवीन User verificationचा खरा live API check कायम आहे. Stale cacheमुळे अनधिकृत प्रवेश देऊ नका.
- रात्री तयार होणारा `turso_validity_membership_...json.gz` हा Turso **subscriptions/validity snapshot आहे, पूर्ण Turso database dump नाही**. पूर्ण restorationसाठी Railwayच्या `users_backup_*.db.bundle.zip`मधील local DB + validity journal + identity files जतन करणे अत्यावश्यक आहे.
- Turso mirror fail झाल्यास मुख्य बॉट/validity बंद पडणार नाही. अयशस्वी cloud syncची नोंद admin `/backupmemberstatus`मध्ये दिसेल.
- Turso cloud mirror सदस्यत्व cache फक्त वेगळ्या नावाच्या tableमध्ये आहे. **Original Railway-Turso pairing किंवा टोकन बदलू नका.**
- User IDs आणि paid status असलेले CSV/ZIP **खाजगी** ठेवा; adminच्या Telegram accountमध्ये सुरक्षितपणे जतन करा.

## Test plan

1. जुन्या Userला `/start`: gate बायपास पूर्ववत, auditमध्ये त्याचा join status हळूहळू दिसेल.
2. नवीन Userला वैयक्तिक Backup Channel link -> Join -> auto verify; auditला join event मिळाल्यास लगेच नोंद.
3. `/backupmemberstatus` प्रथम काही `unchecked` दाखवेल; scanनंतर numbers सुधारतील.
4. Admin नसलेल्या channelसाठी scan थांबेल/unknown राहील — खोटी `absent` नोंद नाही.
5. Indian Masala ID दिल्यावर पुन्हा deploy; Indian membership data वेगळा दिसेल.
6. `/backupmembercsv` private report तपासा; `data_source=bot_user` आणि `data_source=join_event_only` नीट वेगळे.
7. 04:45 IST नंतर Adminला cloud read-only snapshot + local full DB bundle मिळाला आहे का पहा; Railway Volumeवर स्वतंत्र backupही सक्रिय ठेवा.
8. Live Telegram/Turso/Railway productionवर चाचणी झालेली नाही — offline testsच केले आहेत.
