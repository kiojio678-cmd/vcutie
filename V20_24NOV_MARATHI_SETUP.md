# Indian Masala Main Bot v20 — 24 November 2026

## काय कायम ठेवले?
- v19 Two-Way Customer/Support Bridge (Admin Reply -> New Demo Bot -> Customer)
- v16 Main Bot Broadcast/Sub Group Posts आणि सर्व Public Plan/Payment Buttons
- जुने Payment, Membership, Turso, Backup, Daily Broadcast Toggle व इतर Main Bot Functions

## काय दुरुस्त केले?
1. Storage Group मधील Video Copy Link जुन्या Bot च्या Personal Chat मध्ये Paste करा.
2. जुना Bot Photo+Caption किंवा फक्त Caption मागेल.
3. Confirm करा. Sub Group ला Photo/Caption व सर्व जुनी Buttons जातील.
4. WATCH FULL DEMO हा HMAC-signed link आहे: New Bot Original Video/Caption थेट Private Storage Group मधून Copy करेल.
5. जुन्या Video ची New Bot Database मध्ये आधी नोंद असणे आता आवश्यक नाही, पण New Bot ला Storage Group/Message Access हवा.
6. नवीन `/videopoststatus` (Old Bot): Env, Group Admin, Video Selected, Preview, Signed Link Settings दाखवतो.

## 101+ दिवस / Manual Group Access
- दोन विशेष Groups: `VALIDITY_100_GROUP_1_ID`, `VALIDITY_100_GROUP_2_ID`.
- 101 **पूर्ण** दिवस किंवा अधिक शिल्लक असलेल्यांच्या Join Requests Auto-Approve.
- 100 पूर्ण दिवस किंवा कमी असतील तर Join Request Pending (Auto-Approve नाही).
- Active Manual Grant असल्यास त्याच specific Group साठी 30 Days/Permanent Override.
- इतर सर्व सामान्य Premium Groups चे existing approvals/validity rules बदललेले नाहीत.
- Paid Recovery, /where आणि paid plan invite generator मधून 100+ नियम bypass होऊ नये म्हणून guard आहे.
- `/groupaccess USER_ID CHAT_ID 30d` किंवा `/groupaccess USER_ID CHAT_ID permanent`
- `/groupgrants USER_ID` व `/grouprevoke USER_ID CHAT_ID`
- `/validity100 USER_ID` किंवा `/validity100` (दोन्ही Groups च्या IDs तपासण्यासाठी)
- 30-Day Grants expiry नंतर automatic cleanup दर तासाला; आधीपासून अन्य paid entitlement असल्यास सदस्याला काढणार नाही.
- Manual Grant स्वतः Payment/Revenue/Plan validity बदलत नाही.

## Railway OLD Main Bot — Variables
```
SUB_GROUP_ID=-1004399323204
DEMO_STORAGE_GROUP_ID=-1004430701682
DEMO_ASSISTANT_USERNAME=Newdemovideobot
DEMO_GROUP_POST_ADMIN_IDS=5218050237,803653538,5227872013
SPECIAL_GROUP_ACCESS_ADMIN_IDS=5218050237,803653538,5227872013
VALIDITY_100_GROUP_1_ID=0
VALIDITY_100_GROUP_2_ID=0
```
`VALIDITY_100_GROUP_1_ID` व `_2_ID` मध्ये **तुमच्या दोन खऱ्या Premium/Special Group IDs** (negative `-100...`) भरा. `0` हा Disabled Placeholder आहे. त्या दोन IDs दिल्याशिवाय 101+ Rules Active होत नाहीत. Storage Group आणि Public Sub Group हे दोन IDs इथे चुकून टाकू नका, जोपर्यंत त्यांच्यावर तो नियम हवा नाही.

जुन्या Main Bot मध्ये `DEMO_BRIDGE_SECRET` (किमान 32 characters) आधीपासून असावा. **नवीन Bot मध्येही तंतोतंत तोच Secret** असावा. जुने BOT_TOKEN, Payment/Turso/Railway Database Variables बदलू नका.

## Railway NEW Demo Bot
```
DEMO_STORAGE_GROUP_ID=-1004430701682
DEMO_POST_GROUP_ID=0
```
`DEMO_BRIDGE_SECRET` जुना Main Bot सारखाच. जुना Railway Persistent Volume `/data`, Backup Keep=2, Admin Stats आणि Support Router जसाच्या तसा ठेवा.

## Admin Commands / चाचणी
1. जुन्या Main Bot: `/videopoststatus` -> Green Checks / Error कारण
2. नवीन Bot: `/democheck g123` -> g123 म्हणजे त्या Storage Post चा Message ID 123; Original Video + Caption Admin ला Copy होतो.
3. जुना Main Bot: Storage Group Video वर Copy Link -> Paste -> Photo+Caption -> Confirm.
4. वेगळ्या Telegram ग्राहक Account वरून Watch Button tap -> New Bot Start -> Video.
5. जुन्या Main Bot: `/validity100`, `/validity100 USER_ID`, `/groupaccess USER_ID CHAT_ID 30d`, `/groupgrants USER_ID`.

## महत्त्वाचे: Code Version
हा v20 **येथे उपलब्ध v19 Source वरून** बनवला आहे. दुसऱ्या Chat मधील 24-Nov-2026 ची `IndianMasala_24Nov2026_100Day_ManualGroupAccess_ONLY_CHANGED.zip` ही मूळ ZIP इथे मिळालेली नाही. तिचे काही अतिरिक्त बदल असतील तर त्यांचे अक्षरशः Merge झाल्याची हमी नाही. GitHub वर आधीपासून त्यानंतरचे नवे बदल असतील तर Complete ZIP ने Blind Replace करू नका. `ONLY_CHANGED` ZIP मधील बदल तुमच्या latest Source सोबत Compare/Merge करा.

## Verification
Offline tests: 101+ threshold, 100 days denial, monthly/permanent grants, admin IDs, Telegram link group validation, signed deep link HMAC, photo/confirm with existing buttons, and join request priority. Syntax checks passed. Actual Telegram/Railway deploy and paid DB sync have NOT been performed.

Only post material you are authorized to distribute, and comply with Telegram's terms and applicable law.
