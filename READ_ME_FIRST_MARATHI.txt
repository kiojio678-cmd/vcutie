INDIAN MASALA - PERMANENT OLD MAIN BOT VIDEO POSTING v26

उद्देश:
जुन्या Main Bot मधूनच Storage Video Link → Photo/Caption → Publish.
जुने Main Channel चे सर्व चालू सार्वजनिक URL Buttons प्रत्येक पोस्टच्या वेळी घेतले जातील.
नवीन Bot ग्राहकाला मूळ Video + Caption देईल. कोणताही Button Sync आवश्यक नाही.

एकदाच Install:
1. जुन्या Main Bot ची सध्याची, सर्वांत नवीन GitHub Repository डाउनलोड करा.
2. या ZIP मधील सर्व फाइल्स तिच्या ROOT मध्ये Extract करा (नवीन Bot मध्ये नाही).
   .github/workflows/video-post-guard.yml हा मार्गही तसाच ठेवा.
3. INSTALL_ONCE.bat चालवा. OK मिळाल्याशिवाय Commit करू नका.
   Windows command: py install_permanent_video_post.py
4. GitHub वर बदललेल्या मुख्य Python फाइलसह ZIP मधील फाइल्स Commit करा.
   Installer जुन्या मुख्य फाइलची प्रत देत नाही; तो तुमच्या नवीनतम फाइलवरच काम करतो.
5. Railway Deploy झाल्यावर OLD Main Bot मध्ये /videopoststatus पाठवा.

OLD Railway ENV (विद्यमान Values कायम ठेवा):
DEMO_STORAGE_GROUP_ID=-1004430701682
SUB_GROUP_ID=-1004399323204
DEMO_ASSISTANT_USERNAME=Newdemovideobot
DEMO_BRIDGE_SECRET=दोन्ही Bots मध्ये आधीची समान secret value (किमान 32 अक्षरे).
जर DEMO_GROUP_POST_CHAT_ID ठेवलेला असेल, तर तो SUB_GROUP_ID इतकाच असावा.
ADMIN_CHAT_ID असलेला सध्याचा मुख्य Admin वापरा. इतर Admin अधिकार बदलत नाहीत.

OLD Main Bot ला Sub Group मध्ये पोस्ट करण्याची परवानगी हवी.
NEW Demo Bot ला Private Storage Group मध्ये मूळ पोस्ट copy करण्याचा प्रवेश हवा.
NEW Bot v20+ signed links स्वीकारतो; v25 उपलब्ध Source शी पडताळले आहे.
त्याची विद्यमान Backup, Support, Delivery आणि Storage Settings बदलू नका.

रोज पोस्ट:
Storage Group मध्ये Video वर Copy Link घ्या.
उदा. https://t.me/c/4430701682/140
OLD Main Bot मध्ये लिंक paste करा. Photo + Caption किंवा फक्त Caption द्या.
Preview वर Publish दाबा. Full Video पुन्हा upload करण्याची गरज नाही.
/cancelvideopost - सध्याची draft रद्द करा.
/videopoststatus - मुख्य Admin ला Posting diagnostic.

भविष्यातील Updates:
permanent_video_post.py, signed_video_links.py, installer, tests आणि workflow जतन करा.
मुख्य Python फाइलमधील install_permanent_video_post(...) registration काढू नका.
फक्त संबंधित feature मध्ये बदल करा. पूर्ण जुनी Main Bot फाइल Replace करू नका.
CHECK_AFTER_UPDATE.bat किंवा py install_permanent_video_post.py --check वापरा.
GitHub Action प्रत्येक push/PR वर integration आणि offline tests तपासते.
ती fail झाली तर Deploy/Merge करू नका. GitHub मध्ये required status check म्हणून
configure केल्याशिवाय ती स्वतः Railway deployment थांबवत नाही.

मर्यादा:
तुमची प्रत्यक्ष 27-Nov live GitHub फाइल उपलब्ध नव्हती. Installer उपलब्ध v20/v24
प्रतींवर तपासला. अनपेक्षित Source रचना आढळल्यास तो सुरक्षितपणे STOP करतो.
10 Offline Tests (mock Telegram) पास. Live Railway/Telegram delivery तपासायची आहे.
Storage Link format आणि group तपासले जातात; Bot API मधून जुनी पोस्ट fetch करून
ती video आहे हे OLD Bot आपोआप सत्यापित करत नाही. फक्त video असलेली link द्या.
Demo deep link वर Telegram पुन्हा Start दाखवू शकतो; ही Telegram client मर्यादा आहे.
