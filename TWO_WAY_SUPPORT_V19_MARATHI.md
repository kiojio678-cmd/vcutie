# Indian Masala Main Bot — Two-Way Support v19

ही आवृत्ती Main Bot v16 च्या source वर तयार केली आहे. मूळ Payment / Turso / Membership / Main Channel Broadcast यांचे code बदललेले नाही.

## नेमके काय बदलले?
- `final_demo_bot_group_v9_final_railway.py`: `app.run_polling(...)` च्या आधी `install_main_bot_bridge(app)` नोंदवले.
- `indian_masala_demo_bridge.py`: Signed Demo Alert साठी priority `group=-60` Reply Handler. जुन्या admin_reply च्या आधी Reply ग्राहकाकडे पाठवतो.
- `route_auth.py`: signed route parser; New Bot बरोबर same header format.
- Text, photo, document, video, voice, audio, animation, sticker reply (18 MiB किंवा कमी असलेले media); media दोन Bot tokens मध्ये थेट file_id ने न पाठवता RAM मधून reupload.
- ग्राहकाचा Message ID / Customer ID चुकून Paid User mapping मध्ये शोधत नाही.
- ग्राहकाला New Bot मध्ये Telegram ForceReply prompt मिळतो. Continual Admin replies करण्यासाठी signed confirmation ला Reply करता येईल.
- स्वतःचा paid-membership database आणि Turso unchanged; Demo Support delivery dedupe फक्त RAM मध्ये ~2 तास.

## Railway Variables (OLD Main Bot service मध्ये)
```
DEMO_BOT_TOKEN=<your CURRENT NEW Demo Bot token, from Railway secret>
DEMO_ASSISTANT_ADMIN_IDS=5218050237,803653538,5227872013
DEMO_BRIDGE_SECRET=<the EXACT SAME existing secret on BOTH services>
```
`BOT_TOKEN` म्हणजे OLD Main Bot token; तो बदलायचा नाही.
`MAIN_CHANNEL_AUTO_BROADCAST_ENABLED=0` तसेच ठेवा.

## Deploy
1. GitHub OLD Main Bot repository मधील root मध्ये `final_demo_bot_group_v9_final_railway.py`, `indian_masala_demo_bridge.py` आणि `route_auth.py` अपलोड/Replace करा.
2. Commit + Railway redeploy करा. GitHub ZIP स्वतः Upload करू नका; आधी extract करा.
3. जुन्या `@Marathipaidbot` ला Admin Account मधून `/demobridgestatus` पाठवा. REGISTERED आणि Config READY अपेक्षित.
4. Customer च्या दुसऱ्या Account मधून `@Newdemovideobot` ला `Hi` पाठवा.
5. OLD Bot Chat मध्ये `DEMO ASSISTANT` Alert आल्यावर **त्या Alert ला Reply** करा. Customer ला New Bot Chat मध्ये उत्तर मिळायला हवे.

## काही अडचण आल्यास
- User not found: **पुरातन Main Bot** चालू असू शकतो किंवा Alert दुसऱ्या Bot identity मधून पाठवला जात असू शकतो. `/demobridgestatus`, आणि New Bot `/supportstatus` तपासा.
- Bridge incomplete: `DEMO_BOT_TOKEN` किंवा `DEMO_BRIDGE_SECRET` किंवा IDs अपूर्ण आहेत.
- Signature invalid: दोन्ही Railway Services मध्ये `DEMO_BRIDGE_SECRET` ची Value वेगळी आहे.
- Customer blocked: Customer ने `@Newdemovideobot` ला Start/Unblock करावे.
- एका Alert वर Admin Reply पाठवल्यावर *customer* ला Message जातो, Paid/Payment Verification त्याच्यामुळे होत नाही.
- 18 MiB पेक्षा मोठी मीडिया या direct bridge मधून पुनः Upload होऊ शकत नाही.

## सुरक्षितता
Tokens/Secrets फक्त Railway Variables मध्ये ठेवा, GitHub फाइलमध्ये नाही. जुने Main Bot/Admin/Bot tokens कधीही chat/log मध्ये paste करू नका.
Live Telegram API / Railway Deployment test इथे केलेली नाही; offline unit tests चालवले आहेत.
