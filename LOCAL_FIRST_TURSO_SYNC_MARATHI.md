# Railway Local FIRST -> Turso NEXT (October 2026)

## कसे काम करते?

**प्रथम Local SQLiteमध्ये COMMIT; नंतर Tursoमध्ये Background Sync.**

- Railway Volume `/data` मध्ये `railway_local.db` हा PRIMARY कामाचा डेटाबेस आहे.
- Bot, User Website व Admin Website local SQLiteमधूनच डेटा वाचतात/लिहितात.
- `users`, `payments`, `demos`, paid/lifetime membership, backup member status, admin backup gate setting इत्यादी *निवडक व्यावसायिक टेबल्सच्या* बदललेल्या rows local queueमधून Tursoच्या `_railway_local_row_mirror` या स्वतंत्र mirror tableमध्ये जातात.
- **₹150/₹300 Subscription Validity:** आधी Tursoला request केल्यानंतर local COMMIT होत होता. आता `subscriptions`मधील बदल + `_railway_local_validity_outbox` entry *एकाच Local SQLite Transactionमध्ये* commit होतात. Tursoच्या मूळ `subscriptions` टेबलमध्ये नंतर क्रमाने, idempotency receiptसह अपडेट होतात.
- नवीन User, Demo, Payment इत्यादी स्थानिक नोंदींसाठी HTTP call आवश्यक नाही. Turso Internet अडला तरी Local COMMIT कायम राहतो.
- Turso Sync सामान्यतः 30 सेकंदांच्या अंतराने चालतो, **नक्की 30 सेकंदांत पूर्ण होईलच असे नाही**. प्रत्येक tickमध्ये जास्तीतजास्त 25 Validity Jobs व 40 Row Snapshots पाठवले जातील. Network slow/backup backlog असल्यास अधिक वेळ लागू शकतो.
- Turso Cloud Mirror ही **मूळ `users/payments/demos` Turso tablesची in-place update नाही**. त्या जुन्या tablesमधील values वेगळ्या असू शकतात. Mirror data `_railway_local_row_mirror` (JSON keyed by installation/table/primary-key) येथे असतो. सुरक्षित migration/restoreच्या वेळी हा format लक्षात घ्या. प्रत्येक app metadata, Telegram file किंवा Railway ENV या mirrorमध्ये नसते.
- `user_member_index` हे फक्त indexed read-model आहे, paid accessचा स्रोत नाही. Paid authorizationसाठी मूळ local `subscriptions` + entitlement tables वापरले जातात.

## Railway Variables — existing variablesमध्ये जोडा

```dotenv
LOCAL_FIRST_VALIDITY_ENABLED=1
LOCAL_FIRST_TURSO_BATCH=25
LOCAL_FIRST_ROW_MIRROR_ENABLED=1
LOCAL_FIRST_MIRROR_BATCH=40
TURSO_SYNC_INTERVAL=30
```

- Railwayचा **मूळ Volume `/data`**, `RAILWAY_LOCAL_DB=/data/railway_local.db`, Turso URL आणि Token अजिबात बदलू नका.
- `DATABASE_BACKEND=turso` आधीसारखेच ठेवा (कनेक्शन आवश्यक; स्थानिक data path बदलत नाही).
- एकच writable Railway deployment/replica ठेवा. जुना all-cloud bot parallel चालवू नका.
- नवीन ENV password/Token असलेली कोणतीही फाइल ZIPमध्ये समाविष्ट केलेली नाही.

## Cloud Outage असताना

1. लोकल Payment, User, Demo आणि Validity updates लगेच COMMIT होतात.
2. Pending entries `/data/railway_local.db`मध्ये सुरक्षित राहतात.
3. Bot किंवा Website restart झाले तरी **जुना persistent volume + matching identity file** असल्यास offline-local मोडमध्ये सुरू होऊ शकते (पहिल्याच install साठी Turso आवश्यक).
4. Turso पुन्हा available झाल्यावर backlog आपोआप sync होतो; ACK हरवला तरी operation receiptमुळे एका validity extensionची दुबार नोंद होणार नाही.
5. Tursoमधील कोणी स्वतंत्रपणे subscription बदलल्याने local pendingशी conflict झाला तर auto-overwrite **होत नाही**. Adminने विसंगती तपासून reconcile करावी. Pending queue हाताने delete करू नका.
6. **Turso Sync Pending = 0** दाखवेपर्यंत Local-first switch बंद करू नका. कोड local-first मागून cloud-first करण्यास सुरक्षिततेसाठी नकार देईल.

## Admin Control / Report

`/dbstatus` — Local-first ON/OFF, Pending Turso Validity Operations, Pending Business Row Snapshots, Last Sync Error.

`/dbsync` — एक sync tick; queued subscription updates आणि business-row snapshotsची एक batch पाठवेल. रिपोर्टमध्ये उरलेली pending संख्या दाखवेल.

**महत्त्वाचे:** `LOCAL_FIRST_VALIDITY_ENABLED=1` म्हणजे Cloudचा confirmation येण्यापूर्वीच local paid validity प्रभावी होते. Railway Volume हरवला आणि त्या काळचा Local Backup/Cloud Sync नसेल, तर नुकताच झालेला बदल जाऊ शकतो. त्यामुळे Daily User DB + Encrypted ENV Backup, Railway Volume Backup आणि Adminला येणारे नियमित restore bundles बंद करू नका.

## Data Integrity / Safety

- Local transactionमध्ये outbox enqueue होते; local write rollback झाला तर cloudमध्ये पाठवायचे कामही जोडले जात नाही.
- Cloud push FIFO क्रमाने, डुप्लिकेट ACKवर idempotent.
- Remote subscription snapshot localमध्ये overwrite करण्यापूर्वी pending validity queue रिकामी आहे का ते पुन्हा तपासले जाते.
- Bot व Web दोन processes असले तरी outgoing batchesची file-lockने sequencing केली जाते; SQLite local writesवर Remote HTTP wait नाही.
- Mirror row update चालू असताना तोच User बदलला तर per-row versionमुळे नवीन बदल pending राहतो.
- Database backup fileमध्ये दोन्ही queues समाविष्ट आहेत; `railway_local.db.validity-journal.db` व `railway_local.db.identity.json` यांची जुनी recovery आवश्यकता कायम आहे.
- Telegram demo access/removal आणि channel membershipचे वास्तविक Telegram API checks आधीप्रमाणेच राहतात.

## Testing

Local unit/integration tests simulated SQLite-cloud clientसह आहेत. **Actual Turso/Railway live integration test अजून झालेली नाही.** Deploy करण्याआधी user/validityची backup घ्या. Test payment/validity update -> `/dbstatus` -> `/dbsync` -> Turso cloud target table आणि `_railway_local_row_mirror` तपासा.
