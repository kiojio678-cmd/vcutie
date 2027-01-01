# एक User ID = एक Summary Row (Fast Local Index)

ही सुधारणा BBC/Album lifetime demo, Marathi ₹150 demo, regular ₹150/₹300 paid plan, BBC/Album lifetime entitlement, permanent registry, Backup Channel आणि Indian Masala निरीक्षण एका **Reporting Row** मध्ये दाखवते. जुन्या Payment, Validity, Demo आणि Member-Removal नियमांमध्ये बदल नाही.

## वेगवान रचना

- Railway `/data/railway_local.db` मधील **SQLite + WAL** हा Bot/Adminचा सर्वात कमी-latency स्थानिक read/write मार्ग आहे. SQLiteमधील **`user_member_index(user_id INTEGER PRIMARY KEY)`** मध्ये प्रत्येक ज्ञात User IDचा एकच Summary Row राहतो.
- जुन्या `users`, `subscriptions`, `demos`, `lifetime_entitlements`, `group_members`, `backup_member_audit` इ. मूळ tables जसेच्या तसे राहतात. *एकाच canonical tableमध्ये सर्व event/payment history दाबून ठेवणे चुकीचे आणि अनेक writesसाठी महाग पडू शकते.*
- मूळ नोंद बदलली की छोटा SQLite Trigger त्या User IDला **`user_member_dirty`** queueमध्ये टाकतो. Background job फक्त बदललेल्या IDsच्या summary rows पुन्हा तयार करतो. सुरुवातीचे ज्ञात IDsही तुकड्यांत तयार होतात. `/memberreport` पूर्ण pending queue refresh करून Export देतो.
- Summaryवरून कोणाला Paid Access द्यायचा, कोणाला Remove करायचे किंवा Membership Verified मानायची, हे **ठरवले जात नाही**. मूळ Turso validity/Telegram live check वापरले जाते.
- मूळ जुन्या usersव्यतिरिक्त Botने पाहिलेल्या Join Eventsचे IDsही वेगळ्या Rowमध्ये येऊ शकतात; त्यामुळे Row count 1,017 पेक्षा मोठा असू शकतो. Telegramचे संपूर्ण लपलेले group-members bot APIमधून मिळत नाहीत.

## Telegram Admin Commands

**खासगी Telegram Admin चॅटमध्ये**:

```text
/memberrow 123456789
/memberreport
/memberindexstats
```

`/memberrow ID` — IDचा नवीनतम एकच row: Marathi ₹150 Demo, BBC Demo, Album ₹275 Demo, Paid/Lifetime, Backup, Indian Masala, Permanent Membership.

`/memberreport` — **सर्व user IDsचा One-Row CSV** Adminला Telegramवर पाठवतो; Excelमध्ये उघडता येतो.

`/memberindexstats` — Indexमधील Rows आणि Pending Update Count.

**Telegram Admin Panel → Reports & Revenue → 📋 All Users One-Row CSV** या बटणानेही CSV मिळतो.

## Admin Web Panel

- Sidebarमध्ये **📋 One-Row Report**.
- URL path: `/member-overview` (फक्त Admin Login).
- User ID/Username/Name Search, Paid/Lifetime/Backup Not Confirmed Filters, 200 rows/page (exportमध्ये सर्व).
- **📥 Download ALL CSV** हे `/member-overview.csv` path वापरते. Export करण्याआधी pending rows update होतात.
- जुना Local volume/Bot DB आधीपासून Railwayमध्ये restore असेल; नवीन Database बनवण्याची गरज नाही.

## ENV (Optional; defaults already काम करतात)

```env
UNIFIED_MEMBER_INDEX_ENABLED=1
UNIFIED_MEMBER_INDEX_INTERVAL_SECONDS=60
UNIFIED_MEMBER_INDEX_BATCH=100
```

हे तुमच्या आधीच्या ID ENVबरोबर वापरा; उदा. `BACKUP_CHANNEL_ID=-1004419682776`, `INDIAN_MASALA_CHAT_ID=-1004427802629`. Group IDs वेगळे असतील तर योग्य IDs भरून Deploy करा. **Bot Token, Turso Token, Railway `/data` Volume, Admin Password किंवा existing paid settings बदलू नका.** Start Command `python main.py`.

## Statusचा अर्थ

| Field | अर्थ |
|---|---|
| Marathi ₹150 Demo, BBC Demo, Album ₹275 Demo | `not_used`, `requested`, `invited`, `active`, `used`, काही वेळा `expired_pending_cleanup` |
| Regular Paid | `active`/`inactive`/`none` + सध्या सक्रिय plan (`150`/`300`) आणि UTC expiry |
| BBC/Album Lifetime Paid | स्वतंत्र paid entitlement flags; त्यांना सामान्य Demo मानत नाही |
| BBC/Album Permanent | Demo cleanupपासून संरक्षित असल्याची registry नोंद; प्रत्यक्ष सध्याचे Telegram Membershipचे पुरावे नाहीत |
| Marathi ₹150/₹300 Group | `recorded_active`/`recorded_left`/`unchecked` — जुनी DB नोंद, प्रत्यक्ष वर्तमान सदस्यत्वाची खात्री नाही |
| Backup / Indian Masala / BBC / Album Group | `member`/`absent`/`unknown`/`unchecked` (जशी शेवटची Bot API तपासणी) |
| `member_of` | Known verified / recorded groupsचा सारांश; सध्याच्या live Telegramवरील पूर्ण सदस्ययादी नाही |

**`unchecked` किंवा `unknown` म्हणजे `not joined` नव्हे.** सदस्यत्वाचे निकाल `refreshed_at`पर्यंतचे Snapshot आहेत; जवळच्या real-time बदलासाठी live Telegram check हवा. नवीन Userची compulsory Backup Join/AutoVerify व्यवस्था तशीच चालू राहते.

## Backup, Test आणि मर्यादा

- Derived indexचे tables Railwayच्या पूर्ण local SQLite backup bundleमध्ये येतील. आधीचा Local DB + validity journal + identity जतन करणे आवश्यकच आहे.
- Tursoकडेच authoritative subscription validity राहते; Unified Reportच्या प्रत्येक बदलासाठी cloud call पाठवलेला नाही. स्वतंत्र जुना `backup_member_audit` Turso mirror पूर्ववत चालतो.
- Report आणि CSV Adminपुरते मर्यादित आहेत; Usersना कोणताही Broadcast/SMS/DM होत नाही.
- CSVच्या untrusted usernamesमध्ये Excel formula injection रोखण्यासाठी text escape केले जाते.
- 22 Offline tests (`python -m unittest -q test_user_member_index.py`) पास; Railway, Turso, Telegramचे **Live Test झालेले नाही**. वेब Flask runtime या work environmentमध्ये उपलब्ध नसल्याने Web Pageचे end-to-end test झालेले नाही; source/compile तपासणी झाली आहे.
