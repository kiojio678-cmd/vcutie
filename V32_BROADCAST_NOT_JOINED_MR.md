# v32 — Broadcast Center: Main / Backup Not Joined

हा बदल v31 AllUpdates SupportFix READY या ZIP वर आधारित आहे.

## GitHub
जुन्या Main Bot च्या Repository Root मधील `final_demo_bot_group_v9_final_railway.py` आणि `channel_membership_admin.py` Replace करा. `tests/test_channel_membership_broadcast.py` त्याच tests Folder मध्ये Replace करा. जुना New Demo Bot, ENV, Turso किंवा Railway volume बदलू नका.

## वापर
Admin Panel → Broadcast Center (किंवा More Segments) → Main Not Joined / Backup Not Joined / Both Not Joined → Bot च्या prompt ला तुमचा text message Reply करा → Preview → Confirm Broadcast. Both म्हणजे दोन्ही Channel मध्ये सदस्य नसलेले. बाकी Paid, Expired आणि Other Broadcast पर्याय तसेच आहेत. Cancel करण्यासाठी /cancelchannelbroadcast. तपशीलवार यादीसाठी /channelmembers.

## मर्यादा
दोन्ही Channels साठी योग्य ID आणि जुन्या Bot ला Admin permission आवश्यक. आधीच्या v31 membership notices चे नियम कायम: Bot ला माहीत असलेले, संदेश घेण्यास सहमती दिलेले reachable users (/channelnotices_on), fresh confirmed absent status, live recheck, कमाल 50 प्रति batch, आणि प्रति ग्राहक 24 तास cooldown. Unknown/stale/unchecked excluded. /channelnotices_off ने notices बंद. या तीन नवीन shortcuts सध्या immediate text-only broadcast साठी आहेत; scheduled आणि media menus मध्ये बदल नाही. Preview शिवाय auto-send नाही.

## पडताळणी
Python compilation, Permanent Video Posting registration check आणि 59 Offline Tests पास. वास्तविक Railway Deployment किंवा Telegram API live send केलेला नाही. v31 नंतर इतर स्वतंत्र बदल केले असल्यास main file overwrite करू नका; source merge आवश्यक.
