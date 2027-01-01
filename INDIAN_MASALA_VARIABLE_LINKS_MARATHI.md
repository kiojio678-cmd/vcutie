# Indian Masala — Variable Links for Join Request DM & Follow-up

ही आवृत्ती `telegrambot_FINAL_IndianMasala_JoinRequest_Followup10sec.zip` वर आधारित आहे.

## Railway Variables (फक्त या नावाच्या values बदला)

```env
# Join Request DM + Join Request Follow-up साठी एकच Demo Link
INDIAN_MASALA_DEMO_LINK=https://t.me/Marathipaidbot?start=indianmasala_demo

# पहिला DM + Follow-up + सार्वजनिक Backup Channel बटणांसाठी मुख्य Link
MAIN_CHANNEL_BACKUP_LINK=https://t.me/+nV0FWY0l_icxMjRl

# जुन्या इतर स्क्रीन्ससाठी fallback; नवीन Backup Link बदलल्यास हेसुद्धा बदला.
BACKUP_GROUP_LINK=https://t.me/+nV0FWY0l_icxMjRl

# OPTIONAL: वेगळ्या Main Groupची URL दाखवायची असेल तरच सेट करा.
# (जुनी Group URL default म्हणून वापरलेली नाही.)
INDIAN_MASALA_MAIN_GROUP_LINK=

# Bot message बदलायचा नसेल तर रिकामी ठेवा.
JOIN_REQUEST_DM_TEXT=
BOT_USERNAME=Marathipaidbot
JOIN_REQUEST_DEMO_PAYLOAD=indianmasala_demo
```

**Railway मधील `Variables` बदलल्यानंतर Redeploy / Restart करा.** आधीच पाठवलेले संदेश Telegramमध्ये बदलणार नाहीत; नंतर पाठवले जाणारे DM आणि Follow-up नवीन URL वापरतील.

## काय automatic बदलते?

- `JOIN REQUEST PERSONAL DM` चा Demo Link व Backup Channel Link.
- `/panel` → Paid Marathi → Join Request → Message Preview मधील Link.
- `/panel` → Follow-up Center मधील Join Request Follow-up Message आणि Preview.
- Follow-up Telegram बटणांचा Demo / Backup Link.
- Demo पूर्ण झाल्यानंतरच्या Follow-upमधील Backup Link.
- सार्वजनिक Main Channelच्या Backup बटणासाठी `MAIN_CHANNEL_BACKUP_LINK` आधीपासून वापरला जातो.

## स्वतःचा DM मजकूर (Optional)

`JOIN_REQUEST_DM_TEXT` मध्ये custom message ठेवत असाल तर पूर्ण URL hardcode न करता हे tokens वापरा:

```text
Hiiii 👋🔥
Indian Masala Premium Join Request आली आहे.
🎁 Demo: {DEMO_LINK}
🔔 Backup Channel: {BACKUP_LINK}
```

Main Groupची नवीन link वापरायची असल्यास `INDIAN_MASALA_MAIN_GROUP_LINK` ENV भरा आणि custom text मध्ये `{MAIN_GROUP_LINK}` वापरा. ती Variable रिकामी असेल तर placeholder असलेली ओळ काढली जाईल.

`JOIN_REQUEST_DM_TEXT=` रिकामे ठेवले तर default Hiiii Indian Masala message वापरला जाईल, त्यात variables replace होतील. आधीचे ओळखीचे जुन्या Group/Backup URLचे hardcoded mentionsही नवीन Backup URLने replace होतात. इतर custom hardcoded URLs automatic ओळखणे शक्य नाही—अशा URLs काढून tokens वापरा.

## लक्षात ठेवा

- Railway Variables बदलल्यानंतर Bot Redeploy आवश्यक आहे. Variables बदलल्यामुळे चालू Processच्या Environmentमध्ये आपोआप नवीन values येत नाहीत.
- `INDIAN_MASALA_DEMO_LINK` हा आपल्या actual Botचा valid `?start=indianmasala_demo` deep link ठेवा. Payload बदलायचा असल्यास `JOIN_REQUEST_DEMO_PAYLOAD` आणि Bot start handling सुसंगत ठेवा.
- `INDIAN_MASALA_GROUP_LINK` या जुन्या Variableमधील retired link DMमध्ये आपोआप वापरली जाणार नाही.
- नवीन लिंकमुळे जुनी DM history, paid plans, local/Turso DB, user validity किंवा backups बदलत नाहीत.
- Bulk sendingच्या Telegram limits लागू राहतात. हे फक्त संदेशातील URLs बदलते.

## चाचणी

Deploy नंतर `/panel` → Join Request → **DM Message Preview** आणि `/panel` → **Follow-up Center** → Preview उघडून दोन्ही ठिकाणी योग्य नवीन लिंक्स आहेत याची खात्री करा. असहमत/नवीन लोकांना थेट चाचणी म्हणून DM पाठवू नका.
