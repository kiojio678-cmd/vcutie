# Main Channel पोस्टवर Backup Channel Button

Admin Panel → Broadcast → **Post to Main Channel** मध्ये आता:

- 🎁 FREE DEMO — बॉटची `?start=demo` लिंक
- 💎 GET PREMIUM — बॉटची `?start=premium` लिंक
- 🔔 JOIN THE BACKUP CHANNEL — नवीन backup channel/group invite
- 🌐 PURCHASE PLAN FROM WEBSITE — बॉटची `?start=websitebuy` लिंक
- 🌐 भाषा / Language — बॉटची `?start=language` लिंक

Backup linkचा क्रम: `MAIN_CHANNEL_BACKUP_LINK` (सेट असल्यास), नाहीतर `BACKUP_GROUP_LINK`, नाहीतर आधी दिलेली `https://t.me/+9J1w-n0eolk5MzZh` लिंक. **ही लिंक तुमच्या backup channelचीच आहे याची खात्री करा**; वेगळी असेल तर `MAIN_CHANNEL_BACKUP_LINK` बदला. Link चुकीची असल्यास Post प्रकाशित होणार नाही.

Railway Variables (इतर variables न बदलता):

```env
MAIN_CHANNEL_BACKUP_LINK=https://t.me/+9J1w-n0eolk5MzZh
MAIN_CHANNEL_AUTO_BROADCAST_ENABLED=0
DAILY_CONTENT_UPDATE_ENABLED=0
```

Main Channel admin flow: Adminचा Text/Photo/Video/Document → Preview → `✅ POST TO MAIN CHANNEL` → पोस्ट फक्त Main Channelमध्ये जाते. **या Admin actionमधून Userला private broadcast होत नाही.** Automatic channel listener ON असताना accidental DMs होऊ नयेत म्हणून UI posting थांबवते; `MAIN_CHANNEL_AUTO_BROADCAST_ENABLED=0` करून Redeploy आवश्यक आहे.

स्वतंत्र **`/broadcastallusers`** command बदललेली नाही. ती adminने स्वतंत्रपणे confirm केल्यावरच वापरायची.

Start: `python main.py` (जुना `/data` persistent volume आणि Turso database कायम ठेवा). प्रत्यक्ष Telegram / Railwayवर run केलेले नाही; offline tests पहा.
