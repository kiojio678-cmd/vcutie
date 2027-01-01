# Railway SQLite UNIQUE Error — Member Index Early Repair v3

## दिसणारा Error
`IntegrityError: UNIQUE constraint failed: user_member_dirty.user_id`

## नेमके कारण
जुन्या Railway SQLite databaseमध्ये काही `user_member_dirty` queue triggers
`INSERT OR IGNORE` वापरतात. SQLiteमधील बाहेरच्या `INSERT ... ON CONFLICT ...
DO UPDATE` चे conflict rules जुन्या triggerच्या INSERTवर लागू होऊ शकतात.
एका Userचा ID dirty queueमध्ये आधीच असताना दुसरा User/Profile/Subscription
update आला तर त्यामुळे पूर्ण User update rollback होतो.

## आता काय बदलले
1. **DatabaseRouter.start() मध्ये cloud validity sync होण्याआधी** (जुनी DB
   schema सुरक्षित तपासून) reporting-only जुन्या unsafe triggers काढले जातात.
   जुन्या `member_index_*` नावांव्यतिरिक्त इतर जुनी नावे असतील तरी तपासली जातात.
2. फक्त `user_member_dirty` report-queue triggers हाताळले जातात; User,
   Payment, Demo, Subscription, Group Member आणि Permanent Member rows बदलत नाहीत.
3. आधी Indexमध्ये असलेले User IDs पुन्हा report refresh queueमध्ये ठेवले जातात.
4. MemberIndex.initialize सुरक्षित explicit `ON CONFLICT(user_id) DO NOTHING`
   triggers बनवते. जुन्या triggerचा conflict policy दोष पुन्हा येऊ नये.
5. `/backtest` → **Member Index UNIQUE-Trigger Safety** हा नवा read-only check.
6. पुन्हा runtime error आल्यास Railway Logsमध्ये traceback दाखवला जातो;
   आधी Error type आणि message पुरतेच log होत होते.

## Deployment
- आधी शक्य असल्यास मूळ Railway `/data` volumeचे **full restore bundle** सुरक्षित घ्या.
- जुनाच Railway project + `/data/railway_local.db` + Turso URL/Token ठेवा.
- **नवीन ZIP** deploy करा; start command: `python main.py`.
- **नवीन ENV लागत नाही**. Demoसाठी manual backup-join rule पूर्वीसारखाच ठेवा:
  `BACKUP_CHANNEL_GATE_SCOPE=demo`, `BACKUP_CHANNEL_AUTO_VERIFY=0`.
- Railway logsमध्ये हे दिसणे आवश्यक आहे:
  `MEMBER_DIRTY_HOTFIX_V3 active: unsafe_triggers_removed=N`
  N=0 असणेही योग्य आहे, जर आधीच safe triggers असतील.
- Telegram adminमध्ये `/backtest` पाठवा; `Member Index UNIQUE-Trigger Safety` PASS तपासा.
- नंतर नवीन Userच्या Demo/Backup बटनावर आणि Existing Userच्या `/start` वर तपासा.
- त्या Userची One-Row report नोंद `/memberrow USER_ID` वापरून तपासा.

## चाचण्या (इंटरनेट/Telegram शिवाय, local synthetic SQLite)
- `PYTHONPATH=. python -m unittest discover -s tests -v` → **219 passed**.
- `PYTHONPATH=. python -m unittest test_user_member_index -v` → **22 passed**.
- एकूण **241 offline tests passed**.
- यात मूळ errorचे exact reproduction, जुन्या unknown trigger नावांची migration,
  FIRST cloud syncआधी repair, repeated user/subscription UPSERT,
  concurrent updates (6 workers x70), report कोड आणि मागील UI/backend tests आहेत.
- प्रत्यक्ष Railway volumeवर किंवा Telegram/Tursoवर चाचणी केलेली नाही.

## पुन्हा तोच error आल्यास
Railway deployment logsमध्ये `MEMBER_DIRTY_HOTFIX_V3` दिसते का तपासा.
दिसत नसल्यास **जुनी ZIP/जुना deployed build** अजून चालू आहे.
दिसत असेल तर error वेळेच्या आसपासचा **पूर्ण Python Traceback** द्या; नवीन
codeमध्ये तो Railway logsमध्ये नोंदवला जाईल. BOT_TOKEN, Turso token,
ENV_BACKUP_PASSWORD, Telegram session किंवा इतर secrets शेअर करू नका.

`user_member_dirty` टेबल manually `DROP`/`DELETE` करू नका; restore bundle
किंवा मूळ Railway DB overwrite करू नका. हे report cacheचे प्रकरण आहे.
