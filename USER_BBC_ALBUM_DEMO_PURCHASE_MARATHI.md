# BBC / Album ₹275 — User निवडल्यावर Demo आणि Purchase

## User Flow

Telegram bot → 🎁 FREE DEMO किंवा 💳 GET PREMIUM → BBC / Album पर्याय.

**🎬 BBC ₹399** निवडल्यावर:
- 🎁 DEMO • 7 MIN — जुना BBC demo manager, existing trial eligibility, 7-मिनिट timer आणि permanent member protection तशीच राहते.
- 🛒 PURCHASE ₹399 • LIFETIME — BBC QR (payment_qr_bbc_399.png), screenshot आणि जुनी admin verification flow.

**📂 Album ₹275** निवडल्यावर:
- 🎁 DEMO • 7 MIN — Albumचा स्वतंत्र Demo, जुने one-use/expiry नियम.
- 🛒 PURCHASE ₹275 • LIFETIME — Album QR (payment_qr_album_275.png), screenshot + verification.

Demo invite मिळाल्यानंतरही त्या productचे Purchase button दिसते. QR वरून product chooserला परत जाता येते.

## बदललेले menu routes

- FREE DEMO: Marathi ₹150 demo जुना direct flow; BBC / Album → Demo किंवा Purchase chooser.
- GET PREMIUM: ₹150 / ₹300 जुनीच स्वतंत्र payment process; BBC आणि Albumचे स्वतंत्र product chooser buttons.
- BBC / Album Lifetime Plans catalog: BBC आणि Album → product chooser; combo ₹550चा विद्यमान थेट purchase flow अपरिवर्तित.
- Marathi ₹150/₹300 QR payment screenवरील BBC/Album shortcutsसुद्धा product chooser उघडतात.
- Existing chat मधील जुने `life_demo_*` / `lifeplan_*` buttons काम करत राहतात (backward-compatible).

## Database आणि सुरक्षा

- Product chooser उघडल्याने Demo session किंवा Payment Intent तयार होत नाही. निवडल्यानंतरच संबंधित existing handler चालतो.
- Lifetime entitlement आधीच Active असेल तर "पुन्हा पैसे भरू नका" असा इशारा दाखवतो.
- 7 मिनिट Demo फक्त पात्र usersसाठी; paid/permanent membersना timerमुळे काढले जाणार नाही.
- पूर्वीचे Admin User ID activation, backup one-time join, member audit, one-row index, daily encrypted ENV backup आणि database schema अपरिवर्तित.
- Channelवरील जुना callback आल्यास Bot private chatमध्ये redirect करतो; नवीन `lifeproduct_` action त्यासाठी register आहे.

## Railway

- नवीन ENV variable गरजेची नाही.
- Railway Volume `/data` आणि Turso URL/token तसेच ठेवा.
- Start: `python main.py`
- Deployment आधी पूर्ण database bundle backup घ्या आणि दोन वेगवेगळ्या Telegram test accountsवर flow तपासा.

टीप: Offline testमुळे प्रत्यक्ष Telegram/Railway payment आणि group join हमखास चालतील याची हमी मिळत नाही.
