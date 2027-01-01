# OLD Indian Masala Main Bot: Manual Demo Group Post

हा फक्त जुन्या Main Bot च्या GitHub Repository मध्ये जोडायचा **independent add-on** आहे. हे Main Bot मधील Broadcast, Purchase, Payment, Turso किंवा Premium Membership मध्ये बदल करत नाही.

### Old Main Bot Code मध्ये

`indian_masala_demo_group_post.py` ही फाइल जुन्या Main Bot Repository च्या Root मध्ये अपलोड करा.

जुन्या Main Bot च्या `final_demo_bot_group_v9_final_railway.py` किंवा सध्याच्या `main.py` मध्ये, Application बनवल्यानंतर आणि `app.run_polling(...)` **आधी** या दोन ओळी जोडा:

```python
from indian_masala_demo_group_post import install_demo_group_post
install_demo_group_post(app)
```

**टीप:** या दोन ओळी अशा ठिकाणी असाव्यात जिथे `app` Variable तयार झालेले असेल; जर import आधीच File च्या वर ठेवत असाल तर शेवटी फक्त `install_demo_group_post(app)` लागेल. जुन्या Main Bot चे current Code उपलब्ध नसल्यास नेमका Source बदलण्याआधी तपासा.

### फक्त OLD Bot Railway Variables मध्ये

```env
DEMO_GROUP_POST_CHAT_ID=-1004399323204
DEMO_ASSISTANT_USERNAME=Newdemovideobot
DEMO_GROUP_POST_ADMIN_IDS=111111111,222222222,333333333
```

जुन्या Bot ला या Sub Group मध्ये Admin/Post Messages परवानगी द्या. नवीन Bot ला Group वर पोस्ट करण्याची गरज नाही. `ADMIN_IDS` मधील उदाहरणाचे ID प्रत्यक्ष Telegram Numeric User IDs ने बदला.

### वापर

1. Demo Bot वर `/adddemo 01 Short title` पाठवा. पूर्ण Original Caption असलेला Video त्याला पाठवा. `/publishdemo 01` करा.
2. जुन्या Main Bot ला **फक्त Preview Photo + छोटा Group Caption** पाठवा (उदा. `🎬 नवीन Demo — Watch Full Demo`).
3. त्या फोटोला Reply करून जुन्या Main Bot ला `/demogrouppost 01` पाठवा.
4. Bot Admin DM मध्ये Preview दाखवेल. `✅ Publish to Group` दाबल्याशिवाय Group वर पोस्ट जाणार नाही.
5. Group Post मध्ये Preview Photo/Hint + **एक Watch Full Demo** बटण असेल. क्लिक केल्यावर `https://t.me/Newdemovideobot?start=demo_01` उघडेल.
6. नवीन Demo Bot त्या ग्राहकाला Video आणि Upload वेळी दिलेला **Original Caption** पाठवेल. Group Caption त्याच्या जागी जाणार नाही.

फोटो न वापरता Short Text Post हवी असेल तर थेट `/demogrouppost 01 🎬 नवीन Demo उपलब्ध` वापरा.

### काय *नाही* बदलणार?

- Main Bot मधील जुने Payment, Plan, Turso, Membership, Admin Support/Reply Handlers
- Assistant Bot चे Railway Volume, 4 Daily Backups, Restore, Customer IDs आणि Delivery History
- आपोआप Group Broadcast बंद राहील; ही कमांड Admin ने चालवली तरच Group Post होईल

### Original Caption: जुन्या Videos बद्दल

जुना Demo Bot आधी Upload Caption सेव्ह करत नव्हता; त्यामुळे आधी सेव्ह केलेल्या Videos चे वास्तविक Original Caption मिळवता येत नाही. अशांसाठी `/setdemocaption 01 पूर्ण मूळ कॅप्शन` वापरा किंवा Video पुन्हा Upload करा. नवीन Upload केलेल्या Videos मध्ये कॅप्शन आणि Telegram Formatting/Links सेव्ह होतील.

### सुरक्षा

- Bot Tokens GitHub वर पाठवू नका; फक्त Railway Variables मध्ये ठेवावेत.
- Group Post करण्याचा अधिकार फक्त `DEMO_GROUP_POST_ADMIN_IDS` यादीतील Admins ना.
- Admin च्या Personal Chat मध्येच Draft बनतो, 15 मिनिटांत Expire होतो आणि Publish Button एकदाच वापरता येतो.
- Telegram नियम, copyright व संमती लागू राहतील. Telegram वर Public Group मध्ये संवेदनशील Media पोस्ट करू नका.
