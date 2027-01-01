# Backup Channel — नवीन Userला स्वतःची One-Time Invite Link

## कसे काम करेल?

- **फक्त नवीन User**: Railway local databaseमध्ये आधीपासून असलेल्या `backup_gate_legacy` snapshotमधील Userला या gateची अट नाही. हा existing usersचा cutoff redeployनंतरही कायम राहतो.
- नवीन User `/start` किंवा `/start indianmasala_demo` केल्यानंतर bot आधी `get_chat_member` वापरून membership तपासतो.
- **आधीपासून member**: कोणतीही invite link न बनवता थेट संबंधित bot flow सुरू होतो.
- **member नसेल**: bot त्या एकाच Userसाठी `create_chat_invite_link(chat_id=-1004419682776, member_limit=1, expire_date=...)` द्वारे वैयक्तिक link तयार करून private chatमध्ये दाखवतो.
- दुसऱ्या नवीन Userसाठी *दुसरी* link असते. ही सर्वांसाठी एकच static link नाही. `BACKUP_CHANNEL_INVITE_TTL_SECONDS=900` म्हणजे 15 मिनिटे वैध. मुदत संपल्यावर `/start` ने नवीन link मिळते. चालू link पुनः `/start` केल्यास शक्यतो तीच link पुन्हा दिसते.
- Telegram `chat_member` updateमध्ये join दिसला की त्या User IDचा *प्रत्यक्ष* member status `get_chat_member`ने तपासून VERIFY शिवाय Menu/Indian Masala intent resume होते. Event गहाळ असल्यास 15 सेकंदांच्या pollingमधून पुन्हा तपासणी होते. 
- **ही केवळ `member_limit=1` अट नाही:** Bot linkचा वापर दिसल्यावर स्वतः तयार केलेली link `revoke_chat_invite_link`ने बंद करतो. Userने दुसऱ्या सार्वजनिक inviteने join केले तरी पूर्वीची वैयक्तिक link बंद करतो. Telegram error झाला तर expiryपूर्वी bounded retry करतो.
- Link फॉरवर्ड करून दुसऱ्या व्यक्तीने वापरली तरी bot त्या linkला revoke करण्याचा प्रयत्न करतो. फक्त link वापरली म्हणून मूळ Userला verified मानले जात नाही; **त्या User IDचा channel membership खरा असला पाहिजे**.
- Bot बंद असेल, Telegram event गहाळ असेल किंवा API error असेल तर linkचा तात्काळ revoke/auto verify हमखास होईलच असे नाही. TTL आणि VERIFY fallback आहेत.
- **मुख्य Channel पोस्टमधले `JOIN THE BACKUP CHANNEL` बटण** अजूनही static सार्वजनिक link वापरते (`MAIN_CHANNEL_BACKUP_LINK`). एका *public post*ला एकच URL असतो; त्यात फक्त पहिल्या Userसाठी एक-वापर link ठेवणे चुकीचे ठरेल. एक-वेळची link **फक्त botच्या Private Chatमध्ये** नवीन Userसाठी तयार होते.

## Railway ENV — Existing values बदलण्यापुरते

```env
BACKUP_CHANNEL_REQUIRED=1
BACKUP_CHANNEL_NEW_USERS_ONLY=1
BACKUP_CHANNEL_AUTO_VERIFY=1
BACKUP_CHANNEL_ID=-1004419682776
BACKUP_CHANNEL_ONE_TIME_LINKS=1
BACKUP_CHANNEL_INVITE_TTL_SECONDS=900
BACKUP_CHANNEL_VERIFY_POLL_SECONDS=15
BACKUP_CHANNEL_POLL_BATCH_SIZE=15
MAIN_CHANNEL_BACKUP_LINK=https://t.me/+nV0FWY0l_icxMjRl
BACKUP_GROUP_LINK=https://t.me/+nV0FWY0l_icxMjRl
MAIN_CHANNEL_AUTO_BROADCAST_ENABLED=0
DAILY_CONTENT_UPDATE_ENABLED=0
```

Botला *private* Backup Channelमध्ये **Admin + Invite Users permission** आवश्यक. Channelवर admin approval सक्तीची असेल तर invitationचे प्रत्यक्ष join request/approval वर्तन Telegramच्या settingsवर अवलंबून आहे. `creates_join_request` आणि `member_limit=1` एकत्र वापरता येत नाहीत; या buildमध्ये लगेच join होणारी invite link बनवली जाते. Verification प्रत्यक्ष membershipनंतरच होते.

## Data / Privacy

नवीन invite linksची URL, target User ID आणि expiry स्थानिक Railway SQLiteमधील `backup_gate_one_use_invites`मध्ये साठवली जाते. Links Telegramसमोर वगळता अनावश्यक चॅटमध्ये पाठवू नयेत. जुन्या `users`, `subscriptions`, Turso validity, Railway volume आणि payment history बदललेली नाहीत; table स्वतंत्र आहे. पुन्हा deploy केल्यावर live linkची स्थिती व legacy cutoff databaseमध्ये कायम राहतात.

## Test checklist

1. जुना existing User: `/start` -> direct menu; one-use invite API call **0**.
2. नवीन User: `/start` -> unique one-time link, member_limit=1, TTL 15 min.
3. दुसरा नवीन User: वेगळी link; पहिल्या Userला ती link नाही.
4. `indianmasala_demo`: join -> Telegram event / poll -> verified -> त्याचा intended flow.
5. Forwarded link दुसऱ्याने वापरल्यास link revoke; मूळ User अजून membership नसल्यास locked.
6. Restartनंतर first-rollout legacy snapshot आणि आधीची न वापरलेली link कायम.
7. Invite create/revoke permission चूक असल्यास fail-closed; सार्वजनिक shared linkला चुकीने revoke होत नाही.
8. Channel post -> private usersकडे automatic broadcast **नाही**; manual `/broadcastallusers` स्वतंत्र.

## Telegram मर्यादा

Bot APIमधील `member_limit=1`चा अर्थ **एका वेळी जास्तीत जास्त एक सदस्य** असा आहे, link कायमची वापरली जाऊ शकत नाही असा नाही. Join ओळखल्यावर link revoke केल्याने one-use behavior मिळते; Telegram delivery delays/offline अवस्थेत 100% त्वरित हमी नाही. वापरकर्त्यांची संमती आणि Telegramच्या नियमांशी सुसंगत Channel content आवश्यक आहे.
