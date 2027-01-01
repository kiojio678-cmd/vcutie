# BBC + Album (₹275 Lifetime) — 7-मिनिट Demo आणि Permanent Existing Members

ही आवृत्ती मागील **Backup Channel / Indian Masala membership audit** व One-Time Backup Join कार्यप्रणाली जशीच्या तशी ठेवते. फक्त BBC आणि Album या स्वतंत्र Lifetime समूहांसाठी Demo आणि सदस्य-सुरक्षा जोडली आहे.

## दोन्ही समूह

- BBC Lifetime: `LIFETIME_BBC_CHAT_ID=-1004305251087`
- नवीन Album ₹275 Lifetime: `LIFETIME_ALBUM_CHAT_ID=-1004242344769`
- या ID ही जुनी source defaults आहेत. तुमचे actual समूह बदलले असतील तर योग्य numeric IDs भरा. दोन्ही IDs ₹150 Demo group / ₹300 Main Channelपेक्षा वेगळे असलेच पाहिजेत.

## User कसा वापरेल?

1. Bot च्या Lifetime Plans Menuमध्ये `🎁 7-min BBC Demo` आणि `🎁 7-min Album Demo` दिसतील.
2. नवीन पात्र Userने Demo दाबल्यावर bot आधी त्याची `getChatMember`द्वारे सध्याची सदस्यता तपासेल.
3. **आधीच समूहात किंवा Lifetime entitlementमध्ये असेल तर Demo देणार नाही.** त्याची कायमची नोंद `lifetime_permanent_members` मध्ये केली जाईल.
4. सदस्य नसल्यास 10-मिनिटांच्या वैधतेची, वेगळी 1-member invite link मिळेल.
5. Join Event मिळाल्यावर किंवा botच्या pending pollingला सदस्यता आढळल्यावर **7-मिनिटांचा Demo** सुरू होईल.
6. Demo वेळ संपल्यावर **फक्त त्या विशेष Demo-recordमधील व्यक्ती**चा प्रवेश बंद करण्याचा प्रयत्न होईल. त्याआधी current group membership + lifetime entitlement + permanent registry पुन्हा तपासली जाईल.
7. Demoदरम्यान Lifetime खरेदीची मंजुरी मिळाल्यास Userला groupमधून **काढले जाणार नाही.**
8. प्रत्येक Userला BBC आणि Album यांचा स्वतंत्र एकेक Demo वापरता येईल; एकच समूह पुन्हा पुन्हा Demo मिळणार नाही.

## जुने / Paid / Permanent सदस्य सुरक्षित

- जुन्या Lifetime groupमध्ये आधीपासून असलेल्यांना **Demo status लावला जात नाही आणि Demo timeoutवर remove केले जात नाही**.
- आधीच्या active Lifetime entitlements कायमच्या आहेत; regular ₹150/₹300 expiryचा या dedicated Lifetime समूहांना उपयोग होत नाही.
- स्कॅनमध्ये मिळालेल्या **ज्ञात User IDs**चा group membership तपासून permanent entry Railwayच्या local DBमध्ये जतन होते व Tursoमधील वेगळ्या `lifetime_permanent_members_v1` tableमध्ये mirroring होते.
- Lifetime groupमध्ये आधीपासून सदस्य असल्याचा पुरावा मिळाल्यावर Adminने चुकून revoke/remove दाबले तरी तो User सुरक्षित ठेवला आहे; API तपासणी अयशस्वी झाली तरी हटविणे थांबते.
- इतर general paid-expiry removalमध्ये Lifetime group IDsवर botचा hard deny आहे.

### महत्त्वाची मर्यादा

Telegram **Bot API संपूर्ण private group/channelमधील hidden जुनी सदस्ययादी काढून देत नाही**. त्यामुळे automatic scanner हा बॉटच्या Railway Databaseमधील ज्ञात IDsची तपासणी करतो, तसेच नवीन `chat_member` घटनांमधून सदस्य नोंदवतो. स्कॅनमध्ये न आलेला अनोळखी जुना सदस्य आपोआप permanent यादीत येईलच असे नाही; मात्र तो या नवीन Demo expiryमुळे remove होणार नाही. कोणताही User बनावटपणे “member” म्हणून दाखवला जात नाही.

## नवीन Railway ENV — Direct Paste

```env
LIFETIME_DEMO_ENABLED=1
LIFETIME_DEMO_MINUTES=7
LIFETIME_DEMO_INVITE_MINUTES=10
LIFETIME_BBC_CHAT_ID=-1004305251087
LIFETIME_ALBUM_CHAT_ID=-1004242344769
```

आधीचे Turso Database URL/Token, Railway Volume `/data`, `BACKUP_CHANNEL_*`, `INDIAN_MASALA_CHAT_ID`, बाकी Paid Plans, QR/UPI आणि Broadcast ENV **बदलायचे नाहीत**.

**Botला दोन्ही Lifetime समूहांमध्ये Admin + Invite Users + Restrict/Ban Users अधिकार द्या.** Demo संपल्यावर केवळ temporary user removal करणे शक्य होईल; चुकून जुन्या permanent सदस्यांना remove करण्यासाठी ही परवानगी वापरली जात नाही.

## Admin Reports व साधनं

- `/lifetimedemostats` — BBC/Album permanent entry, active Lifetime, trial, scan coverage report.
- `/lifetimescan` — बॉटला माहिती असलेल्या User IDsचा मर्यादित scan आत्ताच करा. दर 3 मिनिटांनी आपोआप scan; रात्री 2–5 IST मोठे batches.
- `/lifetimesave 123456789 bbc` — त्या IDचा **LIVE membership तपासल्यानंतरच** permanent entry जतन करा.
- `/lifetimesave 123456789 album` किंवा `/lifetimesave 123456789 both` — आणखी पर्याय.

### Backup

नवीन local `lifetime_permanent_members` व `lifetime_product_demos` tables हे याच `/data/railway_local.db`मध्ये राहतील; मागील पूर्ण Local Restore Bundleमध्ये समाविष्ट होतील. Permanent सदस्यांची नोंद वेगळ्या Turso tableमध्ये mirror होते. यामुळे जुन्या Railway–Turso pairing किंवा payment/subscription tables बदलत नाहीत. **फक्त Cloud mirror = संपूर्ण Local database restore नाही**; मूळ volume व restore bundlesही ठेवा.

## टप्प्याटप्प्याने Test

1. आधी Admin Panel / Database Backup काढा, मग नवीन ZIP त्याच Railway Serviceवर Deploy करा.
2. Existing Lifetime सदस्याने BBC/Album Demo दाबून पाहावा: `permanent` संदेश; नवीन trial link नाही.
3. नवीन Test Userने BBC Demo सुरू करून groupमध्ये join करावे; `Demo started` मेसेज व 7-min नंतर exit तपासा.
4. त्याच Userचा Lifetime Plan 7 मिनिटांच्या आत approved करावा; removal थांबला पाहिजे.
5. `/lifetimedemostats` आणि `/lifetimescan` तपासा. Bot group Admin नसल्यास scanner `unknown` नोंदवेल; कुणाला काढणार नाही.
6. Backup Channel (new users only) आणि main-channel no-broadcast पूर्वीप्रमाणे तपासा.

**Offline tests:** स्थानिक Automated Test Suite पास. Live Telegram/Railway/Tursoवर हे बदल अजून तपासलेले नाहीत.
