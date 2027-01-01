# Railway + Turso: सुरक्षित Database Recovery (15 ऑक्टोबर 2026)

## हा बदल कोणत्या errorसाठी आहे?

```
turso_validity.DatabaseConfigurationError:
Turso is already paired. Restore the original Railway volume; a new seed would lose local history.
```

या प्रकल्पात **Turso subscriptions/validity साठी authoritative**, तर Railwayचा persistent
SQLite **user / demo / payment / ledger / admin activity** साठी writable आहे.
जुनी Turso pairing असताना दुसऱ्या Railway volumeवर रिकामी local DB तयार करणे सुरक्षित नाही.

## नवीन काय होते?

1. `python main.py` Railwayच्या mounted volumeवर local DB आहे का तपासते.
2. Local DB **नाही** पण Tursoची जुनी pairing **आहे** तर **फक्त Recovery Portal** सुरू होते.
   या अवस्थेत Telegram polling, messages, payments, expiry jobs आणि सामान्य website चालू **नसतात**.
3. तुमच्या **Railwayच्या public HTTPS domain** वर admin login page उघडतो.
4. त्यात जुना पूर्ण `users_backup_....db.bundle.zip` फाइल upload करता येतो.
5. Restore आधी तो backup **त्याच Turso database/installationचा आहे का** तपासला जातो:
   `identity.json`, local SQLite मधील pairing, दोन SQLite filesचा integrity check,
   आवश्यक tables, ZIP file names व sizes, आणि Tursoचा सध्याचा owner.
6. फक्त योग्य bundle असल्यास 3 matching files एकत्र `/data` मध्ये restore होतात.
   जुन्या companion files असतील तर त्यांची backup-copy `.recovery-previous-*` मध्ये ठेवली जाते.
7. Portal बंद होते, बॉटच्या normal startupची चाचणी होते; त्यानंतर admin/user website सुरू होते.
   Tursoमधून **सध्याची validity** sync होते. Local history मात्र backupच्या वेळेपर्यंतची राहील.

## Deploy (एकच Railway service आणि एकच volume)

Railway **Variables** मध्ये तुमच्या जुन्या values कायम ठेवा; खालील `RECOVERY_*`
नवीन variables OPTIONAL आहेत (default दाखवला आहे):

```env
RECOVERY_PORTAL_ENABLED=1
RECOVERY_MAX_UPLOAD_MB=128
DATABASE_BACKEND=turso
BOT_DATA_DIR=/data
RAILWAY_LOCAL_DB=/data/railway_local.db
REQUIRE_PERSISTENT_VOLUME=1
TURSO_ALLOW_EMPTY_DATABASE=0
```

मुळच्या ENVमध्ये याही values आधीपासून आवश्यक आहेत; खरी token/password येथे पाठवू नका:

```env
TURSO_DATABASE_URL=YOUR_EXISTING_LIBSQL_URL
TURSO_AUTH_TOKEN=YOUR_EXISTING_DB_READ_WRITE_TOKEN
ADMIN_WEB_USERNAME=YOUR_ADMIN_NAME
ADMIN_WEB_PASSWORD=YOUR_STRONG_ADMIN_PASSWORD
ADMIN_WEB_SECRET=YOUR_RANDOM_SECRET_AT_LEAST_32_CHARS
```

- Railway **volume mount path `/data`** असेल तेव्हाच वरील paths वापरा.
  User सांगितलेली `/var/lib/containers/railwayapp/bind-mounts/...` ही host-side path
  ENVमध्ये टाकू **नका**.
- Start command: **`python main.py`**. `python final_demo_bot_group_v9_final_railway.py`
  command ठेवू नका; तसे केल्यास recovery portal सुरू होणार नाही.
- WEB_ADMIN_ENABLED नसला तरी recovery portalसाठी वरचे मजबूत admin credentials आवश्यक.
- **जुना बॉट किंवा जुनी वेबसाइट दुसऱ्या serviceवर चालू ठेवू नका; replicas = 1.**
- HTTPSसाठी Railway public domain तयार असावा; त्या domainवरूनच login करा.
- Password/secret आधीच सार्वजनिक ठिकाणी paste केला असेल तर तो बदलून नवीन strong
  value वापरा. Recovery portal तुम्हाला password chatमध्ये पाठवायला सांगत नाही.

## पूर्ण backup म्हणजे काय?

`users_backup_2026-...db.bundle.zip` फाइलच्या आत **एकाच installationमधील तीन** files:

```
railway_local.db
railway_local.db.validity-journal.db
railway_local.db.identity.json
```

हे filenames `RAILWAY_LOCAL_DB`च्या basenameनुसार बदलू शकतात.
फक्त `users_backup_....db` हा **एकटा raw file पुरेसा नाही**.
जुना backup Telegram bot admin chatमध्ये `DATABASE BACKUP` या captionने मिळू शकतो.
Railwayचा जुना volume किंवा पूर्ण volume-backup उपलब्ध असेल तर त्यातूनही
मूळ matching database+identity+journal मिळवता येतील. नवीन volume स्वतः जुना डेटा
घेऊन येत नाही.

## जर bundle उपलब्ध नसेल?

- Portal **रिकामा local database तयार करत नाही**; **Turso pairing reset करत नाही**.
- कारण जुन्या cutoverनंतरचे local-only payment/demo/admin बदल Tursoमध्ये राहतीलच असे नाही.
- मूळ volume, offsite `.bundle.zip`, किंवा जुना Railway volume-backup शोधा.
- काहीच उपलब्ध नसल्यास स्वतंत्र **cloud-only salvage / migration** करावी लागेल;
  त्यात missing local history परत येईलच असे नाही. तो reset वेगळा, स्पष्ट
  reconciliation निर्णय घेऊनच करावा.

## Alternative: Railway shellवर आधीच archive असेल

*Bot आणि admin site दोन्ही बंद असताना*:

```sh
python restore_backup_cli.py /path/to/users_backup_2026-10-15.db.bundle.zip
```

पुढे `python main.py` सुरू करा. CLI देखील Tursoचा owner आणि local identity
अचूक जुळल्याशिवाय backup restore करणार नाही.

## Logs

Recovery modeमध्ये:

```
RECOVERY ONLY: paired Turso is connected, but local Railway DB is missing. Telegram bot / normal web are OFF.
```

Restore झाल्यावर:

```
Verified database restored. Starting normal bot and website.
```

आणि normal database stage:

```
Database ready: Railway LOCAL reads/writes; Turso ONLY subscriptions/validity
```

## सुरक्षा

- `TURSO_ALLOW_EMPTY_DATABASE=1` करून pairing error bypass करू नका.
- Tursoमधील `_railway_validity_owner`/operation metadata delete करू नका.
- वेगळ्या databaseची identity fake करून वापरू नका.
- Restoreच्या दरम्यान इतर writers नसावेत.
- मोठ्या किंवा चुकीच्या ZIP files, zip path-traversal, unmatched owner/identity,
  SQLite damage आणि सध्याच्या local DBवर overwrite करण्याचा प्रयत्न नाकारला जातो.
- Code-level offline tests चालवले आहेत; तुमच्या live Turso/Railway/Telegramवर
  restore झाल्याचा दावा **नाही**. पहिल्या वापराआधी backup सुरक्षित ठेवा.
