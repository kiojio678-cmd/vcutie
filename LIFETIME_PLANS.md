# BBC / Album Lifetime Plans (Separate Family)

This feature is isolated from the existing ₹150 / ₹300 30-day Premium subscription system.

## Plans

- ₹275 — Album Premium — Lifetime — chat `-1004242344769`
- ₹399 — BBC Premium — Lifetime — chat `-1004305251087`
- ₹550 — BBC + Album Combo — Lifetime — both chats

## Fixed QR files

- `payment_qr_album_275.png`
- `payment_qr_bbc_399.png`
- `payment_qr_combo_550.png`

## Railway variables

The ZIP contains working defaults for the chat IDs and QR filenames. You may explicitly set:

```env
LIFETIME_BBC_CHAT_ID=-1004305251087
LIFETIME_ALBUM_CHAT_ID=-1004242344769
QR_FILE_LIFETIME_ALBUM_275=payment_qr_album_275.png
QR_FILE_LIFETIME_BBC_399=payment_qr_bbc_399.png
QR_FILE_LIFETIME_COMBO_550=payment_qr_combo_550.png
```

## Separation rules

- ₹150 / ₹300 continue using `subscriptions`, expiry and renewal.
- Lifetime plans use `lifetime_payments` + `lifetime_entitlements` only.
- Lifetime plans never write ₹275 / ₹399 / ₹550 into `subscriptions`.
- Lifetime plans have no expiry and no renewal.
- BBC/Album Lifetime chats are excluded from the regular ₹150/₹300 Access Audit family.
- Lifetime join requests are approved only when that user has the matching active Lifetime entitlement.
- Manual revoke is available from Admin commands / Web Admin and attempts Telegram removal from the selected Lifetime group(s).
- Lifetime payment/access records are mirrored to Turso while Railway remains the working database.

## Admin commands

- `/lifetime`
- `/lifetimeuser USER_ID`
- `/lifetimegrant USER_ID album|bbc|combo`
- `/lifetimerevoke USER_ID album|bbc|all`

The Admin panel also contains `♾️ BBC / Album Lifetime`, and Web Admin contains a dedicated `BBC/Album Lifetime` page.
