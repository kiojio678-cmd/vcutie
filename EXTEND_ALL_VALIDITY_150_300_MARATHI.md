# Admin Panel — ₹150 / ₹300 Extend ALL Validity (सुरक्षित Bulk Extension)

## नवीन पर्याय

`/panel` → `📅 Validity Control` **किंवा** `💎 Paid Members`:

- `➕ Extend ALL ₹150`
- `➕ Extend ALL ₹300`

प्रक्रिया: Plan निवडा → `+7 / +15 / +30 / +60 Days` निवडा → Previewमध्ये पात्र Usersचा **अचूक आकडा** पहा → `✅ CONFIRM` दाबा.

**Confirm दाबण्यापूर्वी कोणाचाही Validity बदलत नाही.** Custom days साठी `/extendall 150 45` किंवा `/extendall 300 45` वापरा आणि त्यानंतरही Confirm दाबा. दिवसांची मर्यादा: 1–3650.

## कोणत्या Usersना मुदतवाढ मिळेल?

- संबंधित ₹150/₹300 Subscription **आत्ता सक्रिय आणि अजून Expire न झालेली** असावी.
- ₹300 Plan सक्रिय असलेल्या Userचा ₹150 record स्वतंत्रपणे वाढवत नाही; तो ₹300च्या Batchमध्येच येतो. यामुळे एकाच सदस्याला दोनदा वाढ होणार नाही.
- **Expired, revoked, 7-minute demo, BBC/Album ₹275/₹399 Lifetime** यापैकी कोणालाही या बटणामुळे नवीन Subscription किंवा पुनर्सक्रियता दिली जात नाही.
- आधीचे Payment, Demo आणि Lifetime Record बदलत नाहीत. हा मूळ Paid Planचा Validity बदल आहे; पैसे मिळाल्याची नवीन नोंद तयार होत नाही.
- Confirmनंतर आणि Process करण्यापूर्वी एखादा User expired किंवा revoked झाला तर **Skip** केला जातो. अशा Userला नकळत पुन्हा Access मिळत नाही.

## वेग आणि Cloud सुरक्षितता

- `subscriptions` चे सर्व अधिकार **Turso Cloud**मध्येच आहेत. Local SQLiteमध्ये त्यांच्या पुष्टीसह नोंद जाते.
- बॉट दर **12 सेकंदांनी कमाल 15 User IDsचा छोटा सुरक्षित Batch** Processing करतो. त्यामुळे जुने 1,000 User IDs एकाच मोठ्या Cloud Transactionमध्ये अडकणार नाहीत. प्रक्रिया पूर्ण व्हायला काही मिनिटे लागू शकतात.
- Batchमधील `Subscription`, `Validity History` आणि `Job Progress` एका स्थानिक Transactionमध्ये असतात. Routerने Turso Commitची पुष्टी मिळाल्यावरच तो भाग पूर्ण होतो.
- अनिश्चित Cloud response/restart आल्यास विद्यमान Journal आणि source-tagवरील idempotency वापरून **तीच मुदतवाढ दुसऱ्यांदा लागू होऊ नये** यासाठी सुरक्षा आहे.
- असलेले `user_member_dirty` UNIQUE Trigger Hotfix V3 आणि Backup Channel ON/OFF प्रणाली कायम ठेवली आहे.
- मोठ्या प्रमाणात सदस्यांना स्वतःहून **DM पाठवले जाणार नाहीत**; Adminला काम पूर्ण झाल्यावर एक Report जाईल.

## Commands

```text
/extendall
/extendall 150 30
/extendall 300 30
/extendallstatus
```

`/extendall` — Plan निवडण्यासाठी Menu.
`/extendall 150 30` — **फक्त Preview + Confirm**, त्वरित Extension नाही.
`/extendallstatus` — चालू व पूर्ण Jobs, किती User IDsना +days मिळाले, किती वगळले.

## Railway Deployment

नवीन ENVची गरज नाही. `python main.py` वापरा. **जुना `/data` Railway Volume, Local DB, Journal, Identity, Turso URL, Token** कधीही overwrite/replace करू नका.

Deploy करण्यापूर्वी `/backup` आणि `/envbackup`ने backup घेऊन ठेवा. आधी एका छोट्या Test Group of Active Paid Usersवर तपासणे चांगले; परंतु Admin Bulk Button ने त्या Planचे **सर्व सक्रिय Users** निवडले जातील, हा शब्दशः अर्थ आहे. कोणतीही टेस्ट करण्यासाठी Confirm दाबू नका, तर Preview आणि Job Count पहा.

## चाचणी

सर्व 254 Offline Unit/Integration Tests पास झाले (19 नवीन Bulk Validity Testsसह). Simulated Turso Cloudमध्ये हरवलेल्या HTTP acknowledgmentनंतर पुनर्प्रक्रिया पुन्हा validity न वाढवता होते का तेही तपासले आहे.

**प्रत्यक्ष Railway/Turso/Telegram Live Deploymentची चाचणी अजून झालेली नाही.**
