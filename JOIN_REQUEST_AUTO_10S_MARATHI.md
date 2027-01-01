# Indian Masala Join Request — Automatic Personal DM (10 seconds)

**Scope:** फक्त `JOIN_REQUEST_DM_CHAT_ID=-1003913703210` या Groupमध्ये **सध्या Pending Join Request** असणारे User IDs. सर्व Group Members, आधीच Approved Users किंवा इतर Bot Users यांना Bulk DM नाही.

## बदल

- एकाच Pending Request User IDला **फक्त एकदा** Welcome/Offer DM. पुढच्या Scan, Start, App/Railway Restartनंतर duplicate नाही.
- जुन्या `join_request_dm_sent` history मधील यापूर्वी मेसेज गेलेल्या व्यक्तींना पुन्हा DM पाठवला जाणार नाही.
- एक outgoing DM attempt **किमान 10 सेकंदांनी**; छोटे batches आणि प्रत्येक 30sला नव्या Pending Requestsचा Scan. याचा अर्थ प्रत्यक्ष Telegram delivery दर 10 सेकंदांनी हमखास होईल असे नाही.
- Active ₹150/₹300 Paid Users आणि BBC/Album Lifetime Usersना वगळण्याची Setting ON.
- डिलिव्हरीची खात्री मिळण्याआधी Process बंद झाला तर `sending`/`send_uncertain` नोंद पुन्हा ऑटो पाठवत नाही; Adminने तपासणे आवश्यक.
- Telegram `FloodWait` आल्यास वाट पाहणे; `PeerFlood`/Spam restriction आल्यास Worker OFF. Telegramने Pending Requestsना DM पाठवण्यासाठी पूर्ण मोकळीक दिलेली नाही.
- Adminचा Stop आदेश पुढील Userच्या मेसेजपूर्वी तपासला जातो.
- Join Requests **Approve/Reject** होत नाहीत; फक्त pending list वाचून DM पाठवण्याचा प्रयत्न होतो.

## Admin Panel

`/panel` → **💎 Paid Members** → **📨 Join Request • Auto DM**

तेथे `👁️ DM Message Preview`, `▶️ Start Background DM`, `⏹ Stop Background DM`, `🔄 Refresh Status` असे पर्याय.

Commands: `/joinreqdmstatus`, `/joinreqdmstart`, `/joinreqdmstop`

## Railway Variables

```
JOIN_REQUEST_DM_CHAT_ID=-1003913703210
JOIN_REQUEST_DM_AUTO_START=1
JOIN_REQUEST_DM_DELAY_SECONDS=10
JOIN_REQUEST_DM_SCAN_SECONDS=30
JOIN_REQUEST_DM_MAX_PER_RUN=20
JOIN_REQUEST_DM_SKIP_ACTIVE_PAID=1
BOT_USERNAME=Marathipaidbot
JOIN_REQUEST_DEMO_PAYLOAD=indianmasala_demo
MAIN_CHANNEL_BACKUP_LINK=https://t.me/+nV0FWY0l_icxMjRl
JOIN_REQUEST_DM_TEXT=
```

`JOIN_REQUEST_DM_TEXT` मध्ये **जुना वेगळा मेसेज असेल तर तो रिकामा करा किंवा जुनी Variable हटवा.** Default text खालीलप्रमाणे लागू होईल. Botवर `PERSONAL_SESSION`, `TELEGRAM_API_ID`, `TELEGRAM_API_HASH` आधीच योग्य असणे आवश्यक.

**Deploy दरम्यान:** आधी `/joinreqdmstop` वापरा; जुना Railway Volume `/data` न बदलता ZIP Deploy करा; नवीन ENV भरल्यानंतर `/panel` मध्ये Preview तपासा. `JOIN_REQUEST_DM_AUTO_START=1` असल्यास Service Bootनंतर worker स्वतः सुरू होईल. नको असल्यास `JOIN_REQUEST_DM_AUTO_START=0` आणि Admin Stop वापरा.

## नवीन Default DM Text

Hiiii 👋🔥

मी Indian Masala – Main Group चा Admin आहे 👑

😍 आपली Indian Masala Paid Premium Group साठी Join Request आली आहे.

🎁 7 मिनिटांचा FREE Demo पाहायचा आहे?
Demo पाहण्यासाठी Bot Start करा 👇
https://t.me/Marathipaidbot?start=indianmasala_demo

🔥 अनेक Premium Groups Available
💰 Plans फक्त ₹150 पासून
💎 ₹300 मध्ये Full Premium Access
⏳ 30 Days Membership

🔔 नवीन Backup Channel Join करा 👇
https://t.me/+nV0FWY0l_icxMjRl

Interested असाल तर फक्त “YES” पाठवा ✅
मी Groups List + Full Details पाठवतो ❤️

— Admin, Indian Masala 👑

## डाटाची सुरक्षा

- `join_request_dm_sent` आणि `join_request_dm_state` नोंदी मूळ Railway Local Databaseमध्येच राहतात; त्याच Railway Volumeचा वापर करा.
- History नवीन ZIPमुळे मिटत नाही. मागील `Unique users messaged: 336` हे IDs Local Databaseमध्ये असतील तर त्यांना पुन्हा DM जाणार नाही.
- Session/API Hash/Token चॅटमध्ये किंवा सार्वजनिक ZIPमध्ये समाविष्ट करू नका.
- **Telegram Personal Accountला Spam/Rate Limits असतात.** 10 सेकंद delay असल्याने प्रतिबंध होतच नाही असा अर्थ नाही; अपेक्षित नसलेले मेसेज पाठवू नका.

## चाचणी

Offline tests Fake Telegram clients व Local SQLiteवर आहेत. Railway, Telegram Personal Session, actual DM deliverability किंवा Tursoवर Live Test केलेली नाही. प्रथम नियंत्रणाखाली एका नवीन Pending Request Userवर चाचणी करा.
