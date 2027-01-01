# BBC आणि Album ₹275 Lifetime — Admin Activation + Demo by User ID

या अपडेटमध्ये FINAL Railway/Turso bot मधील बाकी सर्व फीचर्स जशीच्या तशी ठेवली आहेत. **नवीन Railway ENV variable लागत नाही.**

## Admin — Payment & Plans

1. Telegram Bot मध्ये Admin म्हणून `/panel` उघडा.
2. **💳 Payments & Plans** मध्ये जा.
3. आता खालील नवीन Buttons मिळतील:
   - **✅ Activate BBC • User ID** — BBC ₹399 Lifetime सक्रिय करा.
   - **✅ Activate Album ₹275 • ID** — Album ₹275 Lifetime सक्रिय करा.
   - **♾️ Activate Both • User ID** — दोन्ही Lifetime Groups सक्रिय करा.
   - **🔎 Lifetime Status • ID** — Userची BBC/Album active स्थिती + Demo history तपासा.
4. Plan निवडल्यानंतर numeric `USER_ID` पाठवा आणि **✅ Confirm** दाबा.
5. Userच्या lifetime entitlement मध्ये नोंद जतन होईल आणि बॉट त्याला स्वतःची Join Link Telegramवर पाठवण्याचा प्रयत्न करेल. Userने bot सुरू केला नसेल किंवा block केले असेल तर automatic DM मिळणार नाही; पण entitlement जतन होईल व Adminला चेतावणी दिसेल.
6. **💎 Paid Members** मध्ये **🎬 BBC Active List** व **📂 Album ₹275 Active List** स्वतंत्रपणे दिसतील. `♾️ BBC / Album Lifetime` Centerमध्येही Users/Plan shortcuts आहेत.

## Admin — Demo Center

1. `/panel` → **🎁 Demo Center**.
2. Marathi Demoचा जुना Button तसेच राहतो.
3. नवीन: **🎬 BBC Demo • User ID**, **📂 Album ₹275 Demo • ID**.
4. User ID → Confirm. फक्त पात्र Userला त्या Groupची वेगळी, मर्यादित Demo Link तयार करून DM केली जाईल.
5. Demo Join झाल्यानंतर **7 मिनिटांचा** Timer. अलीकडे किंवा आधी Demo वापरलेल्या Userसाठी मूळ cooldown/one-use नियम कायम.
6. **BBC Demo Sessions** आणि **Album Demo Sessions** हे स्वतंत्र status/reports पाहण्यासाठी Buttons आहेत.

## User — Plans आणि Demo

- Userला Payment / Planच्या स्क्रीनवरून `♾️ BBC / Album Lifetime Plans` उपलब्ध आहेत; नियमित ₹150/₹300 Payment Details screenवर BBC आणि ₹275 Album Plansचे थेट Buttons जोडले आहेत.
- Active Marathi Paid Userलाही Lifetime Plansचे स्वतंत्र Button उपलब्ध आहे.
- **🎁 FREE DEMO** menu उघडल्यावर तीन स्वतंत्र पर्याय दिसतील: `Marathi ₹150 Demo`, `BBC 7-min Demo`, `Album ₹275 7-min Demo`. Userने स्वतः निवडायचे आहे; प्रत्येकाची पात्रता स्वतंत्र तपासली जाते.
- जुना `/demo` Command आणि काही जुने deep-link flows मूळ Marathi Demoप्रमाणेच काम करतात.

## Database / सुरक्षा

- BBC/Album Lifetimeचा डेटा विद्यमान `lifetime_entitlements`मध्ये जतन होतो, **Regular ₹150/₹300 Subscription बदलत नाही**.
- Manual Admin Activation म्हणजे **सदस्यत्व देणे**, Payment झाल्याचा पुरावा नाही. त्यामुळे Revenue / Payment Ledgerमध्ये खोटे व्यवहार जोडले जात नाहीत.
- Userकडे आधी BBC Lifetime paid असेल आणि तुम्ही Combo दिला, तर **त्याच्या BBC मूळ paid record/source/dateमध्ये बदल होत नाही**; फक्त Albumची उणीव असल्यास नवीन entitlement दिले जाते.
- नवीन Summary `user_member_index`मध्ये Lifetime माहिती दिसेल (`/memberrow USER_ID`, `/memberreport`). हा Read-Only Cache आहे; Membershipचा निर्णायक पुरावा नाही.
- आधीच Lifetime समूहात असलेला User permanent protectionसह सुरक्षित आहे; त्याला Demoमार्फत काढले जाणार नाही. Unknown membership म्हणजे NOT joined असे गृहीत धरले जात नाही.
- नवीन Demo Link कोणालाही forwarding करता येते; `member_limit=1` हा User-ID-locked invite नाही. म्हणून Userला स्वतःच्या बॉट DMवरून Join करायला सांगा.
- बॉट दोन्ही समूहांत Admin असणे आवश्यक आहे (Invite Users; Demo expiryसाठी Ban/Restrict Users).
- जुन्या Railway `/data` Volume, Turso URL/token, ENV आणि pairing बदलू नका.

## मुख्य Commands

- `/panel` — Admin Panel
- `/lifetimegrant USER_ID bbc|album|combo` — जुना manual lifetime grant पर्याय
- `/lifetimeuser USER_ID` — Lifetime entitlement status
- `/lifetimedemostats` — BBC/Album Demo/permanent summary
- `/memberrow USER_ID` — Unified one-row details

## Testing

Offline: `236 passed, 28 subtests passed` (पूर्ण suite). वास्तविक Railway/Telegram/Tursoवर end-to-end चाचणी केलेली नाही. Production deployपूर्वी जुन्या Databaseचा Full Bundle Backup घ्या. एका नवीन Test Accountवर activation/demo पूर्ण प्रक्रिया तपासा.
